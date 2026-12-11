"""Markdown-рендер бот-сообщений: таблицы, списки, выделение.

Тексты вопросов/теории/фидбека — доверенный контент (скиллы + модель), но
HTML внутри отключён: markdown-it экранирует любые теги. Дополнительно
превращаем «pipe-блоки» без разделителя в таблицы — так старые материализованные
вопросы и новые выглядят одинаково аккуратно.
"""

from __future__ import annotations

import re

from markdown_it import MarkdownIt
from markupsafe import Markup

_md = (
    MarkdownIt("commonmark", {"html": False, "breaks": True})
    .enable("table")
    .enable("strikethrough")
)

_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}")


def _columns(line: str) -> int:
    return len([part for part in line.strip().strip("|").split("|")])


def _add_table_separators(text: str) -> str:
    lines = text.splitlines()
    result: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.strip() and "|" in line:
            block = [line]
            cursor = index + 1
            while cursor < len(lines) and lines[cursor].strip() and "|" in lines[cursor]:
                block.append(lines[cursor])
                cursor += 1
            if len(block) >= 2 and not _SEPARATOR.match(block[1]):
                columns = max(_columns(line), 1)
                block.insert(1, "| " + " | ".join(["---"] * columns) + " |")
            # таблица должна начинаться с нового блока (иначе markdown считает
            # её продолжением списка/абзаца)
            if result and result[-1].strip():
                result.append("")
            result.extend(block)
            if cursor < len(lines) and lines[cursor].strip() and "|" not in lines[cursor]:
                result.append("")
            index = cursor
        else:
            result.append(line)
            index += 1
    return "\n".join(result)


def render_markdown(text: str) -> Markup:
    return Markup(_md.render(_add_table_separators(text or "")))
