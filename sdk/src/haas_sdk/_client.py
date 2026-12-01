"""HTTP-клиенты с явным временем жизни и ограниченными повторами."""

import asyncio
import math
import os
import random
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self
from uuid import uuid4

import httpx

from ._errors import (
    RETRYABLE_HTTP,
    APIConnectionError,
    APITimeoutError,
    ReceiverSetupError,
    status_error,
)
from ._types import ExecutionParent, RunResult

if TYPE_CHECKING:
    from ._receiver import Receiver
    from ._tools import Tool, ToolCallContext


def validate_wait_timeout(value: float | None) -> None:
    if value is not None and (isinstance(value, bool) or not math.isfinite(value) or value <= 0):
        raise ValueError("timeout должен быть положительным конечным числом")


def command_key(value: str | None) -> str:
    """Создать один ключ команды либо проверить переданный приложением."""
    key = value if value is not None else str(uuid4())
    if not 1 <= len(key) <= 200:
        raise ValueError("Idempotency-Key должен содержать 1–200 символов")
    return key


def settings(api_key: str | None, base_url: str | None) -> tuple[str, str]:
    key = os.getenv("HAAS_API_KEY", "") if api_key is None else api_key
    url = (base_url or os.getenv("HAAS_BASE_URL") or "http://127.0.0.1:19090/v1").rstrip("/")
    parsed = httpx.URL(url)
    if parsed.scheme not in {"http", "https"} or not parsed.host or parsed.query or parsed.fragment:
        raise ValueError("base_url должен быть HTTP(S) URL без query/fragment")
    return key, url if url.endswith("/v1") else url + "/v1"


def access_headers(api_key: str, workspace_id: str | None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    if workspace_id:
        headers["X-Workspace-ID"] = workspace_id
    return headers


def request_target(
    base_url: str,
    path: str,
    *,
    public: bool,
    api_key: str,
    workspace_id: str | None,
    key: str | None,
) -> tuple[str, dict[str, str]]:
    """У служебных публичных ручек собственный корень URL и нет заголовков авторизации."""
    if public:
        return base_url.removesuffix("/v1") + "/" + path, {}
    headers = access_headers(api_key, workspace_id)
    if key is not None:
        headers["Idempotency-Key"] = command_key(key)
    return base_url + "/" + path.lstrip("/"), headers


def delay(response: httpx.Response | None, index: int) -> float:
    if response is not None:
        try:
            value = float(response.headers.get("retry-after", ""))
            if math.isfinite(value) and value >= 0:
                return min(value, 30.0)
        except ValueError:
            pass
    return min(0.2 * 2**index, 5.0) * random.uniform(0.75, 1.0)


class AsyncHaaS:
    """Асинхронный runtime-клиент; фоновые исполнители запускаются отдельно."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        workspace_id: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
        stream_http_client: httpx.AsyncClient | None = None,
    ) -> None:
        from ._agents import AsyncAgents
        from ._management import Management
        from ._resources import AsyncFiles, AsyncSessions

        if max_retries < 0 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Нужны положительный timeout и неотрицательный max_retries")
        self._api_key, self.base_url = settings(api_key, base_url)
        self.workspace_id = (
            workspace_id if workspace_id is not None else os.getenv("HAAS_WORKSPACE_ID")
        )
        self.timeout, self.max_retries = timeout, max_retries
        if http_client is not None and stream_http_client is http_client:
            raise ValueError("Для HTTP и SSE нужны клиенты с разными пулами соединений")
        self._owns_http = http_client is None
        self._owns_stream_http = stream_http_client is None
        self._http = http_client or httpx.AsyncClient()
        # Долгая подписка не занимает соединение, нужное для heartbeat и результата.
        self._stream_http = stream_http_client or httpx.AsyncClient(
            limits=httpx.Limits(max_connections=None)
        )
        self._closed = False
        self.management = Management(self._management_json)
        self.agents = AsyncAgents(self)
        self.sessions, self.files = AsyncSessions(self), AsyncFiles(self)

    def receiver(
        self,
        *,
        tools: Sequence["Tool[Any, Any]"],
        store: str | Path | None = None,
        receiver_id: str | None = None,
        max_concurrency: int = 16,
        max_orchestration_concurrency: int = 64,
        shutdown_timeout: float = 5,
    ) -> "Receiver":
        """Исполнять декорированные функции по исходящим SSE-соединениям."""
        from ._receiver import Receiver

        return Receiver(
            self,
            tools=tools,
            store=store,
            receiver_id=receiver_id,
            max_concurrency=max_concurrency,
            max_orchestration_concurrency=max_orchestration_concurrency,
            shutdown_timeout=shutdown_timeout,
        )

    async def __aenter__(self) -> Self:
        if self._closed:
            raise RuntimeError("Клиент закрыт")
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Закрыть только собственный HTTP-клиент."""
        self._closed = True
        if self._owns_http:
            await self._http.aclose()
        if self._owns_stream_http:
            await self._stream_http.aclose()

    async def health(self) -> dict[str, Any]:
        """Проверить готовность HaaS."""
        response = await self._request("GET", "health", public=True)
        return response.json()

    async def _management_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = await self._request(method, path, **kwargs)
        return response.json()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: Any = None,
        key: str | None = None,
        retry_safe: bool = False,
        public: bool = False,
        timeout: float | None = None,
        files: Any = None,
        data: Any = None,
    ) -> httpx.Response:
        if self._closed:
            raise RuntimeError("Клиент закрыт")
        target, headers = request_target(
            self.base_url,
            path,
            public=public,
            api_key=self._api_key,
            workspace_id=self.workspace_id,
            key=key,
        )
        safe = method == "GET" or key is not None or retry_safe
        for index in range(self.max_retries + 1):
            response = None
            try:
                response = await self._http.request(
                    method,
                    target,
                    json=body,
                    params=params,
                    headers=headers,
                    timeout=timeout or self.timeout,
                    follow_redirects=False,
                    files=files,
                    data=data,
                )
            except httpx.TransportError as error:
                if index == self.max_retries or not safe:
                    cls = (
                        APITimeoutError
                        if isinstance(error, httpx.TimeoutException)
                        else APIConnectionError
                    )
                    raise cls(idempotency_key=key) from None
            else:
                if 200 <= response.status_code < 300:
                    return response
                if (
                    not safe
                    or index == self.max_retries
                    or response.status_code not in RETRYABLE_HTTP
                ):
                    raise status_error(response, key)
            await asyncio.sleep(delay(response, index))
        raise AssertionError("Недостижимая ветка")

    async def run(
        self,
        *,
        agent_id: str,
        input: Any,
        expected_agent_versions: Mapping[str, int] | None = None,
        receiver: "Receiver | None" = None,
        parent: "ExecutionParent | ToolCallContext | None" = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
    ) -> RunResult:
        """Принять сессию и дождаться именно её первого turn; timeout не отменяет работу."""
        validate_wait_timeout(timeout)
        key = command_key(idempotency_key)
        session = await self.sessions.create(
            agent_id=agent_id,
            input=input,
            parent=parent,
            expected_agent_versions=expected_agent_versions,
            idempotency_key=key,
        )
        if receiver is not None:
            try:
                await receiver.attach(session.id)
            except Exception as error:
                raise ReceiverSetupError(session.id, session.initial_turn_id, key) from error
        return await self.sessions.turns.wait(session.id, session.initial_turn_id, timeout=timeout)


