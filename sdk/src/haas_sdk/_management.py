"""Каталоги и рабочие пространства. Операции возвращают JSON публичного контракта."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Generic, Literal, TypedDict, TypeVar, Unpack
from urllib.parse import quote

from ._client import command_key
from ._resources import identifier

T = TypeVar("T")


class WorkspaceFields(TypedDict, total=False):
    allowed_models: list[str] | None
    budget_period: Literal["day", "week", "month"] | None
    contour: Literal["", "ALPHA", "SIGMA"]
    default_model: str
    description: str
    ke_as: str
    max_concurrency: int | None
    owners: list[str]
    priority_concurrency: int | None
    token_budget: int | None
    workers: int


def segment(value: str) -> str:
    if not value or value in {".", ".."} or "/" in value:
        raise ValueError("Нужен непустой сегмент пути, без разделителей")
    return quote(value, safe="")


class Workspaces(Generic[T]):
    def __init__(self, request: Callable[..., T]) -> None:
        self._request = request

    def list(self) -> T:
        return self._request("GET", "management/workspaces")

    def current(self) -> T:
        return self._request("GET", "management/workspaces/current")

    def retrieve(self, workspace_id: str) -> T:
        return self._request("GET", "management/workspaces/" + identifier(workspace_id))

    def create(self, *, name: str, **fields: Unpack[WorkspaceFields]) -> T:
        return self._request("POST", "management/workspaces", body={"name": name, **fields})

    def update(
        self, workspace_id: str, *, name: str | None = None, **fields: Unpack[WorkspaceFields]
    ) -> T:
        body: dict[str, Any] = dict(fields)
        if name is not None:
            body["name"] = name
        return self._request(
            "PATCH", "management/workspaces/" + identifier(workspace_id), body=body
        )

    def quota(self) -> T:
        return self._request("GET", "management/workspaces/quota")

    def request_quota(self, *, workers: int, reason: str, idempotency_key: str | None = None) -> T:
        return self._request(
            "POST",
            "management/workspaces/quota/requests",
            retry_safe=True,
            body={
                "workers": workers,
                "reason": reason,
                "idempotency_key": command_key(idempotency_key),
            },
        )

    def allocate_workers(self, workspace_id: str, agent_id: str, *, count: int) -> T:
        path = f"management/workspaces/{identifier(workspace_id)}/agents/{identifier(agent_id)}/workers"
        return self._request("PUT", path, body={"count": count}, retry_safe=True)

    def release_workers(self, workspace_id: str, agent_id: str) -> T:
        path = f"management/workspaces/{identifier(workspace_id)}/agents/{identifier(agent_id)}/workers"
        return self._request("DELETE", path, retry_safe=True)


def versions_path(identity: str) -> str:
    return f"management/skillsets/{segment(identity)}/versions"


def skill_path(identity: str, version: str, skill_id: str) -> str:
    return f"{versions_path(identity)}/{segment(version)}/skills/{segment(skill_id)}"


class Skillsets(Generic[T]):
    def __init__(self, request: Callable[..., T]) -> None:
        self._request = request

    def list(self, *, page: int = 1, size: int = 50) -> T:
        return self._request("GET", "management/skillsets", params={"page": page, "size": size})

    def versions(self, identity: str, *, page: int = 1, size: int = 50) -> T:
        return self._request("GET", versions_path(identity), params={"page": page, "size": size})

    def skills(self, identity: str, version: str, *, page: int = 1, size: int = 50) -> T:
        return self._request(
            "GET",
            f"{versions_path(identity)}/{segment(version)}/skills",
            params={"page": page, "size": size},
        )

    def retrieve_skill(self, identity: str, version: str, skill_id: str) -> T:
        return self._request("GET", skill_path(identity, version, skill_id))

    def file_content(self, identity: str, version: str, skill_id: str, *, path: str) -> T:
        return self._request(
            "GET", skill_path(identity, version, skill_id) + "/files/content", params={"path": path}
        )

    def search(
        self,
        *,
        message: str,
        skillsets: Sequence[Mapping[str, Any]],
        filters: Mapping[str, Any] | None = None,
    ) -> T:
        body: dict[str, Any] = {"message": message, "skillsets": list(skillsets)}
        if filters is not None:
            body["filter"] = dict(filters)
        return self._request("POST", "management/skills/search", body=body, retry_safe=True)


class Management(Generic[T]):
    """Каталоги сервиса и управление ресурсами workspace."""

    def __init__(self, request: Callable[..., T]) -> None:
        self._request = request
        self.workspaces = Workspaces(request)
        self.skillsets = Skillsets(request)

    def models(self) -> T:
        return self._request("GET", "management/models")

    def harnesses(self) -> T:
        return self._request("GET", "management/harnesses")
