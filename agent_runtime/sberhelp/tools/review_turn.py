"""Исходное задание и итоговый ответ конкретного специалиста в сессии."""

import asyncio
from collections.abc import AsyncIterator

from haas_sdk import (
    APIConnectionError,
    AsyncHaaS,
    AsyncPage,
    InternalServerError,
    Item,
    RateLimitError,
    ToolCallContext,
)

_TRANSIENT_ERRORS = (APIConnectionError, RateLimitError, InternalServerError)


async def _items(page: AsyncPage[Item]) -> AsyncIterator[Item]:
    """Обходит страницы в порядке исходного запроса."""
    while True:
        for item in page.data:
            yield item
        if not page.has_more:
            return
        page = await page.get_next_page()


async def original_request(client: AsyncHaaS, context: ToolCallContext):
    messages = []
    sources = set()
    page = await client.sessions.items.list(context.session_id, order="asc", limit=100)
    async for item in _items(page):
        if getattr(item, "participant_id", None) != context.participant_id:
            continue
        if (
            item.type == "function_call"
            and getattr(item, "call_id", None) == context.call_id
        ):
            if messages:
                return messages, sources
            break
        if item.type == "message" and item.role == "user":
            messages.append(item.content)
            sources.update(
                p["file_id"] for p in item.content if p["type"] == "input_file"
            )
    raise ValueError("Не найдено исходное задание пользователя")


async def wait_for_report(client: AsyncHaaS, session_id: str, turn_id: str):
    turns = client.sessions.turns
    while True:
        try:
            turn = await turns.retrieve(session_id, turn_id)
            pause = turn.pause or {}
            automatic = pause.get("reason") in {"tool_results", "sandbox_busy"} or (
                pause.get("reason") == "model_retry"
                and pause.get("reset_at") is not None
            )
            if turn.status in {"completed", "failed", "cancelled"} or (
                turn.status == "paused" and not automatic
            ):
                break
        except _TRANSIENT_ERRORS:
            pass
        await asyncio.sleep(1)

    # Заключение даёт последнее сообщение этого специалиста. Промежуточные ответы
    # могут содержать черновой вердикт или относиться к другому варианту статьи.
    while True:
        try:
            page = await turns.items.list(session_id, turn_id, order="desc", limit=100)
            async for item in _items(page):
                if item.type != "message" or item.role != "assistant":
                    continue
                content = item.content or []
                if isinstance(content, str):
                    return turn.status, content
                return turn.status, "\n".join(
                    str(part.get("text", ""))
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "output_text"
                )
            return turn.status, ""
        except _TRANSIENT_ERRORS:
            await asyncio.sleep(1)
