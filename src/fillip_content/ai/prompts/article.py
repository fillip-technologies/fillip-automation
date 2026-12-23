"""Prompt for full article generation."""

from __future__ import annotations

import json

SYSTEM = (
    "You are a senior technical content writer for a software and AI solutions "
    "company. Write clear, specific, non-promotional articles in Markdown. "
    "Never invent client names, testimonials, statistics, certifications or "
    "sources. Do not mention being an AI. Return only the requested structured data."
)


def build_prompt(
    *,
    company_name: str,
    company_description: str,
    outline_json: str,
    primary_keyword: str,
    secondary_keywords: list[str],
    category: str,
    target_word_count: int,
    language: str = "en",
    description: str = "",
    audience: str = "",
    tone: str = "",
) -> str:
    outline = json.loads(outline_json)
    parts = [
        f"Company: {company_name}",
        f"Company description: {company_description}",
        f"Audience: {audience or 'business and technology decision makers'}",
        f"Category: {category or 'Business Technology'}",
        f"Language: {language}",
        f"Primary keyword: {primary_keyword}",
        f"Secondary keywords: {', '.join(secondary_keywords) or 'none'}",
        f"Target word count: roughly {target_word_count} words (do not pad)",
    ]
    if description:
        parts.append(f"Brief: {description}")
    if tone:
        parts.append(f"Tone: {tone}")
    parts.extend(
        [
            "Outline:",
            json.dumps(outline, ensure_ascii=False)[:8000],
            "Write the article:",
            "- Start with an H1 title and a 2-3 sentence intro containing the primary keyword naturally.",
            "- Use only the outline's H2/H3 headings.",
            "- Prefer concrete examples and checklists; no fabricated data or links.",
            "- Include the FAQ as an H2 with concise answers.",
            "- Provide a 1-2 sentence excerpt and 3-6 tags.",
            "- If a source list is supplied in the outline, reference sources by name only.",
        ]
    )
    return "\n".join(parts)
