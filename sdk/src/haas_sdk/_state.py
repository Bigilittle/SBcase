"""Версионные записи приложения; SDK не интерпретирует содержимое value."""

from typing import TYPE_CHECKING
from urllib.parse import quote

from pydantic import JsonValue

from ._client import command_key
from ._resources import session_path
from ._types import State, parse

if TYPE_CHECKING:
    from ._client import AsyncHaaS, HaaS


def state_path(session_id: str, collection: str, key: str) -> str:
    if not 1 <= len(key) <= 200 or key in {".", ".."} or "/" in key:
        raise ValueError("Ключ должен содержать 1–200 символов без разделителей пути")
    return session_path(session_id) + f"/{collection}/" + quote(key, safe="")


class AsyncRecipeState:
    def __init__(self, client: "AsyncHaaS") -> None:
        self._client = client

    async def retrieve(self, session_id: str, key: str) -> State:
        response = await self._client._request("GET", state_path(session_id, "recipe-state", key))
        return parse(State, response.json())

    async def update(
        self,
        session_id: str,
        key: str,
        *,
        value: JsonValue,
        expected_revision: int,
        idempotency_key: str | None = None,
    ) -> State:
        """Записать значение при совпадении версии."""
        response = await self._client._request(
            "PUT",
            state_path(session_id, "recipe-state", key),
            body={"value": value, "expected_revision": expected_revision},
            key=command_key(idempotency_key),
        )
        return parse(State, response.json())


class RecipeState:
    def __init__(self, client: "HaaS") -> None:
        self._client = client

    def retrieve(self, session_id: str, key: str) -> State:
        response = self._client._request("GET", state_path(session_id, "recipe-state", key))
        return parse(State, response.json())

    def update(
        self,
        session_id: str,
        key: str,
        *,
        value: JsonValue,
        expected_revision: int,
        idempotency_key: str | None = None,
    ) -> State:
        """Записать значение при совпадении версии."""
        response = self._client._request(
            "PUT",
            state_path(session_id, "recipe-state", key),
            body={"value": value, "expected_revision": expected_revision},
            key=command_key(idempotency_key),
        )
        return parse(State, response.json())