class HaaS:
    """Синхронный HTTP-клиент без скрытого event loop или фонового потока."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        workspace_id: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
        stream_http_client: httpx.Client | None = None,
    ) -> None:
        from ._agents import Agents
        from ._management import Management
        from ._sync_resources import Files, Sessions

        if max_retries < 0 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Нужны положительный timeout и неотрицательный max_retries")
        self._api_key, self.base_url = settings(api_key, base_url)
        self.workspace_id = (
            workspace_id if workspace_id is not None else os.getenv("HAAS_WORKSPACE_ID")
        )
        self.timeout, self.max_retries = timeout, max_retries
        if http_client is not None and stream_http_client is http_client:
            raise ValueError("Для HTTP и SSE нужны клиенты с разными пулами соединений")
        self._owns_http = http_client is None
        self._owns_stream_http = stream_http_client is None
        self._http = http_client or httpx.Client()
        # Долгая подписка не занимает соединение, нужное для heartbeat и результата.
        self._stream_http = stream_http_client or httpx.Client(
            limits=httpx.Limits(max_connections=None)
        )
        self._closed = False
        self.management = Management(self._management_json)
        self.agents = Agents(self)
        self.sessions, self.files = Sessions(self), Files(self)

    def __enter__(self) -> Self:
        if self._closed:
            raise RuntimeError("Клиент закрыт")
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def close(self) -> None:
        """Закрыть только собственный HTTP-клиент."""
        self._closed = True
        if self._owns_http:
            self._http.close()
        if self._owns_stream_http:
            self._stream_http.close()

    def health(self) -> dict[str, Any]:
        """Проверить готовность HaaS."""
        response = self._request("GET", "health", public=True)
        return response.json()

    def _management_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return self._request(method, path, **kwargs).json()

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: Any = None,
        key: str | None = None,
        retry_safe: bool = False,
        public: bool = False,
        timeout: float | None = None,
        files: Any = None,
        data: Any = None,
    ) -> httpx.Response:
        if self._closed:
            raise RuntimeError("Клиент закрыт")
        target, headers = request_target(
            self.base_url,
            path,
            public=public,
            api_key=self._api_key,
            workspace_id=self.workspace_id,
            key=key,
        )
        safe = method == "GET" or key is not None or retry_safe
        for index in range(self.max_retries + 1):
            response = None
            try:
                response = self._http.request(
                    method,
                    target,
                    json=body,
                    params=params,
                    headers=headers,
                    timeout=timeout or self.timeout,
                    follow_redirects=False,
                    files=files,
                    data=data,
                )
            except httpx.TransportError as error:
                if index == self.max_retries or not safe:
                    cls = (
                        APITimeoutError
                        if isinstance(error, httpx.TimeoutException)
                        else APIConnectionError
                    )
                    raise cls(idempotency_key=key) from None
            else:
                if 200 <= response.status_code < 300:
                    return response
                if (
                    not safe
                    or index == self.max_retries
                    or response.status_code not in RETRYABLE_HTTP
                ):
                    raise status_error(response, key)
            time.sleep(delay(response, index))
        raise AssertionError("Недостижимая ветка")

    def run(
        self,
        *,
        agent_id: str,
        input: Any,
        expected_agent_versions: Mapping[str, int] | None = None,
        parent: "ExecutionParent | ToolCallContext | None" = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
    ) -> RunResult:
        """Принять сессию и ждать результат первого хода."""
        validate_wait_timeout(timeout)
        session = self.sessions.create(
            agent_id=agent_id,
            input=input,
            parent=parent,
            expected_agent_versions=expected_agent_versions,
            idempotency_key=idempotency_key,
        )
        return self.sessions.turns.wait(session.id, session.initial_turn_id, timeout=timeout)
