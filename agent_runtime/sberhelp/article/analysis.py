"""Чтение ссылок и текста, постраничное сравнение HTML для ревью статьи."""

import hashlib
import json
from collections import Counter
from copy import deepcopy
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import unquote

from lxml import etree, html


def link_records(document: html.HtmlElement, xpath: str | None = None) -> str:
    """Одна строка JSON на ссылку: адрес, контекст и цель якоря в исходном DOM."""
    try:
        selected = document.xpath(xpath) if xpath is not None else [document]
    except etree.XPathError as error:
        raise ValueError(f"Cannot select links with XPath: {error}") from error
    if not isinstance(selected, list) or any(
        not isinstance(node, etree._Element) or not isinstance(node.tag, str)
        for node in selected
    ):
        raise ValueError(
            "Links XPath must select elements, not attributes or scalar values"
        )
    roots = set(selected)
    tree = document.getroottree()
    previews: dict[html.HtmlElement, dict[str, Any]] = {}

    def preview(node: html.HtmlElement) -> dict[str, Any]:
        if node not in previews:
            markup = html.tostring(node, encoding="unicode", with_tail=False)
            previews[node] = {
                "xpath": tree.getpath(node),
                "html": markup[:1024],
                "total_chars": len(markup),
                "truncated": len(markup) > 1024,
            }
        return previews[node]

    ids: dict[str, list[html.HtmlElement]] = {}
    names: dict[str, list[html.HtmlElement]] = {}
    for node in document.iter():
        if node.get("id") is not None:
            ids.setdefault(node.get("id"), []).append(node)
        if node.tag == "a" and node.get("name") is not None:
            names.setdefault(node.get("name"), []).append(node)
    bases = document.xpath("//base[@href]/@href")
    base_href = bases[0] if bases else ""
    records = []
    for link in document.iter("a"):
        href = link.get("href")
        if href is None or not (
            link in roots or any(parent in roots for parent in link.iterancestors())
        ):
            continue
        parent = link.getparent()
        target: dict[str, Any] = {"status": "not_fragment"}
        following = []
        stripped = href.strip(" \t\r\n\f")
        if stripped.startswith("#"):
            fragment = unquote(stripped[1:])
            target["fragment"] = fragment
            matches = ids.get(fragment) or names.get(fragment) or []
            if base_href.strip(" \t\r\n\f"):
                target.update(status="base_dependent", base_href=base_href)
            elif not fragment:
                target["status"] = "empty_fragment"
            elif matches:
                node = matches[0]
                target.update(
                    preview(node),
                    status="resolved",
                    matched_by="id" if ids.get(fragment) else "name",
                    match_count=len(matches),
                )
                empty_marker = (
                    not any(isinstance(child.tag, str) for child in node)
                    and not "".join(node.itertext()).strip()
                )
                if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"} or empty_marker:
                    for sibling in node.itersiblings():
                        if isinstance(sibling.tag, str):
                            following.append(preview(sibling))
                            if len(following) == 2:
                                break
            else:
                target["status"] = (
                    "document_top" if fragment.lower() == "top" else "missing"
                )
        records.append(
            {
                "href": href,
                "source": preview(link),
                "local_parent": preview(parent if parent is not None else link),
                "target": target,
                "following_siblings": following,
            }
        )
    return "\n".join(json.dumps(record, ensure_ascii=False) for record in records)


_TEXT_BLOCKS = frozenset(
    "p div section article main aside li td th tr br hr h1 h2 h3 h4 h5 h6 pre "
    "blockquote dt dd summary figcaption".split()
)


