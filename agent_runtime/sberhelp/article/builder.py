"""Сборка HTML из фрагментов и применение правок к тексту и DOM."""

from collections.abc import Sequence
from typing import Literal

from lxml import etree, html
from pydantic import BaseModel, ConfigDict, Field, model_validator


class TextEdit(BaseModel):
    """Точная замена текста до сохранения файла."""

    model_config = ConfigDict(extra="forbid")
    old_text: str = Field(min_length=1)
    new_text: str
    replace_all: bool = False


class DomEdit(BaseModel):
    """Правка каждого элемента, выбранного по XPath."""

    model_config = ConfigDict(extra="forbid")
    xpath: str = Field(min_length=1)
    action: Literal[
        "attributes",
        "rename",
        "text",
        "append",
        "prepend",
        "before",
        "after",
        "replace",
        "remove",
        "unwrap",
    ]
    value: str = ""
    attributes: dict[str, str | None] = Field(default_factory=dict)


def _add_text(parent: html.HtmlElement, index: int, text: str | None) -> None:
    if text:
        if index:
            prior = parent[index - 1]
            prior.tail = (prior.tail or "") + text
        else:
            parent.text = (parent.text or "") + text


def _insert(parent: html.HtmlElement, index: int, markup: str) -> int:
    fragment = html.fragment_fromstring(markup, create_parent="div")
    _add_text(parent, index, fragment.text)
    for child in list(fragment):
        parent.insert(index, child)
        index += 1
    return index


def _edit_node(node: html.HtmlElement, edit: DomEdit) -> None:
    match edit.action:
        case "attributes":
            for key, value in edit.attributes.items():
                if value is None:
                    node.attrib.pop(key, None)
                else:
                    node.set(key, value)
        case "rename":
            etree.QName(edit.value)  # Проверяем имя тега до изменения HTML-дерева.
            node.tag = edit.value
        case "text":
            del node[:]
            node.text = edit.value
        case "append":
            _insert(node, len(node), edit.value)
        case "prepend":
            prior_text = node.text
            node.text = None
            end = _insert(node, 0, edit.value)
            _add_text(node, end, prior_text)
        case _:
            parent = node.getparent()
            if parent is None:
                raise ValueError("Use content to replace the document root")
            if edit.action == "remove":
                node.drop_tree()
                return
            if edit.action == "unwrap":
                node.drop_tag()
                return
            index = parent.index(node)
            # Текст после узла должен остаться после вставленного HTML.
            tail = None
            if edit.action == "after":
                tail = node.tail
                node.tail = None
                index += 1
            elif edit.action == "replace":
                tail = node.tail
                parent.remove(node)
            end = _insert(parent, index, edit.value)
            _add_text(parent, end, tail)


def edit_document(content: str, edits: Sequence[DomEdit]) -> str:
    """Применяет правки DOM в заданном порядке."""
    document = html.document_fromstring(content)
    for edit in edits:
        try:
            selected = document.xpath(edit.xpath)
        except etree.XPathError as error:
            raise ValueError(f"Invalid XPath: {error}") from error
        if not isinstance(selected, list) or not selected:
            raise ValueError(f"XPath has no matching nodes: {edit.xpath}")
        for node in selected:
            if not isinstance(node, html.HtmlElement):
                raise TypeError("DOM edits require element nodes")
            _edit_node(node, edit)
    return html.tostring(
        document,
        encoding="unicode",
        doctype=document.getroottree().docinfo.doctype or None,
    )


class Include(BaseModel):
    """Вставить HTML файла или выбранных XPath-узлов вместо маркера."""

    model_config = ConfigDict(extra="forbid")
    marker: str = Field(min_length=1)
    file_id: str = Field(min_length=1)
    xpath: str | None = None


class LegacyInclude(BaseModel):
    """Подставить фрагмент файла или Markdown по маркеру, как в контракте save_html версии 12."""

    model_config = ConfigDict(extra="forbid")
    marker: str = Field(min_length=1)
    file_id: str | None = None
    xpath: str | None = None
    resource: str | None = None
    block: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def source_is_explicit(self) -> "LegacyInclude":
        if bool(self.file_id) == bool(self.resource):
            raise ValueError("Include needs either file_id or resource")
        if self.resource and self.xpath:
            raise ValueError("XPath selects a file fragment, not a Markdown resource")
        if self.file_id and self.block:
            raise ValueError("block selects a Markdown resource, not a file")
        return self


def assemble_html(
    content: str,
    *,
    includes: dict[str, str],
    edits: list[TextEdit] | None = None,
) -> str:
    """Сначала подставляет фрагменты, затем применяет текстовые замены."""
    for marker, fragment in includes.items():
        if content.count(marker) != 1:
            raise ValueError(f"Include marker must occur exactly once: {marker}")
        content = content.replace(marker, fragment, 1)
    for index, edit in enumerate(edits or [], start=1):
        count = content.count(edit.old_text)
        if count != 1 and not (edit.replace_all and count):
            preview = repr(
                edit.old_text[:80] + ("…" if len(edit.old_text) > 80 else "")
            )
            hint = (
                "read the source and copy exact old_text"
                if count == 0
                else "narrow old_text or explicitly use replace_all"
            )
            raise ValueError(
                f"Edit {index} has {count} matches for old_text prefix {preview}; {hint}"
            )
        content = content.replace(
            edit.old_text, edit.new_text, -1 if edit.replace_all else 1
        )
    return content
