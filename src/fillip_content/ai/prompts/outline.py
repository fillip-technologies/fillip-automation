"""Prompt for blog outline generation."""

from __future__ import annotations

import json

SYSTEM = (
    "You are an experienced SEO content strategist. Produce practical, "
    "non-promotional outlines. Never fabricate statistics, clients or awards. "
    "Return only the requested structured data."
)


def build_prompt(
    *,
    topic: str,
    company_name: str,
    categories: list[str],
    research_summary: str,
    key_points: list[str],
    primary_keyword: str,
    secondary_keywords: list[str],
    category: str,
    target_word_count: int,
    language: str = "en",
    description: str = "",
    audience: str = "",
    tone: str = "",
) -> str:
    parts = [
        f"Company: {company_name}",
        f"Categories: {', '.join(categories)}",
        f"Topic: {topic}",
        f"Category: {category or 'Business Technology'}",
        f"Language: {language}",
        f"Target word count: {target_word_count}",
        f"Primary keyword: {primary_keyword or topic}",
        f"Secondary keywords: {', '.join(secondary_keywords) or 'none'}",
        f"Research summary: {research_summary}",
        f"Key points: {json.dumps(key_points[:6])}",
    ]
    if description:
        parts.append(f"Short description: {description}")
    if audience:
        parts.append(f"Target audience: {audience}")
    if tone:
        parts.append(f"Tone: {tone}")
    parts.append(
        "Create an outline with 5-8 sections (markdown H2/H3), 2-4 key points "
        "per section, and 3-5 FAQ items. Only include facts supported above."
    )
    return "\n".join(parts)
