"""Исполнитель клиентских функций с исходящим SSE-подключением на сессию."""

import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
from collections.abc import Sequence
from contextlib import aclosing
from pathlib import Path
from typing import Any, Self

from ._client import AsyncHaaS, delay
from ._errors import RETRYABLE_HTTP, APIConnectionError, APIStatusError, ProtocolError
from ._resources import identifier, session_path
from ._store import ReceiptStore
from ._tools import Tool
from ._worker import Delivery, Worker, WorkerFailure


class _CallbackSchemaMismatch(ValueError):
    """Сигнатура функции расходится с закреплённой конфигурацией."""


class Receiver:
    """Один исполнитель принимает назначения для подключённых сессий."""

    def __init__(
        self,
        client: AsyncHaaS,
        *,
        tools: Sequence[Tool[Any, Any]],
        store: str | Path | None,
        receiver_id: str | None,
        max_concurrency: int,
        max_orchestration_concurrency: int,
        shutdown_timeout: float,
    ) -> None:
        if (
            min(max_concurrency, max_orchestration_concurrency) < 1
            or max_concurrency + max_orchestration_concurrency > 1024
        ):
            raise ValueError("Некорректный предел одновременных вызовов")
        if not math.isfinite(shutdown_timeout) or shutdown_timeout <= 0:
            raise ValueError("Некорректный срок завершения")
        if receiver_id is not None:
            identifier(receiver_id)
        if store is None:
            root = Path(os.getenv("HAAS_SDK_STATE_DIR", str(Path.home() / ".local/state/haas-sdk")))
            scope = json.dumps(
                [client.base_url, client.workspace_id, receiver_id], separators=(",", ":")
            )
            store = root / hashlib.sha256(scope.encode()).hexdigest()[:32]
        self.client = client
        self._store = ReceiptStore(
            store, origin=client.base_url, workspace_id=client.workspace_id, receiver_id=receiver_id
        )
        self._tools = {(tool.name, tool.version): tool for tool in tools}
        if len(self._tools) != len(tools):
            raise ValueError("Дублируется имя и версия функции")
        self._limits = max_concurrency, max_orchestration_concurrency
        self._shutdown_timeout = shutdown_timeout
        self._worker: Worker | None = None
        self._bindings: dict[str, dict[str, Any]] = {}
        self._streams: dict[str, asyncio.Task[None]] = {}
        self._ready: dict[str, asyncio.Future[None]] = {}
        self._stream_errors: dict[str, str] = {}
        self._token = ""
        self.receiver_id = ""
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def last_error(self) -> WorkerFailure | None:
        return None if self._worker is None else self._worker.last_error

    @property
    def stream_errors(self) -> dict[str, str]:
        """Причина остановки потока по сессиям. Тела назначений и токены сюда не входят."""
        return self._stream_errors.copy()

    @property
    def active_count(self) -> int:
        return 0 if self._worker is None else sum(self._worker.active.values())

    async def __aenter__(self) -> Self:
        if self._closed or self._worker is not None:
            raise RuntimeError("Receiver уже открыт или закрыт")
        self._worker = Worker(
            self.client,
            self._store,
            self._tools,
            max_concurrency=self._limits[0],
            max_orchestration_concurrency=self._limits[1],
        )
        try:
            await self._worker.io(self._store.open)
            self.receiver_id = self._store.receiver_id
            self._token = await self._worker.io(self._store.stream_token)
            self._bindings = await self._worker.io(self._store.bindings)
            for record in await self._worker.io(self._store.recover):
                call = Delivery.model_validate(record["payload"])
                if self._bindings.get(call.session_id, {}).get("agent_versions") and (
                    record["result"] is not None
                    or (
                        (call.name, call.tool_version) in self._tools
                        and not self._callback_schema_mismatch(
                            call, self._bindings[call.session_id]
                        )
                    )
                ):
                    self._worker.start(call, record["result"])
            for session_id, binding in self._bindings.items():
                if binding.get("enabled", True):
                    self._connect(session_id, restoring=True)
            return self
        except BaseException:
            await self.aclose()
            raise

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in self._streams.values():
            task.cancel()
        await asyncio.gather(*self._streams.values(), return_exceptions=True)
        if self._worker is not None:
            await self._worker.close(self._shutdown_timeout)
        else:
            self._store.close()

    async def _pin(self, session_id: str) -> dict[str, Any]:
        session = await self.client.sessions.retrieve(session_id)
        root = session.agent
        tools: dict[str, Any] = {}
        for declaration in root.tools:
            if declaration.name == "ask_user" or declaration.name.startswith("platform__"):
                continue
            version = root.haas.tool_versions.get(declaration.name, "1")
            tools[declaration.name] = {"version": version, "parameters": declaration.parameters}
        self._check_handlers(tools)
        # После рестарта принятая, но ещё не выполненная попытка использует
        # ту же декларацию. Готовый результат не зависит от текущего handler.
        return {
            "agent_versions": {**session.haas.agent_versions, root.id: root.version},
            "root_agent": {"id": root.id, "tools": tools},
        }

    def _check_handlers(self, declarations: dict[str, Any]) -> None:
        for name, declaration in declarations.items():
            version = declaration["version"]
            handler = self._tools.get((name, version))
            if handler is None:
                raise _CallbackSchemaMismatch(
                    f"Нет реализации закреплённой функции {name}@{version}"
                )
            if handler._schema_mismatch(declaration["parameters"]):
                raise _CallbackSchemaMismatch(
                    f"Аргументы закреплённой функции {name}@{version} несовместимы с обработчиком"
                )

    def _callback_schema_mismatch(self, call: Delivery, pin: dict[str, Any]) -> bool:
        root = pin.get("root_agent")
        if root is None or root["id"] != call.agent_id:
            # Runtime snapshot не содержит схем других участников этой сессии.
            return False
        declaration = root["tools"].get(call.name)
        return (
            declaration is None
            or declaration["version"] != call.tool_version
            or self._tools[(call.name, call.tool_version)]._schema_mismatch(
                declaration["parameters"]
            )
        )

    def _session_token(self, session_id: str) -> str:
        """Отдельный постоянный ключ для пары получатель/сессия."""
        return hmac.new(self._token.encode(), session_id.encode(), "sha256").hexdigest()

    def _connect(self, session_id: str, *, restoring: bool = False) -> asyncio.Future[None]:
        task = self._streams.get(session_id)
        if task is None or task.done():
            ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            # Ошибку повторно получает attach; при фоновом восстановлении нет ожидающего.
            ready.add_done_callback(lambda f: None if f.cancelled() else f.exception())
            self._stream_errors.pop(session_id, None)
            self._ready[session_id] = ready
            self._streams[session_id] = asyncio.create_task(
                self._listen(session_id, ready, restoring=restoring), name=f"haas:sse:{session_id}"
            )
        return self._ready[session_id]

    async def _listen(
        self, session_id: str, ready: asyncio.Future[None], *, restoring: bool
    ) -> None:
        assert self._worker is not None
        try:
            binding = self._bindings[session_id]
            if "root_agent" in binding:
                self._check_handlers(binding["root_agent"]["tools"])
            else:
                # Ранние версии сохраняли только номера версий агентов.
                pin = await self._pin(session_id)
                binding = {**self._bindings[session_id], **pin}
                self._bindings[session_id] = binding
                await self._worker.io(self._store.bind, session_id, binding)
            attempt = 0
            while not self._closed:
                try:
                    async with aclosing(
                        self.client.sessions.events._frames(
                            session_id,
                            None,
                            receiver_id=self.receiver_id,
                            token=self._session_token(session_id),
                            ready=ready,
                            restoring=restoring,
                        )
                    ) as frames:
                        async for frame in frames:
                            if frame.name == "agent.action.assigned":
                                await self._accept(Delivery.model_validate(frame.data))
                            attempt = 0
                    return
                except APIStatusError as error:
                    if not ready.done() or error.status_code not in RETRYABLE_HTTP | {409}:
                        raise
                except APIConnectionError:
                    pass
                await asyncio.sleep(delay(None, attempt))
                attempt = min(attempt + 1, 5)
        except asyncio.CancelledError:
            if not ready.done():
                ready.cancel()
            raise
        except Exception as error:
            if not ready.done():
                ready.set_exception(error)
            self._stream_errors[session_id] = type(error).__name__
            logging.getLogger(__name__).warning("Поток SSE прерван: %s", type(error).__name__)
            if isinstance(error, APIStatusError) and error.status_code in {404, 410}:
                await self._worker.io(self._store.unbind, session_id)
                self._bindings.pop(session_id, None)

    async def attach(self, session_id: str) -> None:
        """Зарегистрировать исполнителя и дождаться открытия потока этой сессии."""
        if self._closed or self._worker is None:
            raise RuntimeError("Сначала откройте receiver context")
        async with self._lock:
            previous = self._bindings.get(session_id, {})
            limit = sum(self._limits)
            if previous.get("max_in_flight") != limit or not previous.get("enabled", True):
                pin = await self._pin(session_id)
                registration = {
                    "transport": "sse",
                    "stream_token": self._session_token(session_id),
                    "max_in_flight": limit,
                    "expected_revision": previous.get("revision", 0),
                }
                fingerprint = hashlib.sha256(
                    json.dumps(registration, sort_keys=True).encode()
                ).hexdigest()
                response = await self.client._request(
                    "PUT",
                    session_path(session_id) + f"/client-endpoints/{self.receiver_id}",
                    body=registration,
                    key=f"{self.receiver_id}:{fingerprint}",
                )
                binding = {**pin, "revision": response.json()["revision"], "max_in_flight": limit}
                await self._worker.io(self._store.bind, session_id, binding)
                self._bindings[session_id] = binding
            ready = self._connect(session_id)
        async with asyncio.timeout(self.client.timeout):
            await asyncio.shield(ready)

    async def detach(self, session_id: str) -> None:
        """Отключить исполнителя и сохранить ревизию для повторного подключения."""
        if self._worker is None or self._closed:
            raise RuntimeError("Сначала откройте receiver context")
        async with self._lock:
            binding = self._bindings.get(session_id)
            if binding is None or not binding.get("enabled", True):
                return
            response = await self.client._request(
                "DELETE",
                session_path(session_id) + f"/client-endpoints/{self.receiver_id}",
                retry_safe=True,
            )
            task = self._streams.pop(session_id, None)
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            disabled = {"enabled": False, "revision": response.json()["revision"]}
            await self._worker.io(self._store.bind, session_id, disabled)
            self._bindings[session_id] = disabled
            self._ready.pop(session_id, None)

    async def _accept(self, call: Delivery) -> None:
        worker = self._worker
        assert worker is not None
        if self.client.workspace_id is not None and self.client.workspace_id != call.workspace_id:
            raise ProtocolError("Назначение относится к другому workspace")
        pin = self._bindings[call.session_id]
        if pin["agent_versions"].get(call.agent_id) != call.agent_version:
            pin = {**pin, **await self._pin(call.session_id)}
            if pin["agent_versions"].get(call.agent_id) != call.agent_version:
                raise ProtocolError("Назначение не относится к закреплённой версии агента")
            self._bindings[call.session_id] = pin
            await worker.io(self._store.bind, call.session_id, pin)
        payload = call.model_dump()
        await worker.io(self._store.accept, payload)
        state = await worker.io(self._store.state, payload)
        if state == "accepted":
            if (call.name, call.tool_version) not in self._tools or self._callback_schema_mismatch(
                call, pin
            ):
                worker.last_error = WorkerFailure(
                    call_id=call.call_id,
                    attempt_id=call.attempt_id,
                    error_type="CallbackSchemaMismatch",
                )
                return
            worker.start(call)
        elif state == "result_ready":
            worker.start(call, await worker.io(self._store.result, payload))
