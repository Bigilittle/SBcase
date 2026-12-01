"""Типизированные функции клиента и безопасный контекст текущего вызова."""

import asyncio
import contextvars
import functools
import inspect
import json
import re
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass
from typing import Any, Generic, ParamSpec, TypeVar, cast, get_type_hints, overload

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter, ValidationError, create_model

P = ParamSpec("P")
R = TypeVar("R")
_JSON: TypeAdapter[JsonValue] = TypeAdapter(cast(Any, JsonValue))


def _schema_types(schema: Any) -> set[str]:
    kind = schema.get("type") if isinstance(schema, dict) else None
    if isinstance(kind, str):
        types = {kind}
    elif isinstance(kind, list):
        types = {item for item in kind if isinstance(item, str)}
    else:
        types = set()
    if "number" in types:
        types.add("integer")
    return types


@dataclass(frozen=True, slots=True)
class ToolCallContext:
    """Идентичность вызова для идемпотентности и связи дочерних заданий; без секретов."""

    workspace_id: str
    session_id: str
    participant_id: str | None
    agent_id: str
    agent_version: int
    turn_id: str
    call_id: str
    attempt_id: str


_current: contextvars.ContextVar[ToolCallContext | None] = contextvars.ContextVar(
    "haas_call", default=None
)


def current_tool_call() -> ToolCallContext:
    """Получить call_id внутри клиентского обработчика."""
    value = _current.get()
    if value is None:
        raise RuntimeError("Клиентская функция сейчас не исполняется")
    return value


def json_output(value: Any) -> JsonValue:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    parsed = _JSON.validate_python(value, strict=True)
    json.dumps(parsed, allow_nan=False, ensure_ascii=False)
    return parsed


class Tool(Generic[P, R]):
    """Обычный callable с декларацией версии и строгим разбором аргументов."""

    def __init__(self, callback: Callable[P, R], *, name: str | None, version: str) -> None:
        self.callback, self.name, self.version = callback, name or callback.__name__, version
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", self.name):
            raise ValueError("Некорректное имя функции")
        if self.name == "ask_user" or self.name.startswith("platform__"):
            raise ValueError("Это имя зарезервировано сервером")
        if not version or version == "latest":
            raise ValueError("Нужна явная неизменяемая версия функции")
        hints = get_type_hints(callback, include_extras=True)
        fields: dict[str, Any] = {}
        for parameter in inspect.signature(callback).parameters.values():
            if parameter.kind not in {parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY}:
                raise ValueError("Функции принимают только именованные аргументы")
            if parameter.name not in hints:
                raise ValueError("Все параметры функции должны быть типизированы")
            fields[parameter.name] = (
                hints[parameter.name],
                ... if parameter.default is parameter.empty else parameter.default,
            )
        self._arguments = create_model(
            callback.__name__ + "Arguments",
            __config__=ConfigDict(extra="forbid", strict=True),
            **fields,
        )
        self.parameters = self._arguments.model_json_schema()
        self.description = inspect.getdoc(callback) or ""
        functools.update_wrapper(self, callback)

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R:
        return self.callback(*args, **kwargs)

    def _schema_mismatch(self, declaration: dict[str, Any]) -> bool:
        # Сравниваем явные ограничения формы. Открытые схемы и композиции
        # могут описывать совместимый вызов, даже если отличаются от схемы Pydantic.
        remote_fields = declaration.get("properties", {})
        local_fields = self.parameters["properties"]
        remote_required = set(declaration.get("required", []))
        if remote_required - local_fields.keys():
            return True
        if declaration.get("additionalProperties") is False and not {
            "$ref",
            "allOf",
            "anyOf",
            "oneOf",
            "dependentRequired",
            "dependentSchemas",
            "if",
        }.intersection(declaration):
            if set(self.parameters.get("required", [])) - remote_required:
                return True
            if any(
                name not in local_fields and value is not False
                for name, value in remote_fields.items()
            ):
                return True
        for name in local_fields.keys() & remote_fields.keys():
            local_types = _schema_types(local_fields[name])
            remote_types = _schema_types(remote_fields[name])
            if local_types and remote_types and local_types.isdisjoint(remote_types):
                return True
        return False

    async def invoke(
        self, arguments: dict[str, Any], *, executor: Executor | None = None
    ) -> JsonValue:
        """Проверить аргументы и результат; sync handler исполняется вне event loop."""
        try:
            wire_arguments = _JSON.validate_python(arguments, strict=True)
        except ValidationError:
            # Прямой Python-вызов invoke по-прежнему принимает типизированные объекты.
            parsed = self._arguments.model_validate(arguments)
        else:
            # В JSON date/UUID представлены строками, tuple — массивом. Строгий
            # JSON-режим Pydantic сохраняет эти типы без преобразования примитивов.
            parsed = self._arguments.model_validate_json(
                json.dumps(wire_arguments, allow_nan=False)
            )
        values = {name: getattr(parsed, name) for name in type(parsed).model_fields}
        if inspect.iscoroutinefunction(self.callback):
            result = await cast(Callable[..., Any], self.callback)(**values)
        else:
            context = contextvars.copy_context()
            future = asyncio.get_running_loop().run_in_executor(
                executor,
                context.run,
                functools.partial(cast(Callable[..., Any], self.callback), **values),
            )
            cancellation: asyncio.CancelledError | None = None
            while not future.done():
                try:
                    await asyncio.shield(future)
                except asyncio.CancelledError as error:
                    # Timeout, потеря lease и shutdown могут отменять waiter повторно.
                    # Живой поток удерживает permit; завершённый future больше не ждём.
                    cancellation = cancellation or error
                except BaseException:
                    # Future завершён исключением: извлекаем его один раз ниже.
                    break
            try:
                result = future.result()
            except BaseException:
                # Ошибка потока (включая CancelledError) не подменяет отмену waiter.
                if cancellation is not None:
                    raise cancellation from None
                raise
            if cancellation is not None:
                if inspect.iscoroutine(result):
                    result.close()
                raise cancellation
            if inspect.isawaitable(result):
                result = await result
        return json_output(result)


@overload
def tool(
    function: Callable[P, R], *, name: str | None = None, version: str = "1"
) -> Tool[P, R]: ...


@overload
def tool(
    function: None = None, *, name: str | None = None, version: str = "1"
) -> Callable[[Callable[P, R]], Tool[P, R]]: ...


def tool(
    function: Callable[P, R] | None = None, *, name: str | None = None, version: str = "1"
) -> Tool[P, R] | Callable[[Callable[P, R]], Tool[P, R]]:
    """Объявить реализацию уже сохранённой функции агента; не создавать конфигурацию."""

    def decorate(callback: Callable[P, R]) -> Tool[P, R]:
        return Tool(callback, name=name, version=version)

    return decorate if function is None else decorate(function)
