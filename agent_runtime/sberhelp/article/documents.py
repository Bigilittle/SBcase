"""Кеш исходников и разобранного HTML для обработчиков одного клиента."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from weakref import WeakValueDictionary

from lxml import etree, html


@dataclass(frozen=True, slots=True)
class DocumentSnapshot:
    """Исходник доступен даже при ошибке разбора. Дерево общее для чтения."""

    source: str
    _parsed: html.HtmlElement | ValueError | etree.ParserError = field(repr=False)

    @property
    def tree(self) -> html.HtmlElement:
        if isinstance(self._parsed, Exception):
            raise type(self._parsed)(str(self._parsed))
        return self._parsed

    def select_html(self, xpath: str | None = None) -> str:
        if xpath is None:
            return self.source
        try:
            selected = self.tree.xpath(xpath)
        except (etree.ParserError, etree.XPathError) as error:
            raise ValueError(f"Cannot select HTML: {error}") from error
        if not isinstance(selected, list):
            return str(selected)
        return "".join(
            html.tostring(node, encoding="unicode", with_tail=False)
            if isinstance(node, etree._Element)
            else str(node)
            for node in selected
        )


def _parse_document(payload: bytes) -> DocumentSnapshot:
    source = payload.decode("utf-8")
    try:
        return DocumentSnapshot(source, html.document_fromstring(source))
    except (etree.ParserError, ValueError) as error:
        return DocumentSnapshot(source, type(error)(str(error)))


@dataclass
class _PendingRead:
    """Параллельные запросы одного файла делят результат загрузки."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    snapshot: DocumentSnapshot | None = None


class DocumentCache:
    """Хранит до 8 файлов и 8 МиБ исходного HTML. Большие файлы делят только активные читатели."""

    MAX_ENTRIES = 8
    MAX_BYTES = 8 * 1024 * 1024

    def __init__(self) -> None:
        self._entries: OrderedDict[str, tuple[DocumentSnapshot, int]] = OrderedDict()
        self._source_bytes = 0
        self._pending: WeakValueDictionary[str, _PendingRead] = WeakValueDictionary()

    async def read(
        self, file_id: str, download: Callable[[str], Awaitable[bytes]]
    ) -> DocumentSnapshot:
        if file_id in self._entries:
            self._entries.move_to_end(file_id)
            return self._entries[file_id][0]
        pending = self._pending.get(file_id)
        if pending is None:
            pending = _PendingRead()
            self._pending[file_id] = pending
        async with pending.lock:
            if pending.snapshot is not None:
                if file_id in self._entries:
                    self._entries.move_to_end(file_id)
                return pending.snapshot
            payload = await download(file_id)
            snapshot = await asyncio.to_thread(_parse_document, payload)
            pending.snapshot = snapshot
            if len(payload) <= self.MAX_BYTES:
                self._entries[file_id] = snapshot, len(payload)
                self._source_bytes += len(payload)
                while (
                    len(self._entries) > self.MAX_ENTRIES
                    or self._source_bytes > self.MAX_BYTES
                ):
                    _, (_, size) = self._entries.popitem(last=False)
                    self._source_bytes -= size
            return snapshot
