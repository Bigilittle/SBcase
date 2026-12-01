"""Исполнение одного назначения: heartbeat, функция, durable результат и HTTP-подтверждение."""

import asyncio
import functools
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ._client import AsyncHaaS
from ._errors import APIConnectionError, APIStatusError, ProtocolError
from ._resources import identifier, session_path
from ._store import ReceiptStore, receipt_key
from ._tools import Tool, ToolCallContext, _current

T = TypeVar("T")
logger = logging.getLogger(__name__)
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class HeartbeatLeaseExpired(ProtocolError):
    """Работник не получил подтверждение до локальной границы аренды."""


@dataclass(frozen=True, slots=True)
class _HeartbeatReceipt:
    renew_at: float
    expires_at: float
    execution_deadline: float | None


class Delivery(BaseModel):
    """Приватное назначение из SSE; токен попытки скрыт в repr."""

    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )
    version: Literal[1]
    type: Literal["tool_call"]
    workspace_id: str
    session_id: str
    participant_id: str | None
    agent_id: str
    agent_version: int = Field(gt=0)
    turn_id: str
    call_id: str
    attempt_id: str
    attempt_token: str = Field(min_length=1, repr=False)
    name: str
    tool_version: str
    arguments: dict[str, Any]
    heartbeat_interval_s: float = Field(gt=0)
    heartbeat_timeout_s: float = Field(gt=0)
    execution_timeout_s: float | None = Field(gt=0)

    @field_validator(
        "workspace_id",
        "session_id",
        "participant_id",
        "agent_id",
        "turn_id",
        "call_id",
        "attempt_id",
    )
    @classmethod
    def valid_id(cls, value: str | None) -> str | None:
        return None if value is None else identifier(value)


class WorkerFailure(BaseModel):
    """Наблюдаемая ошибка инфраструктуры; данные и токены пользователя не включаются."""

    call_id: str
    attempt_id: str
    error_type: str
    status_code: int | None = None


