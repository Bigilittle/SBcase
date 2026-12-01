"""Синхронные ресурсы runtime API без управления конфигурациями агентов."""

import math
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, TypeVar

from ._client import command_key, validate_wait_timeout
from ._errors import ProtocolError, WaitTimeoutError, retry_interrupted_poll
from ._resources import identifier, message_input, parent_reference, session_path
from ._types import (
    AcceptedTurn,
    Endpoint,
    ExecutionParent,
    File,
    Item,
    Page,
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
    from ._client import HaaS
    from ._tools import ToolCallContext

T = TypeVar("T")


class SyncResource:
    def __init__(self, client: "HaaS") -> None:
        self._client = client

    def _page(self, path: str, model: type[T], params: dict[str, Any]) -> Page[T]:
        params = {key: value for key, value in params.items() if value is not None}
        response = self._client._request("GET", path, params=params)
        raw = response.json()
        page: Page[T] = Page(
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


class Items(SyncResource):
    def list(
        self, session_id: str, *, after: str | None = None, limit: int = 20, order: str = "desc"
    ) -> Page[Item]:
        return self._page(
            session_path(session_id) + "/items",
            Item,
            {"after": after, "limit": limit, "order": order},
        )


class TurnItems(SyncResource):
    def list(
        self,
        session_id: str,
        turn_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> Page[Item]:
        path = session_path(session_id) + f"/turns/{identifier(turn_id)}/items"
        return self._page(path, Item, {"after": after, "limit": limit, "order": order})


class Turns(SyncResource):
    def __init__(self, client: "HaaS") -> None:
        super().__init__(client)
        self.items = TurnItems(client)

    def retrieve(self, session_id: str, turn_id: str) -> Turn:
        response = self._client._request(
            "GET", session_path(session_id) + f"/turns/{identifier(turn_id)}"
        )
        return parse(Turn, response.json())

    def children(
        self,
        session_id: str,
        turn_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "asc",
    ) -> Page[TurnReference]:
        """Прочитать прямые дочерние ходы выбранного хода."""
        return self._page(
            session_path(session_id) + f"/turns/{identifier(turn_id)}/children",
            TurnReference,
            {"after": after, "limit": limit, "order": order},
        )

    def list(
        self,
        session_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> Page[Turn]:
        return self._page(
            session_path(session_id) + "/turns",
            Turn,
            {"after": after, "limit": limit, "order": order},
        )

    def resume(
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
        response = self._client._request(
            "POST",
            session_path(session_id) + f"/turns/{identifier(turn_id)}/resume",
            body=body,
            key=command_key(idempotency_key),
        )
        return parse(Turn, response.json())

    def wait(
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
        validate_wait_timeout(timeout)
        deadline = None if timeout is None else time.monotonic() + timeout
        parents: dict[str, ExecutionParent | None] = {}

        def time_remaining() -> float:
            if deadline is None:
                return math.inf
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WaitTimeoutError(session_id, turn_id)
            return remaining

        while True:
            time_remaining()
            with retry_interrupted_poll():
                turn = self.retrieve(session_id, turn_id)
                time_remaining()
                actions: list[RequiredAction] = []
                status = turn.status
                if status not in {"completed", "failed", "cancelled"}:
                    snapshot = self._client.sessions.retrieve(session_id)
                    time_remaining()
                    while True:
                        actions, missing = turn_questions(
                            session_id, turn_id, snapshot.required_actions, parents
                        )
                        if not missing:
                            break
                        for child_id in missing:
                            time_remaining()
                            child = self.retrieve(session_id, child_id)
                            parents[child_id] = child.execution_parent
                outcome = wait_status(turn, actions)
                if outcome is not None:
                    items: list[Item] = []
                    page = self.items.list(session_id, turn_id, order="asc", limit=100)
                    while True:
                        time_remaining()
                        items.extend(page.data)
                        if not page.has_more:
                            break
                        page = page.get_next_page()
                    return turn_result(session_id, turn_id, outcome, turn, items, actions)
            time.sleep(min(poll_interval, time_remaining()))


class Messages(SyncResource):
    def create(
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
        turn_id = self._client.sessions.events.create(session_id, [event], idempotency_key=key)
        if not turn_id:
            raise ProtocolError("HaaS не вернул X-HAAS-Turn-ID принятого сообщения")
        return AcceptedTurn(session_id=session_id, turn_id=turn_id, idempotency_key=key)


class Actions(SyncResource):
    def answer(
        self,
        session_id: str,
        *,
        call_id: str,
        turn_id: str,
        text: str,
        idempotency_key: str | None = None,
    ) -> None:
        """Отправить ответ пользователя на открытый вопрос ask_user."""
        self._client.sessions.events.create(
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

    def cancel(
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
        self._client.sessions.events.create(session_id, [event], idempotency_key=idempotency_key)


class Participants(SyncResource):
    def create(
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
        response = self._client._request(
            "POST",
            session_path(session_id) + "/participants",
            body=body,
            key=command_key(idempotency_key),
        )
        return parse(Participant, response.json())

    def retrieve(self, session_id: str, participant_id: str) -> Participant:
        response = self._client._request(
            "GET", session_path(session_id) + f"/participants/{identifier(participant_id)}"
        )
        return parse(Participant, response.json())

    def list(
        self, session_id: str, *, after: str | None = None, limit: int = 20, order: str = "asc"
    ) -> Page[Participant]:
        return self._page(
            session_path(session_id) + "/participants",
            Participant,
            {"after": after, "limit": limit, "order": order},
        )

    def items(
        self,
        session_id: str,
        participant_id: str,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> Page[Item]:
        return self._page(
            session_path(session_id) + f"/participants/{identifier(participant_id)}/items",
            Item,
            {"after": after, "limit": limit, "order": order},
        )


class Sessions(SyncResource):
    def __init__(self, client: "HaaS") -> None:
        super().__init__(client)
        self.turns, self.messages = Turns(client), Messages(client)
        self.items, self.actions = Items(client), Actions(client)
        from ._sse import Events
        from ._state import RecipeState

        self.participants = Participants(client)
        self.recipe_state = RecipeState(client)
        self.events = Events(client)

    def snapshot(self, session_id: str) -> dict[str, Any]:
        """Скачать подписанный JSON, в том числе во время исполнения функции."""
        response = self._client._request("GET", session_path(session_id) + "/snapshot")
        return response.json()

    def restore(
        self, snapshot: Mapping[str, Any], *, idempotency_key: str | None = None
    ) -> RestoreReceipt:
        """Открыть независимую сессию из снимка без нового пользовательского сообщения."""
        response = self._client._request(
            "POST", "agents/sessions/restore", body=dict(snapshot), key=command_key(idempotency_key)
        )
        return parse(RestoreReceipt, response.json())

    def create(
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
        response = self._client._request(
            "POST", "agents/sessions", body=body, key=command_key(idempotency_key)
        )
        return parse(SessionCreated, response.json())

    def retrieve(self, session_id: str) -> Session:
        response = self._client._request("GET", session_path(session_id))
        return parse(Session, response.json())

    def list(
        self,
        *,
        agent_id: str | None = None,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
    ) -> Page[Session]:
        return self._page(
            "agents/sessions",
            Session,
            {"agent_id": agent_id, "after": after, "limit": limit, "order": order},
        )

    def receivers(
        self, session_id: str, *, after: str | None = None, limit: int = 20, order: str = "asc"
    ) -> Page[Endpoint]:
        """Получить зарегистрированных исполнителей сессии."""
        return self._page(
            session_path(session_id) + "/client-endpoints",
            Endpoint,
            {"after": after, "order": order, "limit": limit},
        )

    def update(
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
        response = self._client._request(
            "POST",
            session_path(session_id),
            body=body,
            key=command_key(idempotency_key),
        )
        return parse(Session, response.json())

    def delete(self, session_id: str) -> Resource:
        response = self._client._request("DELETE", session_path(session_id))
        return parse(Resource, response.json())


class Files(SyncResource):
    def create(
        self,
        *,
        file: tuple[str, bytes, str],
        purpose: str = "assistants",
        idempotency_key: str | None = None,
    ) -> File:
        response = self._client._request(
            "POST",
            "files",
            files={"file": file},
            data={"purpose": purpose},
            key=command_key(idempotency_key),
        )
        return parse(File, response.json())

    def retrieve(self, file_id: str) -> File:
        response = self._client._request("GET", "files/" + identifier(file_id))
        return parse(File, response.json())

    def list(
        self,
        *,
        after: str | None = None,
        limit: int = 20,
        order: str = "desc",
        purpose: str | None = None,
    ) -> Page[File]:
        return self._page(
            "files", File, {"after": after, "limit": limit, "order": order, "purpose": purpose}
        )

    def content(self, file_id: str) -> bytes:
        response = self._client._request("GET", f"files/{identifier(file_id)}/content")
        return response.content

    def delete(self, file_id: str) -> Resource:
        response = self._client._request("DELETE", f"files/{identifier(file_id)}")
        return parse(Resource, response.json())
