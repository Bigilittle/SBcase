"""Статические проверки шаблона, фраз и ссылок в HTML-статье SberHelp."""

import re
from typing import Any
from urllib.parse import unquote

from lxml import etree, html


_CALLOUTS = {
    "attention-block": "critical",
    "warning-block": "warning",
    "info-block": "note",
    "success-block": "result",
}
_CALLOUT_CLASSES = frozenset(_CALLOUTS.values())
_LEGACY_CLASSES = frozenset({"quote-block", *_CALLOUTS})


def _with_class(document: html.HtmlElement, name: str) -> list[html.HtmlElement]:
    return document.xpath(
        'descendant-or-self::*[contains(concat(" ",normalize-space(@class)," "), $name)]',
        name=f" {name} ",
    )


def _phrase_text(node: html.HtmlElement) -> str:
    clone = html.fromstring(html.tostring(node, encoding="unicode"))
    for child in clone.xpath('.//button|.//script|.//style|.//*[@aria-hidden="true"]'):
        child.drop_tree()
    for child in _with_class(clone, "editor-comment"):
        if child.getparent() is not None:
            child.drop_tree()
    for child in clone.iter():
        if child.tag in {"p", "li", "br", "div", "section", "blockquote", "tr"}:
            child.text = " " + (child.text or "")
            child.tail = " " + (child.tail or "")
    return " ".join("".join(clone.itertext()).split())


def _link_warnings(
    source: html.HtmlElement, candidate: html.HtmlElement
) -> list[dict[str, str]]:
    """Адреса исходника, отсутствующие в черновике, с контекстом для ревью."""
    warnings = []
    for tag, attribute in (("a", "href"), ("img", "src")):
        present = {(node.get(attribute) or "").strip() for node in candidate.iter(tag)}
        seen = set()
        for node in source.iter(tag):
            url = (node.get(attribute) or "").strip()
            if (
                not url
                or url in present
                or url in seen
                or (attribute == "href" and url.startswith("#"))
            ):
                continue
            seen.add(url)
            parent = node.getparent()
            context = parent if parent is not None else node
            warnings.append(
                {
                    "attribute": attribute,
                    "url": url,
                    "source_xpath": source.getroottree().getpath(node),
                    "context": " ".join(context.text_content().split())[:240],
                }
            )
    return warnings


def _local_link_warnings(document: html.HtmlElement) -> list[dict[str, str]]:
    """Якорные ссылки без цели внутри документа."""
    targets = set(document.xpath("//*[@id]/@id | //a[@name]/@name"))
    warnings = []
    for node in document.iter("a"):
        url = (node.get("href") or "").strip()
        if not url.startswith("#"):
            continue
        target = unquote(url[1:])
        if not target or target.lower() == "top" or target in targets:
            continue
        warnings.append(
            {
                "url": url,
                "candidate_xpath": document.getroottree().getpath(node),
                "context": " ".join(node.text_content().split())[:240],
            }
        )
    return warnings


