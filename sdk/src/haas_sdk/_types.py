"""Независимые типы публичного runtime API; добавочные поля ответа сохраняются."""

from collections.abc import Awaitable, Callable
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr

from ._errors import ProtocolError

JsonObject = dict[str, JsonValue]
T = TypeVar("T")


class Resource(BaseModel):
    """Ответ с поддержкой новых серверных полей без обновления SDK."""

    model_config = ConfigDict(extra="allow")


class OutputFile(Resource):
    type: Literal["output_file"]
    file_id: str
    filename: str | None = None
    content_type: str | None = None


class State(Resource):
    key: str
    value: JsonValue
    revision: int


class Function(Resource):
    name: str
    parameters: JsonObject = Field(default_factory=dict)


class AgentOptions(Resource):
    allowed_agent_ids: list[str] = Field(default_factory=list)
    tool_versions: dict[str, str] = Field(default_factory=dict)
    orchestration_tools: list[str] = Field(default_factory=list)


class PinnedAgent(Resource):
    id: str
    version: int
    tools: list[Function] = Field(default_factory=list)
    haas: AgentOptions = Field(default_factory=AgentOptions)


class Agent(PinnedAgent):
    model: str
    name: str | None = None
    description: str | None = None
    instructions: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class Endpoint(Resource):
    id: str
    session_id: str
    revision: int
    transport: Literal["sse"]
    status: str
    max_in_flight: int


class RequiredAction(Resource):
    call_id: str
    turn_id: str
    name: str
    participant_id: str | None = None
    arguments: JsonObject = Field(default_factory=dict)


class SessionOptions(Resource):
    agent_versions: dict[str, int] = Field(default_factory=dict)


class Session(Resource):
    id: str
    agent: PinnedAgent
    haas: SessionOptions = Field(default_factory=SessionOptions)
    status: str
    required_actions: list[RequiredAction] = Field(default_factory=list)
    default_participant_id: str | None = None


class RestoreReceipt(Resource):
    session_id: str
    snapshot_id: str
    agent_id: str
    agent_version: int
    id_map: dict[str, dict[str, str]]


class SessionEvent(Resource):
    type: str
    event_id: str
    session_id: str
    turn_id: str | None = None


class TurnReference(Resource):
    id: str
    session_id: str
    turn_id: str
    participant_id: str | None = None


class SessionCreated(Session):
    initial_turn_id: str


class TurnError(Resource):
    code: str
    message: str


class ExecutionParent(Resource):
    session_id: str
    turn_id: str
    call_id: str | None = None


class Turn(Resource):
    id: str
    session_id: str
    status: str
    execution_parent: ExecutionParent | None = None
    error: TurnError | None = None
    pause: JsonObject | None = None
    participant_id: str | None = None


class Item(Resource):
    id: str
    type: str
    role: str | None = None
    phase: str | None = None
    content: JsonValue | None = None
    turn_id: str | None = None


class Participant(Resource):
    id: str
    session_id: str
    agent_id: str
    agent_version: int
    current_turn_id: str | None = None


class File(Resource):
    id: str
    filename: str


class AcceptedTurn(Resource):
    session_id: str
    turn_id: str
    idempotency_key: str


class ToolFailure(Resource):
    """Ошибка инструмента, даже если ход завершился запасным ответом."""

    call_id: str
    name: str | None = None
    message: str | None = None


class RunResult(Resource):
    session_id: str
    turn_id: str
    status: str
    output_text: str = ""
    output_files: list[OutputFile] = Field(default_factory=list)
    tool_errors: list[ToolFailure] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    error: TurnError | None = None
    required_actions: list[RequiredAction] = Field(default_factory=list)
    pause: JsonObject | None = None


class Page(Resource, Generic[T]):
    data: list[T]
    has_more: bool
    first_id: str | None = None
    last_id: str | None = None
    _next: Callable[[], "Page[T]"] | None = PrivateAttr(default=None)

    def get_next_page(self) -> "Page[T]":
        """Прочитать следующую страницу, сохранив исходные фильтры."""
        if not self.has_more or self._next is None:
            raise ProtocolError("Следующей страницы нет")
        return self._next()


