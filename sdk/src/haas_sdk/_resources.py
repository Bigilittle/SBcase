"""Асинхронные ресурсы runtime API без управления конфигурациями агентов."""

import asyncio
import math
import re
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, TypeVar

from ._client import command_key, validate_wait_timeout
from ._errors import ProtocolError, WaitTimeoutError, retry_interrupted_poll
from ._types import (
    AcceptedTurn,
    AsyncPage,
    Endpoint,
    ExecutionParent,
    File,
    Item,
    Participant,
    RequiredAction,
    Resource,
    RestoreReceipt,
    RunResult,
    Session,
    SessionCreated,
    Turn,
    TurnReference,
    parse,
    turn_questions,
    turn_result,
    wait_status,
)

if TYPE_CHECKING:
    from ._client import AsyncHaaS
    from ._tools import ToolCallContext

T = TypeVar("T")


def identifier(value: str) -> str:
    if value in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", value):
        raise ValueError("Некорректный ID ресурса")
    return value


def session_path(session_id: str) -> str:
    return "agents/sessions/" + identifier(session_id)


def message_input(value: Any) -> Any:
    return (
        [{"type": "message", "role": "user", "content": value}] if isinstance(value, str) else value
    )


def parent_reference(parent: "ExecutionParent | ToolCallContext") -> dict[str, str]:
    """Передать только публичные идентификаторы родителя."""
    result = {"session_id": parent.session_id, "turn_id": parent.turn_id}
    if parent.call_id is not None:
        result["call_id"] = parent.call_id
    return result


class AsyncResource:
    def __init__(self, client: "AsyncHaaS") -> None:
        self._client = client

    async def _page(self, path: str, model: type[T], params: dict[str, Any]) -> AsyncPage[T]:
        params = {key: value for key, value in params.items() if value is not None}
        response = await self._client._request("GET", path, params=params)
        raw = response.json()
        page: AsyncPage[T] = AsyncPage(
            data=[parse(model, value) for value in raw["data"]],
            has_more=raw["has_more"],
            first_id=raw.get("first_id"),
            last_id=raw.get("last_id"),
        )
        if page.has_more:
            if not page.data or not page.last_id or page.last_id == params.get("after"):
                raise ProtocolError("Сервер вернул некорректный курсор следующей страницы")
            page._next = lambda: self._page(path, model, {**params, "after": page.last_id})
        return page


class AsyncItems(AsyncResource):
    async def list(
        self, session_id: str, *, after: str | None = None, limit: int = 20, order: str = "desc"
    ) -> AsyncPage[Item]:
        return await self._page(
            session_path(session_id) + "/items",
            Item,
            {"after": after, "limit": limit, "order": order},
        )