def static_text(document: html.HtmlElement, *, blocks: bool = False) -> str:
    """Убирает код страницы и по запросу сохраняет границы блоков в тексте."""
    document = deepcopy(document)  # Исходное дерево читают и другие обработчики.
    for node in document.xpath("//script|//style"):
        node.drop_tree()
    for node in document.iter():
        if node.tag in _TEXT_BLOCKS:
            node.text = "\n" + (node.text or "")
            node.tail = "\n" + (node.tail or "")
    body = document.find("body")
    text = "".join((body if body is not None else document).itertext())
    if blocks:
        lines = (" ".join(line.split()) for line in text.splitlines())
        return "\n".join(line for line in lines if line)
    return " ".join(text.split())


def _tables(document: html.HtmlElement) -> list[dict[str, Any]]:
    result = []
    for table in document.xpath("//table"):
        cells = [
            [
                " ".join(" ".join(cell.itertext()).split())
                for cell in row.xpath("./th|./td")
            ]
            for row in table.xpath(".//tr")
        ]
        result.append(
            {
                "xpath": document.getroottree().getpath(table),
                "rows": len(cells),
                "sha256": hashlib.sha256(
                    html.tostring(table, encoding="utf-8", with_tail=False)
                ).hexdigest(),
                "text_sha256": hashlib.sha256(repr(cells).encode()).hexdigest(),
            }
        )
    return result


def _changed_nodes(
    old: html.HtmlElement, new: html.HtmlElement
) -> list[tuple[str, html.HtmlElement | None, html.HtmlElement | None]]:
    """Сопоставляет элементы по пути, учитывая одноимённых соседей."""

    def indexed(
        document: html.HtmlElement,
    ) -> dict[str, tuple[object, html.HtmlElement]]:
        result: dict[str, tuple[object, html.HtmlElement]] = {}
        pending = [(document, "/" + document.tag)]
        while pending:
            node, path = pending.pop()
            children = [child for child in node if isinstance(child.tag, str)]
            result[path] = (
                (
                    node.tag,
                    sorted(node.attrib.items()),
                    node.text,
                    node.tail,
                    [child.tag for child in children],
                ),
                node,
            )
            counts = Counter(child.tag for child in children)
            positions: Counter[str] = Counter()
            paths = []
            for child in children:
                positions[child.tag] += 1
                suffix = f"[{positions[child.tag]}]" if counts[child.tag] > 1 else ""
                paths.append((child, path + "/" + child.tag + suffix))
            pending.extend(reversed(paths))
        return result

    before, after = indexed(old), indexed(new)
    result = []
    for path in dict.fromkeys([*before, *after]):
        left, right = before.get(path), after.get(path)
        if left is None or right is None or left[0] != right[0]:
            result.append(
                (path, left[1] if left else None, right[1] if right else None)
            )
    return result


