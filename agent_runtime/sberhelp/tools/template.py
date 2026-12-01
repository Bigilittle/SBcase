"""Шаблон статьи SberHelp и статическая проверка готового HTML."""

import hashlib
from importlib.resources import files
from typing import Any

from haas_sdk import AsyncHaaS, tool

from .. import article
from ..article.contract import check_contract
from .files import upload_artifact


def template_tools(client: AsyncHaaS):
    assets = files(article).joinpath("resources")
    template_shell = assets.joinpath("template.html").read_text(encoding="utf-8")
    base_css = assets.joinpath("template.css").read_text(encoding="utf-8")

    @tool(version="4cb834f982f4c47d")
    async def get_html_template() -> dict[str, Any]:
        """Get the canonical shell as a file, with its complete CSS already embedded. Use save_html text edits to fill TITLE, BODY_CLASS, ARTICLE_BODY, NAVIGATOR and OPTIONAL_SCRIPT. Every article needs the Navigator panel and its script, including linear articles. The template contains no product facts."""
        content = template_shell.replace("{{BASE_CSS}}", base_css).encode()
        file = await upload_artifact(client, content, filename="article-template.html")
        return {
            "file_id": file["id"],
            "sha256": hashlib.sha256(content).hexdigest(),
            "template": content.decode(),
            "instruction": "Это весь каркас и весь CSS: дополнительно читать или исследовать файл не нужно. CSS уже встроен: не переписывай его. Замени остальные маркеры точными edits в save_html; title экранируй как текст. Не передавай шаблон как исходник редактору.",
        }

    @tool(version="4cb834f982f4c47d")
    async def check_html_contract(
        candidate_file_id: str, source_file_id: str | None = None
    ) -> dict[str, Any]:
        """Statically check the HTML shell, unchanged CSS and source client phrases. Pass the original file for link_warnings about missing href/src URLs. local_link_warnings lists local links without a target. Neither warning blocks saving or delivering HTML. Page scripts and rendering are not executed."""
        candidate = (await client.files.content(candidate_file_id)).decode("utf-8-sig")
        source = (
            (await client.files.content(source_file_id)).decode("utf-8-sig")
            if source_file_id
            else None
        )
        return {
            "file_id": candidate_file_id,
            **check_contract(candidate, base_css, source),
        }

    return get_html_template, check_html_contract
