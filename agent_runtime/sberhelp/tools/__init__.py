"""Общий набор обработчиков SberHelp для исполнителя SSE."""

from haas_sdk import AsyncHaaS, Tool

from ..article.documents import DocumentCache
from .files import file_tools
from .review_html import review_tool
from .template import template_tools


def sberhelp_tools(client: AsyncHaaS) -> list[Tool]:
    documents = DocumentCache()
    return [
        *file_tools(client, documents),
        *template_tools(client),
        review_tool(client, documents),
    ]
