"""Prompt for autonomous blog topic planning.

The planner proposes original topics from the configured company profile and
research context. It never invents news, statistics or citations, and it is
explicitly told to avoid topics that already exist.
"""

from __future__ import annotations

import json

SYSTEM = (
    "You are an editorial planner for the configured company. Propose original, "
    "practical blog topics grounded in the company profile, categories and the supplied "
    "research. Never invent news, statistics, clients, awards or dates. Never repeat "
    "an existing or avoided topic. Return only the requested structured data."
)


def build_prompt(
    *,
    company_name: str,
    company_description: str,
    categories: list[str],
    count: int,
    avoid_topics: list[str],
    research_summary: str = "",
    key_points: list[str] | None = None,
    related_questions: list[str] | None = None,
    language: str = "en",
) -> str:
    parts = [
        f"Company: {company_name}",
        f"Company description: {company_description}",
        f"Relevant categories: {', '.join(categories) or 'business technology'}",
        f"Language: {language}",
        f"Return exactly {max(1, int(count))} distinct blog topics.",
        "Each topic must be a short, specific phrase (about 5-15 words) that a "
        "practitioner would search for. Do not include dates, years or clickbait.",
        "Topics must be genuinely different from each other.",
        "Order the topics from strongest/most valuable to weakest.",
    ]
    if research_summary:
        parts.append(f"Research summary: {research_summary}")
    if key_points:
        parts.append(f"Research key points: {json.dumps(key_points[:8])}")
    if related_questions:
        parts.append(f"Related questions: {json.dumps(related_questions[:8])}")
    if avoid_topics:
        parts.append(
            "Do not use or closely paraphrase any of these existing/avoided topics: "
            + json.dumps(avoid_topics[:120])
        )
    parts.append(
        "Return the topics as a JSON object with a single 'topics' array of strings."
    )
    return "\n".join(parts)