class AsyncTurnItems(AsyncResource):
    async def list(
        self,
        session_id: str,
        turn_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> AsyncPage[Item]:
        path = session_path(session_id) + f"/turns/{identifier(turn_id)}/items"
        return await self._page(path, Item, {"after": after, "limit": limit, "order": order})


class AsyncTurns(AsyncResource):
    def __init__(self, client: "AsyncHaaS") -> None:
        super().__init__(client)
        self.items = AsyncTurnItems(client)

    async def retrieve(self, session_id: str, turn_id: str) -> Turn:
        response = await self._client._request(
            "GET", session_path(session_id) + f"/turns/{identifier(turn_id)}"
        )
        return parse(Turn, response.json())

    async def children(
        self,
        session_id: str,
        turn_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "asc",
    ) -> AsyncPage[TurnReference]:
        """Прочитать прямые дочерние ходы выбранного хода."""
        return await self._page(
            session_path(session_id) + f"/turns/{identifier(turn_id)}/children",
            TurnReference,
            {"after": after, "limit": limit, "order": order},
        )

    async def list(
        self,
        session_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> AsyncPage[Turn]:
        return await self._page(
            session_path(session_id) + "/turns",
            Turn,
            {"after": after, "limit": limit, "order": order},
        )

    async def resume(
        self,
        session_id: str,
        turn_id: str,
        *,
        max_model_calls: int | None = None,
        parent_call_id: str | None = None,
        additional_model_calls: int | None = None,
        idempotency_key: str | None = None,
    ) -> Turn:
        """Продолжить ход с абсолютным лимитом или дополнительным бюджетом от родителя."""
        body = {
            key: value
            for key, value in {
                "max_model_calls": max_model_calls,
                "parent_call_id": parent_call_id,
                "additional_model_calls": additional_model_calls,
            }.items()
            if value is not None
        }
        response = await self._client._request(
            "POST",
            session_path(session_id) + f"/turns/{identifier(turn_id)}/resume",
            body=body,
            key=command_key(idempotency_key),
        )
        return parse(Turn, response.json())

    async def wait(
        self,
        session_id: str,
        turn_id: str,
        *,
        timeout: float | None = None,
        poll_interval: float = 1.0,
    ) -> RunResult:
        validate_wait_timeout(timeout)
        try:
            async with asyncio.timeout(timeout):
                return await self._wait(
                    session_id, turn_id, timeout=timeout, poll_interval=poll_interval
                )
        except TimeoutError:
            raise WaitTimeoutError(session_id, turn_id) from None

    async def _wait(
        self,
        session_id: str,
        turn_id: str,
        *,
        timeout: float | None = None,
        poll_interval: float = 1.0,
    ) -> RunResult:
        """Ждать точный turn; чтение не выполняет функции и не отменяет работу."""
        if not math.isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("poll_interval должен быть положительным")
        if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("timeout должен быть положительным")
        deadline = None if timeout is None else time.monotonic() + timeout
        parents: dict[str, ExecutionParent | None] = {}
        while True:
            if deadline is not None and time.monotonic() >= deadline:
                raise WaitTimeoutError(session_id, turn_id)
            with retry_interrupted_poll():
                turn = await self.retrieve(session_id, turn_id)
                actions: list[RequiredAction] = []
                status = turn.status
                if status not in {"completed", "failed", "cancelled"}:
                    snapshot = await self._client.sessions.retrieve(session_id)
                    while True:
                        actions, missing = turn_questions(
                            session_id, turn_id, snapshot.required_actions, parents
                        )
                        if not missing:
                            break
                        for child_id in missing:
                            child = await self.retrieve(session_id, child_id)
                            parents[child_id] = child.execution_parent
                outcome = wait_status(turn, actions)
                if outcome is not None:
                    items: list[Item] = []
                    page = await self.items.list(session_id, turn_id, order="asc", limit=100)
                    while True:
                        items.extend(page.data)
                        if not page.has_more:
                            break
                        page = await page.get_next_page()
                    return turn_result(session_id, turn_id, outcome, turn, items, actions)
            duration = (
                poll_interval
                if deadline is None
                else min(poll_interval, max(0, deadline - time.monotonic()))
            )
            await asyncio.sleep(duration)


class AsyncMessages(AsyncResource):
    async def create(
        self,
        session_id: str,
        *,
        input: Any,
        participant_id: str | None = None,
        max_model_calls: int | None = None,
        parent_call_id: str | None = None,
        execution_parent: "ExecutionParent | ToolCallContext | None" = None,
        idempotency_key: str | None = None,
    ) -> AcceptedTurn:
        event: dict[str, Any] = {
            "type": "agent.session.input.message",
            "input": message_input(input),
        }
        if max_model_calls is not None:
            event["max_model_calls"] = max_model_calls
        if participant_id is not None:
            event["participant_id"] = participant_id
        if parent_call_id is not None:
            event["parent_call_id"] = parent_call_id
        if execution_parent is not None:
            event["execution_parent"] = parent_reference(execution_parent)
        key = command_key(idempotency_key)
        turn_id = await self._client.sessions.events.create(
            session_id, [event], idempotency_key=key
        )
        if not turn_id:
            raise ProtocolError("HaaS не вернул X-HAAS-Turn-ID принятого сообщения")
        return AcceptedTurn(session_id=session_id, turn_id=turn_id, idempotency_key=key)


class AsyncActions(AsyncResource):
    async def answer(
        self,
        session_id: str,
        *,
        call_id: str,
        turn_id: str,
        text: str,
        idempotency_key: str | None = None,
    ) -> None:
        """Отправить ответ пользователя на открытый вопрос ask_user."""
        await self._client.sessions.events.create(
            session_id,
            [
                {
                    "type": "agent.session.input.tool_result",
                    "turn_id": turn_id,
                    "call_id": call_id,
                    "success": True,
                    "output": text,
                }
            ],
            idempotency_key=idempotency_key,
        )

    async def cancel(
        self,
        session_id: str,
        *,
        turn_id: str | None = None,
        participant_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> None:
        event = {"type": "agent.session.input.cancel"}
        if turn_id is not None:
            event["turn_id"] = turn_id
        if participant_id is not None:
            event["participant_id"] = participant_id
        await self._client.sessions.events.create(
            session_id, [event], idempotency_key=idempotency_key
        )


class AsyncParticipants(AsyncResource):
    async def create(
        self,
        session_id: str,
        *,
        agent_id: str,
        input: Any = None,
        name: str | None = None,
        agent_version: int | None = None,
        parent_call_id: str | None = None,
        max_model_calls: int | None = None,
        idempotency_key: str | None = None,
    ) -> Participant:
        body = {
            key: value
            for key, value in {
                "agent_id": agent_id,
                "input": input,
                "name": name,
                "agent_version": agent_version,
                "parent_call_id": parent_call_id,
                "max_model_calls": max_model_calls,
            }.items()
            if value is not None
        }
        response = await self._client._request(
            "POST",
            session_path(session_id) + "/participants",
            body=body,
            key=command_key(idempotency_key),
        )
        return parse(Participant, response.json())

    async def retrieve(self, session_id: str, participant_id: str) -> Participant:
        response = await self._client._request(
            "GET", session_path(session_id) + f"/participants/{identifier(participant_id)}"
        )
        return parse(Participant, response.json())

    async def list(
        self, session_id: str, *, after: str | None = None, limit: int = 20, order: str = "asc"
    ) -> AsyncPage[Participant]:
        return await self._page(
            session_path(session_id) + "/participants",
            Participant,
            {"after": after, "limit": limit, "order": order},
        )

    async def items(
        self,
        session_id: str,
        participant_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> AsyncPage[Item]:
        return await self._page(
            session_path(session_id) + f"/participants/{identifier(participant_id)}/items",
            Item,
            {"after": after, "limit": limit, "order": order},
        )


class AsyncSessions(AsyncResource):
    def __init__(self, client: "AsyncHaaS") -> None:
        super().__init__(client)
        self.turns, self.messages = AsyncTurns(client), AsyncMessages(client)
        self.items, self.actions = AsyncItems(client), AsyncActions(client)
        from ._sse import AsyncEvents
        from ._state import AsyncRecipeState

        self.participants = AsyncParticipants(client)
        self.recipe_state = AsyncRecipeState(client)
        self.events = AsyncEvents(client)

    async def snapshot(self, session_id: str) -> dict[str, Any]:
        """Скачать подписанный JSON, в том числе во время исполнения функции."""
        response = await self._client._request("GET", session_path(session_id) + "/snapshot")
        return response.json()

    async def restore(
        self, snapshot: Mapping[str, Any], *, idempotency_key: str | None = None
    ) -> RestoreReceipt:
        """Открыть независимую сессию из снимка без нового пользовательского сообщения."""
        response = await self._client._request(
            "POST", "agents/sessions/restore", body=dict(snapshot), key=command_key(idempotency_key)
        )
        return parse(RestoreReceipt, response.json())

    async def create(
        self,
        *,
        agent_id: str,
        input: Any,
        parent: "ExecutionParent | ToolCallContext | None" = None,
        metadata: dict[str, str] | None = None,
        expected_agent_versions: Mapping[str, int] | None = None,
        idempotency_key: str | None = None,
    ) -> SessionCreated:
        body: dict[str, Any] = {
            "agent_id": agent_id,
            "input": input,
        }
        if expected_agent_versions is not None:
            body["haas"] = {"expected_agent_versions": dict(expected_agent_versions)}
        if metadata is not None:
            body["metadata"] = metadata
        if parent is not None:
            body["execution_parent"] = parent_reference(parent)
        response = await self._client._request(
            "POST", "agents/sessions", body=body, key=command_key(idempotency_key)
        )
        return parse(SessionCreated, response.json())

    async def retrieve(self, session_id: str) -> Session:
        response = await self._client._request("GET", session_path(session_id))
        return parse(Session, response.json())

    async def list(
        self,
        *,
        agent_id: str | None = None,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> AsyncPage[Session]:
        return await self._page(
            "agents/sessions",
            Session,
            {"agent_id": agent_id, "after": after, "limit": limit, "order": order},
        )

    async def receivers(
        self, session_id: str, *, after: str | None = None, limit: int = 20, order: str = "asc"
    ) -> AsyncPage[Endpoint]:
        """Получить зарегистрированных исполнителей сессии."""
        return await self._page(
            session_path(session_id) + "/client-endpoints",
            Endpoint,
            {"after": after, "order": order, "limit": limit},
        )

    async def update(
        self,
        session_id: str,
        *,
        metadata: dict[str, str] | None = None,
        model: str | None = None,
        reset_context: bool = False,
        idempotency_key: str | None = None,
    ) -> Session:
        body: dict[str, Any] = {}
        if metadata is not None:
            body["metadata"] = metadata
        if model is not None:
            body["agent"] = {"model": model}
        if reset_context:
            body["reset_context"] = True
        response = await self._client._request(
            "POST",
            session_path(session_id),
            body=body,
            key=command_key(idempotency_key),
        )
        return parse(Session, response.json())

    async def delete(self, session_id: str) -> Resource:
        response = await self._client._request("DELETE", session_path(session_id))
        return parse(Resource, response.json())


class AsyncFiles(AsyncResource):
    async def create(
        self,
        *,
        file: tuple[str, bytes, str],
        purpose: str = "assistants",
        idempotency_key: str | None = None,
    ) -> File:
        response = await self._client._request(
            "POST",
            "files",
            files={"file": file},
            data={"purpose": purpose},
            key=command_key(idempotency_key),
        )
        return parse(File, response.json())

    async def retrieve(self, file_id: str) -> File:
        response = await self._client._request("GET", "files/" + identifier(file_id))
        return parse(File, response.json())

    async def list(
        self,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
        purpose: str | None = None,
    ) -> AsyncPage[File]:
        return await self._page(
            "files", File, {"after": after, "limit": limit, "order": order, "purpose": purpose}
        )

    async def content(self, file_id: str) -> bytes:
        response = await self._client._request("GET", f"files/{identifier(file_id)}/content")
        return response.content

    async def delete(self, file_id: str) -> Resource:
        response = await self._client._request("DELETE", f"files/{identifier(file_id)}")
        return parse(Resource, response.json())
