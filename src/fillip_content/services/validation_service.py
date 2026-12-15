"""Deterministic content validation plus optional AI editorial review."""

from __future__ import annotations

import re
from collections.abc import Callable

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import validation as validation_prompt
from fillip_content.config.settings import Settings
from fillip_content.schemas.blog import BlogInput
from fillip_content.schemas.common import EditorialReview, ValidationReport
from fillip_content.utils.text import (
    contains_unsafe_html,
    count_headings,
    word_count,
)

_PLACEHOLDER = re.compile(
    r"(lorem ipsum|todo\s*:|\btbd\b|\[insert|placeholder text|"
    r"your company name|example\.com)",
    re.IGNORECASE,
)


class ValidationService:
    def __init__(
        self,
        settings: Settings,
        claude_factory: Callable[[], AIProvider] | None = None,
    ) -> None:
        self.settings = settings
        self._claude_factory = claude_factory

    def validate(self, blog: BlogInput, *, strict: bool = False) -> ValidationReport:
        """Validate required fields and publish readiness.

        strict=True is used before publishing (SEO fields and minimum depth are
        required). Drafts may skip strict checks.
        """
        title = (blog.title or "").strip()
        body = blog.body_markdown or ""
        words = word_count(body)
        headings = count_headings(body)
        body_safe = not contains_unsafe_html(body)
        excerpt_safe = not contains_unsafe_html(blog.excerpt)

        checks = {
            "title": bool(title),
            "body": bool(body),
            "slug": bool(blog.slug),
            "body_safe": body_safe,
            "excerpt_safe": excerpt_safe,
            "word_count_300": words >= 300,
            "word_count_600": words >= 600,
            "heading_structure": headings >= 3,
            "focus_keyword": bool((blog.focus_keyword or "").strip()),
            "meta_title": bool((blog.meta_title or "").strip()),
            "meta_description": bool((blog.meta_description or "").strip()),
            "keyword_in_title": bool((blog.focus_keyword or "").strip())
            and (blog.focus_keyword or "").strip().lower() in title.lower(),
            "keyword_in_body": bool((blog.focus_keyword or "").strip())
            and (blog.focus_keyword or "").strip().lower() in body.lower(),
            "featured_image": bool((blog.featured_image or "").strip()),
            "alt_text": bool((blog.alt_text or "").strip()),
            "excerpt": bool((blog.excerpt or "").strip()),
            "canonical_url": not blog.canonical_url
            or blog.canonical_url.lower().startswith(("http://", "https://")),
        }

        errors: list[str] = []
        warnings: list[str] = []

        if not checks["title"]:
            errors.append("A blog title is required.")
        if not checks["body"]:
            errors.append("Blog body content is required.")
        if not checks["slug"]:
            errors.append("A URL slug is required (it is derived from the title).")
        if not body_safe or not excerpt_safe:
            errors.append(
                "Content contains unsafe HTML (script/style/iframe/form, inline event "
                "handlers or javascript: URLs). It must be sanitised before publishing."
            )
        if not checks["canonical_url"]:
            warnings.append("canonical_url should be an absolute http(s) URL.")

        if title and len(title) > 70:
            warnings.append("Title is longer than 70 characters; consider shortening it.")
        if title and len(title) < 15:
            warnings.append("Title is very short; add descriptive context.")

        if body and words < 300:
            message = f"Article has only {words} words; publish-ready content needs 300+."
            if strict:
                errors.append(message)
            else:
                warnings.append(message)
        elif words < 600:
            warnings.append(
                f"Article is {words} words; 600+ usually ranks better for this format."
            )
        if body and headings < 3:
            warnings.append("Add at least three H2/H3 sections for scannability.")

        if (blog.meta_title or "") and len(blog.meta_title) > 60:
            warnings.append("meta_title exceeds 60 characters and may be truncated.")
        if (blog.meta_description or "") and len(blog.meta_description) > 155:
            warnings.append("meta_description exceeds 155 characters.")
        if not checks["excerpt"]:
            warnings.append("An excerpt is recommended for blog cards and OG previews.")
        if not checks["featured_image"]:
            warnings.append("No featured image is set.")
        elif not checks["alt_text"]:
            warnings.append("A featured image is set but alt_text is empty.")

        if _PLACEHOLDER.search(title) or _PLACEHOLDER.search(body):
            message = "Content contains placeholder text (e.g. lorem ipsum/TODO/[insert])."
            if strict:
                errors.append(message)
            else:
                warnings.append(message)

        if (blog.focus_keyword or "").strip():
            if not checks["keyword_in_title"]:
                warnings.append("Focus keyword does not appear in the title.")
            if not checks["keyword_in_body"]:
                warnings.append("Focus keyword does not appear in the body.")
        elif strict:
            errors.append("A focus_keyword is required before publishing.")
        if strict and not checks["meta_title"]:
            errors.append("A meta_title is required before publishing.")
        if strict and not checks["meta_description"]:
            errors.append("A meta_description is required before publishing.")
        if strict and not checks["excerpt"]:
            errors.append("An excerpt is required before publishing.")

        return ValidationReport(
            valid=not errors,
            errors=errors,
            warnings=warnings,
            checks=checks,
            word_count=words,
            reading_time_minutes=round(words / 200, 1) if words else 0.0,
        )

    async def editorial_review(
        self, blog: BlogInput, language: str | None = None
    ) -> EditorialReview:
        if self._claude_factory is None:
            raise RuntimeError("Editorial review is not configured.")
        claude = self._claude_factory()
        return await claude.generate_json(
            prompt=validation_prompt.build_prompt(
                title=blog.title,
                body_markdown=blog.body_markdown,
                focus_keyword=blog.focus_keyword,
                language=language or self.settings.default_language,
            ),
            system=validation_prompt.SYSTEM,
            schema=EditorialReview,
            max_tokens=min(self.settings.anthropic_max_tokens, 1200),
        )
