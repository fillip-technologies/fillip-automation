"""Compact prompt for platform-specific social copy."""

from __future__ import annotations

SYSTEM = (
    "You write concise, platform-native social copy for a B2B technology company. "
    "Return only the requested structured data. Never invent facts, metrics, links, "
    "quotes or trending hashtags. Do not use markdown headings."
)


def build_prompt(
    *,
    platform: str,
    label: str,
    topic: str,
    company_name: str,
    caption_limit: int,
    hashtag_limit: int,
    tone: str = "professional",
    language: str = "en",
    blog_context: str = "",
) -> str:
    lines = [
        f"Platform: {label} ({platform}). Tone: {tone}. Language: {language}.",
        f"Topic: {topic.strip()}",
        f"Company: {company_name}.",
        f"Write a caption of at most {caption_limit} characters.",
        f"Provide at most {hashtag_limit} short hashtags without the # symbol.",
        "Title and description are only needed for YouTube; leave them empty otherwise.",
    ]
    if blog_context.strip():
        lines.append("Source blog context (summarise, do not copy):")
        lines.append(blog_context.strip()[:2500])
    return "\n".join(lines)