class Worker:
    def __init__(
        self,
        client: AsyncHaaS,
        store: ReceiptStore,
        tools: dict[tuple[str, str], Tool[Any, Any]],
        *,
        max_concurrency: int,
        max_orchestration_concurrency: int,
    ) -> None:
        self.client, self.store, self.tools = client, store, tools
        self.limits = {False: max_concurrency, True: max_orchestration_concurrency}
        self.active = {False: 0, True: 0}
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self._effects: dict[tuple[str, str], asyncio.Lock] = {}
        self._effect_users: dict[tuple[str, str], int] = {}
        self.pending: dict[str, tuple[Delivery, dict[str, Any] | None]] = {}
        self._io = ThreadPoolExecutor(max_workers=1, thread_name_prefix="haas-receipts")
        self._threads = ThreadPoolExecutor(
            max_workers=max_concurrency + max_orchestration_concurrency,
            thread_name_prefix="haas-tool",
        )
        self.closing = False
        self.last_error: WorkerFailure | None = None

    async def io(self, function: Callable[..., T], *args: Any) -> T:
        return await asyncio.get_running_loop().run_in_executor(
            self._io, functools.partial(function, *args)
        )

    def start(self, call: Delivery, result: dict[str, Any] | None = None) -> None:
        key = receipt_key(call.model_dump())
        if key in self.tasks or key in self.pending or self.closing:
            return
        self.pending[key] = call, result
        self._launch()

    def _launch(self) -> None:
        if self.closing:
            return
        for key, (call, result) in list(self.pending.items()):
            orchestration = call.execution_timeout_s is None
            if self.active[orchestration] >= self.limits[orchestration]:
                continue
            del self.pending[key]
            self.active[orchestration] += 1
            task = asyncio.create_task(self._run(call, result), name=f"haas:{call.call_id}")
            self.tasks[key] = task
            task.add_done_callback(functools.partial(self._finished, key, orchestration))

    def _finished(self, key: str, orchestration: bool, done: asyncio.Task[None]) -> None:
        self.tasks.pop(key, None)
        self.active[orchestration] -= 1
        if not done.cancelled():
            done.exception()
        self._launch()

    async def _post(self, call: Delivery, action: str, result: dict[str, Any] | None = None) -> Any:
        body = {
            "attempt_id": call.attempt_id,
            "attempt_token": call.attempt_token,
            **(result or {}),
        }
        response = await self.client._request(
            "POST",
            session_path(call.session_id) + f"/calls/{call.call_id}/{action}",
            body=body,
            retry_safe=False,
            timeout=min(self.client.timeout, call.heartbeat_timeout_s / 2),
        )
        return response.json() if response.content else None

    async def _heartbeat(self, call: Delivery, deadline: float) -> _HeartbeatReceipt:
        loop = asyncio.get_running_loop()
        retry_delay = min(call.heartbeat_interval_s / 2, call.heartbeat_timeout_s / 8)
        while (sent_at := loop.time()) < deadline:
            request_deadline = min(deadline, sent_at + call.heartbeat_timeout_s / 2)
            try:
                async with asyncio.timeout_at(request_deadline):
                    value = await self._post(call, "heartbeat")
            except (APIConnectionError, TimeoutError):
                pass
            except APIStatusError as error:
                if error.status_code not in _RETRYABLE_STATUS:
                    raise
            else:
                if loop.time() >= deadline:
                    break
                if not isinstance(value, dict) or value.get("status") != "running":
                    raise ProtocolError("Попытка больше не выполняется")
                interval = value.get("heartbeat_interval_s", call.heartbeat_interval_s)
                remaining = value.get("execution_timeout_s", call.execution_timeout_s)
                if (
                    isinstance(interval, bool)
                    or not isinstance(interval, (float, int))
                    or not 0 < interval < float("inf")
                ):
                    raise ProtocolError("Некорректный интервал heartbeat")
                if remaining is not None and (
                    isinstance(remaining, bool)
                    or not isinstance(remaining, (float, int))
                    or not 0 <= remaining < float("inf")
                ):
                    raise ProtocolError("Некорректный остаток времени функции")
                if (remaining is None) != (call.execution_timeout_s is None):
                    raise ProtocolError("Heartbeat изменил класс исполнения функции")
                # Сервер продлевает lease до отправки ответа. Отсчёт от отправки
                # запроса оставляет сетевую задержку внутри гарантированного окна.
                return _HeartbeatReceipt(
                    renew_at=sent_at + min(interval, call.heartbeat_timeout_s / 3),
                    expires_at=sent_at + call.heartbeat_timeout_s,
                    execution_deadline=None if remaining is None else sent_at + remaining,
                )
            await asyncio.sleep(max(0, min(retry_delay, deadline - loop.time())))
        raise HeartbeatLeaseExpired("Аренда попытки не подтверждена вовремя")

    async def _keep_alive(self, call: Delivery, receipt: _HeartbeatReceipt) -> None:
        loop = asyncio.get_running_loop()
        while not self.closing:
            await asyncio.sleep(max(0, receipt.renew_at - loop.time()))
            # Timeout функции не завершает живой sync handler. Продолжаем
            # проверять отзыв аренды до освобождения слота или отправки результата.
            receipt = await self._heartbeat(call, receipt.expires_at)
        raise asyncio.CancelledError

    async def _deliver(self, call: Delivery, result: dict[str, Any]) -> None:
        while not self.closing:
            try:
                await self._post(call, "result", result)
            except APIStatusError as error:
                if error.status_code not in _RETRYABLE_STATUS:
                    raise
            except APIConnectionError:
                pass
            else:
                await self.io(self.store.acknowledge, call.model_dump())
                return
            await asyncio.sleep(min(0.1, call.heartbeat_timeout_s / 4))
        raise asyncio.CancelledError

    async def _invoke(self, call: Delivery, receipt: _HeartbeatReceipt) -> dict[str, Any]:
        payload = call.model_dump()
        now = asyncio.get_running_loop().time()
        if now >= receipt.expires_at:
            raise HeartbeatLeaseExpired("Аренда истекла до запуска функции")
        execution_deadline = receipt.execution_deadline
        token = _current.set(
            ToolCallContext(
                **{name: payload[name] for name in ToolCallContext.__dataclass_fields__}
            )
        )
        try:
            if execution_deadline is not None and now >= execution_deadline:
                raise TimeoutError
            timeout = asyncio.timeout_at(execution_deadline)
            async with timeout:
                output = await self.tools[(call.name, call.tool_version)].invoke(
                    call.arguments, executor=self._threads
                )
            if timeout.expired():
                raise TimeoutError
            result = {"success": True, "output": output}
        except TimeoutError:
            result = {"success": False, "error": "Истёк срок клиентской функции"}
        except Exception as error:
            result = {
                "success": False,
                "error": f"Ошибка клиентской функции: {type(error).__name__}",
            }
        finally:
            _current.reset(token)
        task = asyncio.current_task()
        if self.closing or (task is not None and task.cancelling()):
            raise asyncio.CancelledError
        return result

    async def _execute(self, call: Delivery, receipt: _HeartbeatReceipt) -> None:
        payload = call.model_dump()
        effect = (call.workspace_id, call.call_id)
        lock = self._effects.setdefault(effect, asyncio.Lock())
        self._effect_users[effect] = self._effect_users.get(effect, 0) + 1
        try:
            async with lock:
                await self.io(self.store.mark_executing, payload)
                result = await self.io(self.store.completed_call, payload)
                if result is None:
                    result = await self._invoke(call, receipt)
                await self.io(self.store.save_result, payload, result)
        finally:
            self._effect_users[effect] -= 1
            if not self._effect_users[effect]:
                del self._effect_users[effect], self._effects[effect]
        await self._deliver(call, result)

    async def _run(self, call: Delivery, result: dict[str, Any] | None) -> None:
        children: list[asyncio.Task[Any]] = []
        status_code = None
        try:
            if result is not None:
                # Сервер принимает повтор готового результата после завершения
                # попытки, когда heartbeat для неё уже возвращает отказ.
                await self._deliver(call, result)
                return
            deadline = asyncio.get_running_loop().time() + call.heartbeat_timeout_s
            receipt = await self._heartbeat(call, deadline)
            work = asyncio.create_task(self._execute(call, receipt))
            heartbeat = asyncio.create_task(self._keep_alive(call, receipt))
            children = [work, heartbeat]
            done, _ = await asyncio.wait(children, return_when=asyncio.FIRST_COMPLETED)
            await (work if work in done else heartbeat)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            status_code = error.status_code if isinstance(error, APIStatusError) else None
            self.last_error = WorkerFailure(
                call_id=call.call_id,
                attempt_id=call.attempt_id,
                error_type=type(error).__name__,
                status_code=status_code,
            )
            logger.warning(
                "Ошибка client worker: %s, call_id=%s", type(error).__name__, call.call_id
            )
        finally:
            for task in children:
                task.cancel()
            try:
                if status_code in {404, 409, 410}:
                    await self.io(self.store.mark_stale, call.model_dump())
            finally:
                if children:
                    await asyncio.gather(*children, return_exceptions=True)

    async def close(self, timeout: float) -> None:
        self.closing = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)
        # После отмены callbacks не записывают результат; уже поставленные IO завершаются до close.
        await self.io(self.store.close)
        self._io.shutdown(wait=True)
        self._threads.shutdown(wait=False, cancel_futures=True)
