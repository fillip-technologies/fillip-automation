"""Prompt for topic research.

Prompts are short, forbid fabrication and never ask for chain-of-thought.
"""

from __future__ import annotations

from fillip_content.schemas.common import SourceRef

SYSTEM = (
    "You are a senior B2B technology research analyst. Be factual and concise. "
    "Never invent URLs, statistics, clients, testimonials, awards or dates. "
    "Use only the sources provided; if a claim is not supported, omit it. "
    "Return only the requested structured data."
)


def build_prompt(
    *,
    topic: str,
    company_name: str,
    categories: list[str],
    sources: list[SourceRef],
    language: str = "en",
) -> str:
    parts = [
        f"Company: {company_name}",
        f"Relevant categories: {', '.join(categories)}",
        f"Blog topic: {topic}",
        f"Language: {language}",
    ]
    if sources:
        parts.append("Research sources (cite only these URLs):")
        for index, source in enumerate(sources, start=1):
            detail = f"{index}. {source.title} | {source.url}"
            if source.published_at:
                detail += f" | {source.published_at}"
            if source.snippet:
                detail += f" | {source.snippet[:500]}"
            parts.append(detail)
        parts.append(
            "Build: a 3-4 sentence summary, 4-6 key points, the dominant search "
            "intent, and 4-6 related questions. Do not add URLs of your own."
        )
    else:
        parts.append(
            "No live search provider is available. Use only general, durable "
            "background knowledge. Do not invent URLs, citations or statistics. "
            "Build: a 3-4 sentence summary, 4-6 key points, the dominant search "
            "intent, and 4-6 related questions."
        )
    return "\n".join(parts)
