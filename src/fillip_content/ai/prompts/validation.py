"""Prompt for optional AI editorial review (off by default — token efficiency)."""

from __future__ import annotations

SYSTEM = (
    "You are a strict but practical blog editor. Report only concrete, actionable "
    "problems. Do not rewrite the article. Never invent facts. "
    "Return only the requested structured data."
)


def build_prompt(
    *,
    title: str,
    body_markdown: str,
    focus_keyword: str,
    language: str = "en",
) -> str:
    return "\n".join(
        [
            f"Language: {language}",
            f"Focus keyword: {focus_keyword or 'none'}",
            f"Title: {title}",
            "Article:",
            body_markdown[:8000],
            "Review for clarity, structure, accuracy risks and missing context. "
            "Return up to 5 issues and up to 5 suggestions. Do not quote the full "
            "article or add URLs.",
        ]
    )