def _text_changes(before: str, after: str) -> tuple[list[dict[str, str]], bool]:
    if before == after:
        return [], False
    old, new = before.split(), after.split()
    changes = []
    remaining = 4000
    truncated = False
    for tag, i, j, k, end in SequenceMatcher(None, old, new).get_opcodes():
        if tag == "equal":
            continue
        if remaining <= 0:
            return changes, True
        removed, added = " ".join(old[i:j]), " ".join(new[k:end])
        size = max(1, remaining // 2)
        change = {"before": removed[:size], "after": added[:size]}
        changes.append(change)
        truncated |= len(removed) > size or len(added) > size
        remaining -= len(change["before"]) + len(change["after"])
    return changes, truncated


def _signatures(nodes: list[html.HtmlElement]) -> list[tuple]:
    return [(node.text, sorted(node.attrib.items())) for node in nodes]


def compare_documents(
    old: html.HtmlElement,
    new: html.HtmlElement,
    *,
    offset: int = 0,
) -> dict[str, Any]:
    """Возвращает страницу текстовых, структурных и ресурсных изменений."""
    if offset < 0:
        raise ValueError("Use offset >= 0")
    limit = 20
    before, after = static_text(old), static_text(new)
    changes, truncated = _text_changes(before, after)
    source_links, candidate_links = (
        set(old.xpath("//a/@href")),
        set(new.xpath("//a/@href")),
    )

    def images(document: html.HtmlElement) -> Counter[tuple[str, str]]:
        return Counter(
            (n.get("src", ""), n.get("alt", "")) for n in document.xpath("//img")
        )

    source_images, candidate_images = images(old), images(new)

    def styles(document: html.HtmlElement) -> list[Any]:
        nodes = [
            n
            for n in document.xpath("//style|//link")
            if n.tag == "style" or "stylesheet" in n.get("rel", "").lower().split()
        ]
        return document.xpath("//@style") + _signatures(nodes)

    def image_rows(counts: Counter) -> list[dict[str, str]]:
        return [{"src": src, "alt": alt} for src, alt in counts.elements()]

    def body_markup(document: html.HtmlElement) -> bytes:
        body = document.find("body")
        return html.tostring(body if body is not None else document)

    groups = {
        "links_removed": sorted(source_links - candidate_links),
        "links_added": sorted(candidate_links - source_links),
        "images_removed": image_rows(source_images - candidate_images),
        "images_added": image_rows(candidate_images - source_images),
        "tables_source": _tables(old),
        "tables_candidate": _tables(new),
    }
    markup_changes = _changed_nodes(old, new)
    counts = {name: len(rows) for name, rows in groups.items()}
    total = max(len(markup_changes), *counts.values())
    report = {
        "same_text": before == after,
        "text_chars": {"source": len(before), "candidate": len(after)},
        "text_changes": changes,
        "text_changes_truncated": truncated,
        "styles_changed": styles(old) != styles(new),
        "scripts_changed": _signatures(old.xpath("//script"))
        != _signatures(new.xpath("//script")),
        "body_markup_changed": body_markup(old) != body_markup(new),
        "inventory_counts": counts,
        "markup_changes_count": len(markup_changes),
        "note": "Static text and inventories only; not a semantic verdict or browser execution. A changed table hash does not imply lost facts. Truncated differences require targeted inspection.",
    }
    while True:
        clipped = False

        def preview(value: Any) -> Any:
            nonlocal clipped
            if isinstance(value, str):
                raw = value.encode("utf-8")
                clipped |= len(raw) > 512
                return raw[:512].decode("utf-8", errors="ignore")
            return (
                {k: preview(v) for k, v in value.items()}
                if isinstance(value, dict)
                else value
            )

        page = {
            name: [preview(v) for v in values[offset : offset + limit]]
            for name, values in groups.items()
        }
        report["links"] = {
            "removed": page["links_removed"],
            "added": page["links_added"],
        }
        report["images"] = {
            "source_count": source_images.total(),
            "candidate_count": candidate_images.total(),
            "removed": page["images_removed"],
            "added": page["images_added"],
        }
        report["tables"] = {
            "source": page["tables_source"],
            "candidate": page["tables_candidate"],
        }
        report["markup_changes"] = [
            {
                "xpath": path if len(path.encode("utf-8")) <= 512 else None,
                "xpath_preview": preview(path),
                "xpath_truncated": len(path.encode("utf-8")) > 512,
                "before": preview(
                    html.tostring(left, encoding="unicode", with_tail=True)
                    if left is not None
                    else ""
                ),
                "after": preview(
                    html.tostring(right, encoding="unicode", with_tail=True)
                    if right is not None
                    else ""
                ),
            }
            for path, left, right in markup_changes[offset : offset + limit]
        ]
        report["offset"], report["limit"] = offset, limit
        report["next_offset"] = offset + limit if offset + limit < total else None
        report["inventories_truncated"] = (
            offset > 0 or report["next_offset"] is not None
        )
        report["inventory_values_truncated"] = clipped
        if len(json.dumps(report, ensure_ascii=False).encode("utf-8")) <= 48000:
            return report
        if limit == 1:
            report["text_changes"] = []
            report["text_changes_truncated"] = before != after
            return report
        limit = max(1, limit // 2)
