"""Prompts for keyword research and SEO metadata generation."""

from __future__ import annotations

KEYWORD_SYSTEM = (
    "You are an SEO keyword strategist. Prioritise realistic, mid-to-long-tail "
    "B2B technology keywords. No fabricated search-volume numbers. "
    "Return only the requested structured data."
)

METADATA_SYSTEM = (
    "You are an SEO editor. Write accurate metadata that reflects the article. "
    "No clickbait, no fabricated claims. Return only the requested structured data."
)


def keyword_prompt(
    *,
    topic: str,
    company_name: str,
    categories: list[str],
    research_summary: str,
    explicit_primary: str = "",
    language: str = "en",
) -> str:
    return "\n".join(
        [
            f"Company: {company_name}",
            f"Categories: {', '.join(categories)}",
            f"Topic: {topic}",
            f"Language: {language}",
            f"Research summary: {research_summary}",
            f"Preferred primary keyword: {explicit_primary or 'choose the best fit'}",
            "Return: one primary keyword, 4-8 secondary keywords, the search intent "
            "(informational/commercial/transactional/navigational), 4-6 related "
            "questions, and a one-sentence content angle.",
        ]
    )


def metadata_prompt(
    *,
    title: str,
    body_markdown: str,
    primary_keyword: str,
    secondary_keywords: list[str],
    category: str,
    excerpt: str,
    language: str = "en",
) -> str:
    return "\n".join(
        [
            f"Title: {title}",
            f"Category: {category}",
            f"Primary keyword: {primary_keyword}",
            f"Secondary keywords: {', '.join(secondary_keywords) or 'none'}",
            f"Existing excerpt: {excerpt or 'none'}",
            f"Language: {language}",
            "Article (truncated):",
            body_markdown[:6000],
            "Return: meta title (<=60 chars), meta description (<=155 chars), "
            "slug, excerpt (<=200 chars), 3-6 tags, og title, og description. "
            "Keep the primary keyword in the meta title and description.",
        ]
    )
