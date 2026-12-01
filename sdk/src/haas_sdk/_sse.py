"""Поток событий сессии и приватных назначений. Курсор относится к публичному журналу."""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Iterator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import httpx

from ._client import access_headers, command_key, delay
from ._errors import RETRYABLE_HTTP, APIStatusError, ProtocolError, status_error
from ._resources import session_path
from ._types import SessionEvent, parse

if TYPE_CHECKING:
    from ._client import AsyncHaaS, HaaS


@dataclass
class Frame:
    name: str
    event_id: str | None
    data: dict[str, Any]


class Decoder:
    """Разбирать только завершённые SSE-кадры, включая многострочное поле data."""

    def __init__(self) -> None:
        self.name = ""
        self.event_id: str | None = None
        self.lines: list[str] = []
        self.first = True
        self.partial: list[str] = []
        self.ended_cr = False

    def feed(self, text: str) -> Iterator[Frame]:
        """SSE допускает CR, LF и CRLF. Разделители Unicode могут быть частью данных."""
        if not text:
            return
        if self.ended_cr:
            text = text.removeprefix("\n")
        self.ended_cr = text.endswith("\r")
        parts = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for line in parts[:-1]:
            self.partial.append(line)
            frame = self.line("".join(self.partial))
            self.partial.clear()
            if frame is not None:
                yield frame
        if parts[-1]:
            self.partial.append(parts[-1])

    def line(self, line: str) -> Frame | None:
        if self.first:
            line = line.removeprefix("\ufeff")
            self.first = False
        if not line:
            frame = None
            if self.lines:
                try:
                    data = json.loads("\n".join(self.lines))
                except ValueError:
                    raise ProtocolError("Сервер прислал некорректный JSON в SSE") from None
                if not self.name or not isinstance(data, dict):
                    raise ProtocolError("Назначение или событие SSE имеет неверный формат")
                frame = Frame(self.name, self.event_id, data)
            self.lines.clear()
            self.name, self.event_id = "", None
            return frame
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            self.name = value
        elif field == "id" and "\x00" not in value:
            self.event_id = value
        elif field == "data":
            self.lines.append(value)
        return None


def _validate(frame: Frame, session_id: str, private: bool) -> None:
    if frame.data.get("session_id") != session_id:
        raise ProtocolError("Событие относится к другой сессии")
    if frame.name == "agent.action.assigned":
        if not private or frame.event_id is not None:
            raise ProtocolError("Некорректное приватное назначение SSE")
    elif (
        not frame.name.startswith("agent.session.")
        or not frame.event_id
        or frame.data.get("event_id") != frame.event_id
        or frame.data.get("type") != frame.name
    ):
        raise ProtocolError("Тип или курсор события журнала не совпадает с кадром SSE")


def _headers(client: "HaaS | AsyncHaaS", cursor: str | None, token: str | None) -> dict[str, str]:
    headers = access_headers(client._api_key, client.workspace_id)
    headers["Accept"] = "text/event-stream"
    if cursor is not None:
        headers["Last-Event-ID"] = cursor
    if token is not None:
        headers["X-Receiver-Token"] = token
    return headers


def _response(response: httpx.Response) -> None:
    if response.status_code != 200:
        raise status_error(response, None)
    media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media != "text/event-stream":
        raise ProtocolError("HaaS вернул ответ, отличный от text/event-stream")
    response.encoding = "utf-8"


class AsyncEvents:
    def __init__(self, client: "AsyncHaaS") -> None:
        self.client = client

    async def create(
        self,
        session_id: str,
        events: Sequence[Mapping[str, Any]],
        *,
        idempotency_key: str | None = None,
    ) -> str | None:
        """Принять пакет входных событий. При принятии сообщения вернуть ID хода из заголовка."""
        response = await self.client._request(
            "POST",
            session_path(session_id) + "/events",
            body={"events": [dict(event) for event in events]},
            key=command_key(idempotency_key),
        )
        return response.headers.get("X-HAAS-Turn-ID")

    async def _frames(
        self,
        session_id: str,
        cursor: str | None,
        *,
        receiver_id: str | None = None,
        token: str | None = None,
        ready: asyncio.Future[None] | None = None,
        restoring: bool = False,
    ) -> AsyncGenerator[Frame, None]:
        path = self.client.base_url + "/" + session_path(session_id) + "/events"
        attempt = 0
        while not self.client._closed:
            response = None
            try:
                async with self.client._stream_http.stream(
                    "GET",
                    path,
                    headers=_headers(self.client, cursor, token),
                    params={"receiver_id": receiver_id} if receiver_id else {},
                    timeout=httpx.Timeout(self.client.timeout, read=None),
                    follow_redirects=False,
                ) as response:
                    if response.status_code != 200:
                        await response.aread()
                    _response(response)
                    if ready is not None and not ready.done():
                        ready.set_result(None)
                    decoder = Decoder()
                    async for chunk in response.aiter_text():
                        for frame in decoder.feed(chunk):
                            _validate(frame, session_id, receiver_id is not None)
                            if frame.event_id:
                                cursor = frame.event_id
                            attempt = 0
                            yield frame
            except APIStatusError as error:
                # Оборванное соединение исполнителя может ещё удерживать серверную аренду.
                occupied = (
                    error.status_code == 409 and ready is not None and (restoring or ready.done())
                )
                if not occupied and error.status_code not in RETRYABLE_HTTP:
                    raise
            except httpx.TransportError:
                pass
            await asyncio.sleep(delay(response, attempt))
            attempt = min(attempt + 1, 5)

    async def stream(
        self, session_id: str, *, last_event_id: str | None = None
    ) -> AsyncGenerator[SessionEvent, None]:
        """Читать журнал; после обрыва продолжить с последнего публичного события."""
        async with aclosing(self._frames(session_id, last_event_id)) as frames:
            async for frame in frames:
                yield parse(SessionEvent, frame.data)


class Events:
    def __init__(self, client: "HaaS") -> None:
        self.client = client

    def create(
        self,
        session_id: str,
        events: Sequence[Mapping[str, Any]],
        *,
        idempotency_key: str | None = None,
    ) -> str | None:
        """Принять пакет входных событий. При принятии сообщения вернуть ID хода из заголовка."""
        response = self.client._request(
            "POST",
            session_path(session_id) + "/events",
            body={"events": [dict(event) for event in events]},
            key=command_key(idempotency_key),
        )
        return response.headers.get("X-HAAS-Turn-ID")

    def stream(
        self, session_id: str, *, last_event_id: str | None = None
    ) -> Iterator[SessionEvent]:
        """Читать события с автоматическим переподключением до закрытия итератора."""
        path = self.client.base_url + "/" + session_path(session_id) + "/events"
        cursor, attempt = last_event_id, 0
        while not self.client._closed:
            response = None
            try:
                with self.client._stream_http.stream(
                    "GET",
                    path,
                    headers=_headers(self.client, cursor, None),
                    timeout=httpx.Timeout(self.client.timeout, read=None),
                    follow_redirects=False,
                ) as response:
                    if response.status_code != 200:
                        response.read()
                    _response(response)
                    decoder = Decoder()
                    for chunk in response.iter_text():
                        for frame in decoder.feed(chunk):
                            _validate(frame, session_id, False)
                            cursor, attempt = frame.event_id, 0
                            yield parse(SessionEvent, frame.data)
            except APIStatusError as error:
                if error.status_code not in RETRYABLE_HTTP:
                    raise
            except httpx.TransportError:
                pass
            time.sleep(delay(response, attempt))
            attempt = min(attempt + 1, 5)
