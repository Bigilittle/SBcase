"""Создание и перенос сценариев через management API."""

from collections.abc import Mapping, Sequence
from typing import Any, TypedDict, Unpack

from ._client import command_key
from ._resources import AsyncResource, identifier
from ._sync_resources import SyncResource
from ._tools import Tool
from ._types import Agent, AsyncPage, Page, Resource, parse


class AgentFields(TypedDict, total=False):
    """Изменяемые поля конфигурации. Переданное явно значение null сохраняется."""

    name: str | None
    description: str | None
    instructions: str | None
    tools: Sequence[Tool[Any, Any] | Mapping[str, Any]] | None
    platform_tools: Sequence[Mapping[str, Any]] | None
    haas: Mapping[str, Any] | None
    metadata: Mapping[str, str] | None


def body_for(fields: AgentFields) -> dict[str, Any]:
    body: dict[str, Any] = dict(fields)
    tools = fields.get("tools")
    if tools is None:
        return body
    options = dict(fields.get("haas") or {})
    versions = dict(options.get("tool_versions") or {})
    declarations = []
    for item in tools:
        if isinstance(item, Tool):
            declarations.append(
                {
                    "type": "function",
                    "name": item.name,
                    "description": item.description,
                    "parameters": item.parameters,
                }
            )
            if item.name in versions and versions[item.name] != item.version:
                raise ValueError(f"Версия обработчика {item.name} отличается от tool_versions")
            versions[item.name] = item.version
        else:
            declarations.append(dict(item))
    body["tools"] = declarations
    if versions:
        body["haas"] = {**options, "tool_versions": versions}
    return body


def agent_path(agent_id: str, version: int | None = None) -> str:
    path = "management/agents/" + identifier(agent_id)
    if version is None:
        return path
    if isinstance(version, bool) or version < 1:
        raise ValueError("Версия агента должна быть положительным целым")
    return f"{path}/versions/{version}"


def import_target(
    agent_id: str | None, expected_version: int | None
) -> tuple[str, str, dict[str, int]]:
    if agent_id is None and expected_version is None:
        return "POST", "management/agents/import", {}
    if (
        agent_id is None
        or expected_version is None
        or isinstance(expected_version, bool)
        or expected_version < 1
    ):
        raise ValueError("Для замены сценария нужны agent_id и положительная expected_version")
    return "PUT", agent_path(agent_id) + "/import", {"expected_version": expected_version}


class Agents(SyncResource):
    def create(
        self, *, model: str, idempotency_key: str | None = None, **fields: Unpack[AgentFields]
    ) -> Agent:
        response = self._client._request(
            "POST",
            "management/agents",
            body={**body_for(fields), "model": model},
            key=command_key(idempotency_key),
        )
        return parse(Agent, response.json())

    def retrieve(self, agent_id: str, *, version: int | None = None) -> Agent:
        response = self._client._request("GET", agent_path(agent_id, version))
        return parse(Agent, response.json())

    def list(
        self, *, after: str | None = None, limit: int = 20, order: str = "desc"
    ) -> Page[Agent]:
        return self._page(
            "management/agents", Agent, {"after": after, "limit": limit, "order": order}
        )

    def update(
        self,
        agent_id: str,
        *,
        model: str | None = None,
        idempotency_key: str | None = None,
        **fields: Unpack[AgentFields],
    ) -> Agent:
        body = body_for(fields)
        if model is not None:
            body["model"] = model
        response = self._client._request(
            "POST", agent_path(agent_id), body=body, key=command_key(idempotency_key)
        )
        return parse(Agent, response.json())

    def delete(self, agent_id: str) -> Resource:
        response = self._client._request("DELETE", agent_path(agent_id))
        return parse(Resource, response.json())

    def export(self, agent_id: str) -> dict[str, Any]:
        response = self._client._request("GET", agent_path(agent_id) + "/export")
        return response.json()

    def import_scenario(
        self,
        scenario: Mapping[str, Any],
        *,
        agent_id: str | None = None,
        expected_version: int | None = None,
        idempotency_key: str | None = None,
    ) -> Agent:
        method, path, params = import_target(agent_id, expected_version)
        response = self._client._request(
            method, path, body=dict(scenario), params=params, key=command_key(idempotency_key)
        )
        return parse(Agent, response.json())


class AsyncAgents(AsyncResource):
    async def create(
        self, *, model: str, idempotency_key: str | None = None, **fields: Unpack[AgentFields]
    ) -> Agent:
        response = await self._client._request(
            "POST",
            "management/agents",
            body={**body_for(fields), "model": model},
            key=command_key(idempotency_key),
        )
        return parse(Agent, response.json())

    async def retrieve(self, agent_id: str, *, version: int | None = None) -> Agent:
        response = await self._client._request("GET", agent_path(agent_id, version))
        return parse(Agent, response.json())

    async def list(
        self, *, after: str | None = None, limit: int = 20, order: str = "desc"
    ) -> AsyncPage[Agent]:
        return await self._page(
            "management/agents", Agent, {"after": after, "limit": limit, "order": order}
        )

    async def update(
        self,
        agent_id: str,
        *,
        model: str | None = None,
        idempotency_key: str | None = None,
        **fields: Unpack[AgentFields],
    ) -> Agent:
        body = body_for(fields)
        if model is not None:
            body["model"] = model
        response = await self._client._request(
            "POST", agent_path(agent_id), body=body, key=command_key(idempotency_key)
        )
        return parse(Agent, response.json())

    async def delete(self, agent_id: str) -> Resource:
        response = await self._client._request("DELETE", agent_path(agent_id))
        return parse(Resource, response.json())

    async def export(self, agent_id: str) -> dict[str, Any]:
        response = await self._client._request("GET", agent_path(agent_id) + "/export")
        return response.json()

    async def import_scenario(
        self,
        scenario: Mapping[str, Any],
        *,
        agent_id: str | None = None,
        expected_version: int | None = None,
        idempotency_key: str | None = None,
    ) -> Agent:
        method, path, params = import_target(agent_id, expected_version)
        response = await self._client._request(
            method, path, body=dict(scenario), params=params, key=command_key(idempotency_key)
        )
        return parse(Agent, response.json())
