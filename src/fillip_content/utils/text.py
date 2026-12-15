"""Small, dependency-free text helpers shared by validation and SEO."""

from __future__ import annotations

import re

_BLOCKED_TAGS = ("script", "style", "iframe", "object", "embed", "form")

_TAG_BLOCK_PATTERNS = [
    re.compile(
        rf"<{tag}\b[^>]*>.*?</{tag}\s*>", re.IGNORECASE | re.DOTALL
    )
    for tag in _BLOCKED_TAGS
] + [
    re.compile(rf"<\s*/?\s*{tag}\b[^>]*>", re.IGNORECASE)
    for tag in _BLOCKED_TAGS
]

_EVENT_HANDLER = re.compile(
    r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE
)
_JS_URL = re.compile(r"(javascript\s*:)", re.IGNORECASE)
_NULLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def sanitize_markdown(value: str) -> str:
    """Remove scriptable HTML from markdown/HTML before it reaches the CMS.

    This deliberately does not strip ordinary markup or Markdown formatting.
    """
    if not value:
        return ""
    cleaned = _NULLS.sub("", value)
    for pattern in _TAG_BLOCK_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    cleaned = _EVENT_HANDLER.sub("", cleaned)
    cleaned = _JS_URL.sub("", cleaned)
    return cleaned.strip()


def contains_unsafe_html(value: str) -> bool:
    return bool(value) and sanitize_markdown(value) != value.strip()


def strip_markup(value: str) -> str:
    """Rough plain-text version used for word counts and keyword checks."""
    text = re.sub(r"```.*?```", " ", value or "", flags=re.DOTALL)
    text = re.sub(r"``.*?``", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[#>*_~`|]+", " ", text)
    return text


def word_count(value: str) -> int:
    return len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*", strip_markup(value)))


def count_headings(value: str) -> int:
    return len(re.findall(r"(?m)^#{2,3}\s+\S", value or ""))


def fit_text(value: str, limit: int) -> str:
    """Trim to a limit on a word boundary without leaving dangling punctuation."""
    text = " ".join((value or "").split())
    if len(text) <= limit:
        return text
    cut = text[: max(1, limit - 1)]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:-").strip()