class AsyncPage(Resource, Generic[T]):
    data: list[T]
    has_more: bool
    first_id: str | None = None
    last_id: str | None = None
    _next: Callable[[], Awaitable["AsyncPage[T]"]] | None = PrivateAttr(default=None)

    async def get_next_page(self) -> "AsyncPage[T]":
        """Прочитать следующую страницу, сохранив исходные фильтры."""
        if not self.has_more or self._next is None:
            raise ProtocolError("Следующей страницы нет")
        return await self._next()


def turn_questions(
    session_id: str,
    turn_id: str,
    actions: list[RequiredAction],
    parents: dict[str, ExecutionParent | None],
) -> tuple[list[RequiredAction], set[str]]:
    """Возвращает вопросы хода и его потомков, а также недостающие для проверки ссылки."""
    questions = []
    missing = set()
    for action in actions:
        if action.name != "ask_user":
            continue
        current = action.turn_id
        seen: set[str] = set()
        while current not in seen:
            if current == turn_id:
                questions.append(action)
                break
            if current not in parents:
                missing.add(current)
                break
            parent = parents[current]
            if parent is None or parent.session_id != session_id:
                break
            seen.add(current)
            current = parent.turn_id
    return questions, missing


def wait_status(turn: Turn, actions: list[RequiredAction]) -> str | None:
    """Отличить исход/решение человека от автоматического ожидания инфраструктуры."""
    if turn.status in {"completed", "failed", "cancelled"}:
        return turn.status
    if actions:
        return "requires_action"
    automatic = {
        "tool_results",
        "client_receiver_unavailable",
        "sandbox_busy",
        "skillhub_unavailable",
        "operation_unavailable",
        "model_retry",
        "compute_capacity",
    }
    if turn.status == "paused" and (turn.pause or {}).get("reason") not in automatic:
        return "paused"
    return None


def turn_result(
    session_id: str,
    turn_id: str,
    status: str,
    turn: Turn,
    items: list[Item],
    actions: list[RequiredAction],
) -> RunResult:
    """Собирает финальный ответ выбранного хода, сохраняя полную историю в items."""
    assistant = [item for item in items if item.type == "message" and item.role == "assistant"]
    final = [item for item in assistant if item.phase == "final_answer"]
    if status == "completed" and not final:
        # У старых записей фаза может отсутствовать. Известный промежуточный текст отбрасываем.
        final = [item for item in assistant if item.phase is None]

    chunks: list[str] = []
    files: list[OutputFile] = []
    for item in final:
        if isinstance(item.content, str):
            chunks.append(item.content)
        elif isinstance(item.content, list):
            for part in item.content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "output_text" and isinstance(text := part.get("text"), str):
                    chunks.append(text)
                elif part.get("type") == "output_file":
                    files.append(parse(OutputFile, part))

    tool_names: dict[str, str] = {}
    tool_errors = []
    for item in items:
        fields = item.model_extra or {}
        call_id = fields.get("call_id")
        if not isinstance(call_id, str):
            continue
        if item.type == "function_call" and isinstance(name := fields.get("name"), str):
            tool_names[call_id] = name
        elif item.type == "function_call_output" and fields.get("status") == "failed":
            message = fields.get("error")
            tool_errors.append(
                ToolFailure(
                    call_id=call_id,
                    name=tool_names.get(call_id),
                    message=message if isinstance(message, str) else None,
                )
            )
    return RunResult(
        session_id=session_id,
        turn_id=turn_id,
        status=status,
        output_text="\n".join(chunks),
        output_files=files,
        tool_errors=tool_errors,
        items=items,
        error=turn.error,
        required_actions=actions,
        pause=turn.pause,
    )


def parse(model: type[T], data: Any) -> T:
    """Преобразовать ошибку обязательной структуры ответа в ошибку протокола."""
    try:
        return model.model_validate(data)  # type: ignore[attr-defined,no-any-return]
    except ValueError as error:
        raise ProtocolError("Некорректная структура ответа HaaS") from error
