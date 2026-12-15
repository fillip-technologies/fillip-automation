"""Dependency-free Markdown → HTML conversion for the Fillip CMS.

The Fillip CMS stores blog bodies as **HTML**, never Markdown. The generation
pipeline still produces Markdown, so the live CMS adapter converts it with this
small, deterministic converter. It covers the elements the CMS supports:
headings, paragraphs, lists, tables, links, images, blockquotes and code.

This is intentionally not a full CommonMark implementation. It is only used on
content this project generated or that the user explicitly supplied.
"""

from __future__ import annotations

import html
import re

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_ITEM = re.compile(r"^[-*+]\s+(.*)$")
_OL_ITEM = re.compile(r"^\d+[.)]\s+(.*)$")
_HR = re.compile(r"^(-{3,}|\*{3,}|_{3,})$")
_TABLE_SEP = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__")
_ITALIC = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)|(?<!_)_([^_]+)_(?!_)")


def _inline(text: str) -> str:
    """Render inline Markdown. Text is HTML-escaped before formatting."""
    escaped = html.escape(text, quote=False)
    escaped = _CODE.sub(r"<code>\1</code>", escaped)
    escaped = _IMAGE.sub(r'<img src="\2" alt="\1">', escaped)
    escaped = _LINK.sub(r'<a href="\2">\1</a>', escaped)
    escaped = _BOLD.sub(lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", escaped)
    escaped = _ITALIC.sub(lambda m: f"<em>{m.group(1) or m.group(2)}</em>", escaped)
    return escaped


def _split_row(line: str) -> list[str]:
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [cell.strip() for cell in row.split("|")]


def _starts_block(line: str, lines: list[str], index: int) -> bool:
    if line.startswith("```") or line.startswith(">"):
        return True
    if _HEADING.match(line) or _UL_ITEM.match(line) or _OL_ITEM.match(line):
        return True
    if _HR.match(line):
        return True
    return "|" in line and index + 1 < len(lines) and bool(
        _TABLE_SEP.match(lines[index + 1].strip())
    )


def _consume_list(lines: list[str], index: int, *, ordered: bool) -> tuple[list[str], int]:
    pattern = _OL_ITEM if ordered else _UL_ITEM
    items: list[str] = []
    while index < len(lines):
        match = pattern.match(lines[index].strip())
        if not match:
            break
        items.append(match.group(1).strip())
        index += 1
    return items, index


def markdown_to_html(markdown: str) -> str:
    """Convert supported Markdown into HTML suitable for the Fillip CMS."""
    if not markdown or not markdown.strip():
        return ""

    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    output: list[str] = []
    index = 0
    total = len(lines)

    while index < total:
        stripped = lines[index].strip()
        if not stripped:
            index += 1
            continue

        if stripped.startswith("```"):
            language = stripped[3:].strip()
            index += 1
            buffer: list[str] = []
            while index < total and not lines[index].strip().startswith("```"):
                buffer.append(lines[index])
                index += 1
            index += 1  # closing fence
            class_attr = f' class="language-{html.escape(language)}"' if language else ""
            code = html.escape("\n".join(buffer))
            output.append(f"<pre><code{class_attr}>{code}</code></pre>")
            continue

        heading = _HEADING.match(stripped)
        if heading:
            level = len(heading.group(1))
            output.append(f"<h{level}>{_inline(heading.group(2).strip())}</h{level}>")
            index += 1
            continue

        if _HR.match(stripped):
            output.append("<hr>")
            index += 1
            continue

        if stripped.startswith(">"):
            quoted: list[str] = []
            while index < total and lines[index].strip().startswith(">"):
                quoted.append(lines[index].strip()[1:].lstrip())
                index += 1
            inner = markdown_to_html("\n".join(quoted))
            output.append(f"<blockquote>{inner}</blockquote>")
            continue

        if (
            "|" in stripped
            and index + 1 < total
            and _TABLE_SEP.match(lines[index + 1].strip())
        ):
            header = _split_row(stripped)
            index += 2
            rows: list[list[str]] = []
            while index < total and lines[index].strip() and "|" in lines[index]:
                rows.append(_split_row(lines[index]))
                index += 1
            head_html = "".join(f"<th>{_inline(cell)}</th>" for cell in header)
            body_html = "".join(
                "<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>"
                for row in rows
            )
            output.append(
                f"<table><thead><tr>{head_html}</tr></thead>"
                f"<tbody>{body_html}</tbody></table>"
            )
            continue

        if _UL_ITEM.match(stripped):
            items, index = _consume_list(lines, index, ordered=False)
            output.append(
                "<ul>" + "".join(f"<li>{_inline(item)}</li>" for item in items) + "</ul>"
            )
            continue

        if _OL_ITEM.match(stripped):
            items, index = _consume_list(lines, index, ordered=True)
            output.append(
                "<ol>" + "".join(f"<li>{_inline(item)}</li>" for item in items) + "</ol>"
            )
            continue

        paragraph = [stripped]
        index += 1
        while index < total:
            candidate = lines[index].strip()
            if not candidate:
                break
            if _starts_block(candidate, lines, index):
                break
            paragraph.append(candidate)
            index += 1
        output.append("<p>" + _inline(" ".join(paragraph)) + "</p>")

    return "\n".join(output)