def _check_shell(
    document: html.HtmlElement, content: str, base_css: str, errors: list[str]
) -> None:
    if not re.match(r"\s*<!doctype\s+html\s*>", content, re.IGNORECASE):
        errors.append("Нужен <!doctype html>.")
    if document.get("lang") != "ru":
        errors.append('Нужен html lang="ru".')
    if not document.xpath('/html/head/meta[translate(@charset,"UTF","utf")="utf-8"]'):
        errors.append("Нужна кодировка UTF-8.")
    if not document.xpath('/html/head/meta[@name="viewport"]'):
        errors.append("Нужен viewport.")
    if not document.xpath("/html/head/title[normalize-space()]"):
        errors.append("Нужен непустой title.")
    bodies = document.xpath("/html/body")
    children = (
        [n for n in bodies[0] if isinstance(n.tag, str)] if len(bodies) == 1 else []
    )
    if [n.tag for n in children[:2]] != ["div", "style"] or any(
        n.tag != "script" for n in children[2:]
    ):
        errors.append(
            "body должен содержать div.article-shell, затем style, затем необязательный script."
        )
    shells = document.xpath('/html/body/div[@class="article-shell"]')
    articles = document.xpath(
        '/html/body/div[@class="article-shell"]/main/article[@class="article-main"]'
    )
    if (
        len(shells) != 1
        or len(articles) != 1
        or len(_with_class(document, "article-main")) != 1
    ):
        errors.append(
            "Сохраните div.article-shell > main > article.article-main без лишней обёртки."
        )
    elif [n.tag for n in shells[0] if isinstance(n.tag, str)] not in (
        ["main"],
        ["main", "aside"],
    ):
        errors.append(
            "В article-shell допустимы main и следующий за ним aside.decision-panel."
        )
    if len(articles) == 1 and [
        n.tag for n in articles[0].getparent() if isinstance(n.tag, str)
    ] != ["article"]:
        errors.append("В main должен находиться только article.article-main.")
    styles = document.xpath("//style")
    if len(styles) != 1 or (styles[0].text or "").strip() != base_css.strip():
        errors.append(
            "Сохраните base-article.css целиком и без изменений в единственном style после article-shell."
        )
    if document.xpath("//h1"):
        errors.append("Стандарт запрещает h1 в статье; название находится в title.")
    if document.xpath('//link[@rel="stylesheet"]|//script[@src]'):
        errors.append("CSS и JavaScript должны быть встроены.")
    if re.search(
        "{{(?:TITLE|BODY_CLASS|ARTICLE_BODY|NAVIGATOR|BASE_CSS|OPTIONAL_SCRIPT)}}",
        content,
    ):
        errors.append("Остались незаполненные маркеры каркаса.")
    ids = document.xpath("//*[@id]/@id")
    if len(ids) != len(set(ids)):
        errors.append("ID должны быть уникальными.")
    semantic = _CALLOUT_CLASSES | {"phrase"}
    for node in document.xpath("//*[@class]"):
        classes = set(node.get("class").split())
        if len(classes & semantic) > 1:
            errors.append(
                "Один callout не может одновременно иметь разные смысловые классы."
            )
        if deprecated := classes & _LEGACY_CLASSES:
            errors.append(
                "Замените старый класс callout стандартным: "
                + ", ".join(sorted(deprecated))
            )
    panels = _with_class(document, "decision-panel")
    for panel in panels:
        if len(panels) != 1 or panel.tag != "aside" or panel.getparent() not in shells:
            errors.append(
                "Навигатор должен быть единственным aside.decision-panel рядом с main."
            )
        for name in (
            "decision-title",
            "decision-content",
            "decision-path",
            "decision-reset",
        ):
            if not panel.xpath(".//*[@id=$name]", name=name):
                errors.append(f"Навигатор: отсутствует {name}.")


def check_contract(
    content: str, base_css: str, source: str | None = None
) -> dict[str, Any]:
    """Проверяет каркас и сравнивает фразы, типы блоков и адреса с исходником."""
    errors: list[str] = []
    try:
        parser = html.HTMLParser()
        document = html.document_fromstring(content, parser=parser)
    except (etree.ParserError, ValueError) as error:
        return {"errors": [str(error)], "missing_phrases": []}
    malformed = [
        entry.message
        for entry in parser.error_log
        if entry.level_name in {"ERROR", "FATAL"}
    ]
    errors.extend(malformed[:5])
    _check_shell(document, content, base_css, errors)
    phrases = _with_class(document, "phrase")
    for number, phrase in enumerate(phrases, 1):
        if _CALLOUT_CLASSES.intersection(phrase.get("class").split()):
            errors.append(
                f"Фраза {number}: нельзя смешивать phrase с другим типом callout."
            )
        buttons = phrase.xpath(".//button")
        if (
            len(buttons) != 1
            or buttons[0].get("type") != "button"
            or (not buttons[0].get("aria-label"))
        ):
            errors.append(
                f"Фраза {number}: нужна одна кнопка type=button с aria-label для копирования."
            )
    expected: set[str] = set()
    callouts = {name: len(_with_class(document, name)) for name in _CALLOUTS.values()}
    source_callouts: dict[str, int] = {}
    link_warnings: list[dict[str, str]] = []
    if source is not None:
        original = html.document_fromstring(source)
        link_warnings = _link_warnings(original, document)
        for old, new in _CALLOUTS.items():
            source_callouts[new] = len(_with_class(original, old)) + len(
                _with_class(original, new)
            )
            if source_callouts[new] and (not callouts[new]):
                errors.append(
                    f"В исходнике есть {old}/{new}, но в результате отсутствует {new}. Сохраните тип размеченного блока."
                )
        expected = {
            _phrase_text(node)
            for cls in ("quote-block", "phrase")
            for node in _with_class(original, cls)
        } - {""}
    actual = {_phrase_text(node) for node in phrases}
    missing = sorted(expected - actual)
    if missing:
        errors.append(f"Не сохранены дословно в phrase: {len(missing)} фраз(ы).")
    return {
        "errors": errors,
        "missing_phrases": missing,
        "source_phrases": len(expected),
        "phrase_count": len(phrases),
        "callouts": callouts,
        "source_callouts": source_callouts,
        "links_checked": source is not None,
        "link_warnings": link_warnings,
        "local_link_warnings": _local_link_warnings(document),
        "scope": "Статическая проверка каркаса, текста фраз, адресов и целей локальных ссылок. JavaScript и отображение страницы не выполнялись.",
    }
