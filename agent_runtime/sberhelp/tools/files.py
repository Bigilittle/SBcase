"""Чтение, сравнение и сохранение статей в Files API."""

import asyncio
import hashlib
import json
import re
import mimetypes
from pathlib import Path
from typing import Any, Literal

from haas_sdk import AsyncHaaS, ConflictError, current_tool_call, tool
from lxml import etree, html
from pydantic import BaseModel, ConfigDict, Field

from ..article.analysis import (
    compare_documents,
    link_records,
    static_text,
)
from ..article.builder import (
    DomEdit,
    Include,
    LegacyInclude,
    TextEdit,
    assemble_html,
    edit_document,
)
from ..article.documents import DocumentCache, DocumentSnapshot

_MAX_READ_WIRE_BYTES = 240_000


class ReadRequest(BaseModel):
    """One independent character page of caller-selected HTML or static text."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    file_id: str = Field(min_length=1, max_length=256)
    xpath: str | None = Field(default=None, max_length=4096)
    offset: int = Field(default=0, ge=0)
    view: Literal["html", "text", "text_blocks", "links"] = "html"


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


async def upload_artifact(client: AsyncHaaS, content: bytes, *, filename: str):
    key = hashlib.sha256(
        json.dumps(
            [current_tool_call().call_id, filename, hashlib.sha256(content).hexdigest()]
        ).encode()
    ).hexdigest()
    media = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    file = await client.files.create(
        file=(filename, content, media), idempotency_key="sberhelp-file-" + key
    )
    return file.model_dump(mode="json")


def wire_bytes(value: object) -> int:
    output = json.dumps(value, ensure_ascii=False, allow_nan=False)
    return len(json.dumps(output, ensure_ascii=False).encode("utf-8"))


def read_section(snapshot: DocumentSnapshot, req: ReadRequest):
    xpath, view, offset = req.xpath, req.view, req.offset
    if view == "links":
        selected = link_records(snapshot.tree, xpath) if snapshot.source.strip() else ""
    else:
        selected = snapshot.select_html(xpath)
        if view in {"text", "text_blocks"} and selected.strip():
            tree = (
                snapshot.tree if xpath is None else html.document_fromstring(selected)
            )
            selected = static_text(tree, blocks=view == "text_blocks")
    if offset > len(selected):
        raise ValueError("Offset exceeds selected text length")

    return {
        "file_id": req.file_id,
        "content": selected[offset:],
        "offset": offset,
        "next_offset": None,
        "total_chars": len(selected),
        "eof": True,
    }


def read_page(snapshot: DocumentSnapshot, request: ReadRequest) -> dict[str, Any]:
    """Ограничивает ответ по размеру JSON, сохраняя смещение в символах."""
    try:
        result = read_section(snapshot, request)
    except (ValueError, etree.ParserError) as error:
        return {"file_id": request.file_id, "error": str(error)}
    if wire_bytes(result) <= _MAX_READ_WIRE_BYTES:
        return result

    def page(size: int) -> dict[str, Any]:
        return {
            **result,
            "content": result["content"][:size],
            "next_offset": request.offset + size,
            "eof": False,
            "transport_limited": True,
        }

    low, high = (1, len(result["content"]))
    while low < high:
        midpoint = (low + high + 1) // 2
        if wire_bytes(page(midpoint)) <= _MAX_READ_WIRE_BYTES:
            low = midpoint
        else:
            high = midpoint - 1
    return page(low)


async def compare_files(
    client: AsyncHaaS,
    cache: DocumentCache,
    source_file_id: str,
    candidate_file_id: str,
    offset: int = 0,
) -> dict[str, Any]:
    """Сравнивает исходник и результат для агента и повторного ревью."""
    source, candidate = await asyncio.gather(
        cache.read(source_file_id, client.files.content),
        cache.read(candidate_file_id, client.files.content),
    )
    report = await asyncio.to_thread(
        compare_documents, source.tree, candidate.tree, offset=offset
    )
    return {
        "source_file_id": source_file_id,
        "candidate_file_id": candidate_file_id,
        **report,
    }


async def _store_html(
    client: AsyncHaaS, rendered: str, filename: str
) -> dict[str, Any]:
    """Сохраняет один артефакт при повторной доставке того же вызова."""
    context = current_tool_call()
    fingerprint = digest([rendered, filename, "file-helper-4"])
    key = "html-build-" + digest([context.participant_id, context.call_id])
    states = client.sessions.recipe_state
    record = await states.retrieve(context.session_id, key)
    value = record.value
    if value is not None:
        if value["fingerprint"] != fingerprint:
            raise ValueError("A redelivered build call cannot change its input")
        return value
    candidate = await upload_artifact(
        client,
        rendered.encode("utf-8"),
        filename=filename or "article-" + fingerprint[:12] + ".html",
    )
    value = {
        "file": candidate,
        "fingerprint": fingerprint,
        "note": "Immutable Files API artifact. Continue editing with source_file_id; filename is not a local sandbox path. Use file_ids only if actual sandbox execution is needed.",
    }
    try:
        await states.update(
            context.session_id,
            key,
            value=value,
            expected_revision=record.revision,

        )
    except ConflictError:
        value = (await states.retrieve(context.session_id, key)).value
        if value is None:
            raise
        if value["fingerprint"] != fingerprint:
            raise ValueError("Conflicting build delivery")
    return value


def markdown_fragment(topic: str, block: int) -> str:
    """Ресурсы, объявленные версией 12 функции save_html."""
    if re.fullmatch(r"[A-Za-z0-9_-]+", topic):
        path = Path(__file__).resolve().parents[1] / "article/save_v12_resources" / (topic + ".md")
        if path.is_file():
            markdown = path.read_text(encoding="utf-8")
            blocks = re.findall(r"^```[^\n]*\n(.*?)^```[ \t]*$", markdown, re.MULTILINE | re.DOTALL)
            if blocks and block < len(blocks):
                return blocks[block]
            if blocks:
                raise ValueError("Markdown resource has no such fenced block")
            if block:
                raise ValueError("Markdown resource contains no fenced blocks")
            return markdown
    raise ValueError("Unknown rule topic: " + topic)


def file_tools(client: AsyncHaaS, cache: DocumentCache):

    @tool(version="12")
    async def read_html(
        file_id: str,
        offset: int = 0,
        xpath: str | None = None,
        view: Literal["html", "text", "text_blocks", "links"] = "html",
    ) -> dict[str, Any]:
        """Read a whole document or XPath section with exact HTML and nesting. Read independent files in parallel calls. Start at offset=0; only a returned next_offset requires continuation, in characters. Other views are for specific unanswered questions, not another full pass over the same file."""
        request = ReadRequest(file_id=file_id, offset=offset, xpath=xpath, view=view)
        snapshot = await cache.read(file_id, client.files.content)
        return await asyncio.to_thread(read_page, snapshot, request)

    @tool(version="12")
    async def compare_html(
        source_file_id: str, candidate_file_id: str, offset: int = 0
    ) -> dict[str, Any]:
        """Mechanical text/link/image/table comparison, with paging. It does not judge meaning."""
        return await compare_files(
            client, cache, source_file_id, candidate_file_id, offset
        )

    async def save(content, source_file_id, edits, dom_edits, includes, filename):
        try:
            if (content is None) == (source_file_id is None):
                raise ValueError("Pass either content or source_file_id")
            if source_file_id is not None:
                source = await cache.read(source_file_id, client.files.content)
                content = source.source
            fragments = {}
            if dom_edits:
                content = await asyncio.to_thread(edit_document, content, dom_edits)
            for include in includes or []:
                if include.marker in fragments:
                    raise ValueError("Include markers must be unique")
                if isinstance(include, LegacyInclude) and include.resource:
                    fragments[include.marker] = await asyncio.to_thread(
                        markdown_fragment, include.resource, include.block
                    )
                    continue
                assert include.file_id is not None
                original = await cache.read(include.file_id, client.files.content)
                fragments[include.marker] = await asyncio.to_thread(
                    original.select_html, include.xpath
                )
            rendered = await asyncio.to_thread(
                assemble_html, content, includes=fragments, edits=edits
            )
            return await _store_html(client, rendered, filename)
        except (ValueError, TypeError) as error:
            return {"error": str(error)}

    @tool(version="13")
    async def save_html(
        content: str | None = None,
        source_file_id: str | None = None,
        edits: list[TextEdit] | None = None,
        dom_edits: list[DomEdit] | None = None,
        includes: list[Include] | None = None,
        filename: str = "article.html",
    ) -> dict[str, Any]:
        """Save any HTML or modify an existing file with exact text/DOM edits and optional file fragments. No template or review is imposed. The returned immutable file_id is ready to deliver; no further save or finalization is needed."""
        return await save(content, source_file_id, edits, dom_edits, includes, filename)

    @tool(name="save_html", version="12")
    async def save_html_v12(
        content: str | None = None,
        source_file_id: str | None = None,
        edits: list[TextEdit] | None = None,
        dom_edits: list[DomEdit] | None = None,
        includes: list[LegacyInclude] | None = None,
        filename: str = "article.html",
    ) -> dict[str, Any]:
        """Save any HTML or modify an existing file with exact text/DOM edits and optional file fragments. No template or review is imposed. The returned immutable file_id is ready to deliver; no further save or finalization is needed."""
        return await save(content, source_file_id, edits, dom_edits, includes, filename)

    return read_html, compare_html, save_html, save_html_v12
