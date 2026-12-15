"""Keyword research, SEO metadata generation and deterministic SEO auditing."""

from __future__ import annotations

from collections.abc import Callable

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import seo as seo_prompt
from fillip_content.config.settings import Settings
from fillip_content.schemas.blog import BlogInput, slugify
from fillip_content.schemas.common import TopicResearch
from fillip_content.schemas.seo import KeywordResearch, SeoAudit, SeoMetadata, SeoOptimization
from fillip_content.utils.text import count_headings, fit_text, word_count

AIFactory = Callable[[], AIProvider]


class SeoService:
    def __init__(self, settings: Settings, claude_factory: AIFactory) -> None:
        self.settings = settings
        self._claude_factory = claude_factory
        self._keyword_cache: dict[tuple[str, str], KeywordResearch] = {}

    async def research_keywords(
        self,
        topic: str,
        *,
        research: TopicResearch | None = None,
        explicit_primary: str = "",
        language: str | None = None,
        refresh: bool = False,
    ) -> KeywordResearch:
        topic = (topic or "").strip()
        cache_key = (topic.lower(), explicit_primary.strip().lower())
        if not refresh and cache_key in self._keyword_cache:
            return self._keyword_cache[cache_key]

        prompt = seo_prompt.keyword_prompt(
            topic=topic,
            company_name=self.settings.company_name,
            categories=self.settings.category_list,
            research_summary=research.summary if research else "",
            explicit_primary=explicit_primary,
            language=language or self.settings.default_language,
        )
        claude = self._claude_factory()
        keywords = await claude.generate_json(
            prompt=prompt,
            system=seo_prompt.KEYWORD_SYSTEM,
            schema=KeywordResearch,
            max_tokens=min(self.settings.anthropic_max_tokens, 1500),
        )
        keywords.topic = topic
        keywords.primary_keyword = (
            explicit_primary.strip() or keywords.primary_keyword.strip() or topic
        )
        seen: set[str] = set()
        unique_secondary: list[str] = []
        for keyword in keywords.secondary_keywords:
            cleaned = keyword.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                unique_secondary.append(cleaned)
        keywords.secondary_keywords = unique_secondary[:8]
        self._keyword_cache[cache_key] = keywords
        return keywords

    async def generate_metadata(
        self,
        *,
        title: str,
        body_markdown: str,
        keywords: KeywordResearch,
        category: str = "",
        excerpt: str = "",
        language: str | None = None,
    ) -> SeoMetadata:
        prompt = seo_prompt.metadata_prompt(
            title=title,
            body_markdown=body_markdown,
            primary_keyword=keywords.primary_keyword,
            secondary_keywords=keywords.secondary_keywords,
            category=category,
            excerpt=excerpt,
            language=language or self.settings.default_language,
        )
        claude = self._claude_factory()
        metadata = await claude.generate_json(
            prompt=prompt,
            system=seo_prompt.METADATA_SYSTEM,
            schema=SeoMetadata,
            max_tokens=min(self.settings.anthropic_max_tokens, 1200),
        )

        # Normalise so generated metadata is publish-ready and schema-safe.
        metadata.meta_title = fit_text(metadata.meta_title or title, 60)
        metadata.meta_description = fit_text(metadata.meta_description, 155)
        metadata.excerpt = fit_text(metadata.excerpt or excerpt, 200)
        metadata.slug = slugify(metadata.slug or title)
        metadata.focus_keyword = (
            metadata.focus_keyword.strip() or keywords.primary_keyword
        )
        metadata.og_title = fit_text(metadata.og_title or metadata.meta_title, 60)
        metadata.og_description = fit_text(
            metadata.og_description or metadata.meta_description, 200
        )
        metadata.schema_type = metadata.schema_type or "BlogPosting"
        seen: set[str] = set()
        unique_tags: list[str] = []
        for tag in metadata.tags:
            cleaned = tag.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                unique_tags.append(cleaned)
        metadata.tags = unique_tags[:6]
        return metadata

    async def optimize(
        self,
        *,
        title: str,
        body_markdown: str,
        focus_keyword: str = "",
        category: str = "",
        excerpt: str = "",
        secondary_keywords: list[str] | None = None,
        language: str | None = None,
    ) -> SeoOptimization:
        if focus_keyword.strip():
            keywords = KeywordResearch(
                topic=title,
                primary_keyword=focus_keyword.strip(),
                secondary_keywords=secondary_keywords or [],
            )
        else:
            keywords = await self.research_keywords(
                title, explicit_primary="", language=language
            )
            keywords.secondary_keywords = secondary_keywords or keywords.secondary_keywords

        metadata = await self.generate_metadata(
            title=title,
            body_markdown=body_markdown,
            keywords=keywords,
            category=category,
            excerpt=excerpt,
            language=language,
        )
        candidate = BlogInput(
            title=title,
            body_markdown=body_markdown,
            category=category,
            excerpt=excerpt,
            focus_keyword=metadata.focus_keyword,
            secondary_keywords=metadata.secondary_keywords,
            meta_title=metadata.meta_title,
            meta_description=metadata.meta_description,
            slug=metadata.slug,
            og_title=metadata.og_title,
            og_description=metadata.og_description,
            tags=metadata.tags,
            schema_type=metadata.schema_type,
        )
        return SeoOptimization(
            metadata=metadata,
            audit=self.audit(candidate),
            focus_keyword=metadata.focus_keyword,
        )

    @staticmethod
    def audit(blog: BlogInput) -> SeoAudit:
        keyword = (blog.focus_keyword or "").strip().lower()
        title = blog.title or ""
        body = blog.body_markdown or ""
        text = body.lower()
        first_paragraph = " ".join(text.split())[:400]
        words = word_count(body)
        checks = {
            "keyword_set": bool(keyword),
            "keyword_in_title": bool(keyword) and keyword in title.lower(),
            "keyword_in_intro": bool(keyword) and keyword in first_paragraph,
            "keyword_in_meta_title": bool(keyword)
            and keyword in (blog.meta_title or "").lower(),
            "keyword_in_meta_description": bool(keyword)
            and keyword in (blog.meta_description or "").lower(),
            "keyword_in_slug": bool(keyword)
            and slugify(keyword) in (blog.slug or slugify(title)),
            "meta_title_length": 30 <= len(blog.meta_title or "") <= 60,
            "meta_description_length": 70 <= len(blog.meta_description or "") <= 155,
            "heading_structure": count_headings(body) >= 3,
            "min_words": words >= 600,
        }
        messages = {
            "keyword_set": ("Set a focus keyword.", "Choose one realistic primary keyword."),
            "keyword_in_title": (
                "Focus keyword is missing from the title.",
                "Include the focus keyword naturally in the title.",
            ),
            "keyword_in_intro": (
                "Focus keyword is missing from the opening paragraph.",
                "Use the focus keyword once in the first 100 words.",
            ),
            "keyword_in_meta_title": (
                "Focus keyword is missing from the meta title.",
                "Include the focus keyword in the meta title.",
            ),
            "keyword_in_meta_description": (
                "Focus keyword is missing from the meta description.",
                "Include the focus keyword in the meta description.",
            ),
            "keyword_in_slug": (
                "Focus keyword is missing from the slug.",
                "Keep the slug short and aligned with the focus keyword.",
            ),
            "meta_title_length": (
                "Meta title should be 30-60 characters.",
                "Rewrite the meta title to fit search results.",
            ),
            "meta_description_length": (
                "Meta description should be 70-155 characters.",
                "Rewrite the meta description with the key benefit.",
            ),
            "heading_structure": (
                "Fewer than three H2/H3 headings found.",
                "Add descriptive H2/H3 sections for scannability.",
            ),
            "min_words": (
                f"Article is {words} words; aim for at least 600.",
                "Expand thin sections with practical detail, not filler.",
            ),
        }
        issues: list[str] = []
        suggestions: list[str] = []
        penalty = 0
        for check, passed in checks.items():
            if not passed:
                issue, suggestion = messages[check]
                issues.append(issue)
                suggestions.append(suggestion)
                penalty += 9 if check in {"keyword_set", "min_words"} else 7
        score = max(0, 100 - penalty)
        return SeoAudit(
            score=score, issues=issues, suggestions=suggestions, checks=checks
        )
