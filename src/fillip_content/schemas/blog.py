"""Blog, outline, article, publishing and workflow schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from fillip_content.schemas.common import SourceRef, ValidationReport

BlogStatus = Literal["draft", "publishing", "published", "failed"]


def slugify(value: str) -> str:
    """Create a URL-safe lowercase slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:80].strip("-")


class BlogInput(BaseModel):
    """Blog fields accepted by save/validate/generate tools (plan §11)."""

    title: str = ""
    slug: str = ""
    excerpt: str = ""
    body_markdown: str = ""
    content_format: Literal["markdown", "html"] = "markdown"
    author_name: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    featured_image: str = ""
    alt_text: str = ""
    meta_title: str = ""
    meta_description: str = ""
    focus_keyword: str = ""
    secondary_keywords: list[str] = Field(default_factory=list)
    # Raw SEO keywords string as stored by the Fillip CMS (`seoKeywords`).
    seo_keywords: str = ""
    # Human-readable reading time, e.g. "5 min" (Fillip CMS `readingTime`).
    reading_time: str = ""
    canonical_url: str = ""
    og_title: str = ""
    og_description: str = ""
    og_image: str = ""
    robots_index: bool = True
    robots_follow: bool = True
    schema_type: str = "BlogPosting"
    sources: list[SourceRef] = Field(default_factory=list)

    @field_validator("slug")
    @classmethod
    def _normalize_slug(cls, value: str) -> str:
        return slugify(value) if value.strip() else ""

    @model_validator(mode="after")
    def _derive_slug(self) -> "BlogInput":
        if not self.slug and self.title.strip():
            self.slug = slugify(self.title)
        return self


class Blog(BlogInput):
    """Persisted blog as returned by the CMS (the source of truth)."""

    id: str = ""
    status: BlogStatus = "draft"
    published_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    url: str = ""
    simulated: bool = False


class BlogPatch(BaseModel):
    """Partial update. Status changes only happen through publish_blog."""

    title: str | None = None
    slug: str | None = None
    excerpt: str | None = None
    body_markdown: str | None = None
    content_format: Literal["markdown", "html"] | None = None
    author_name: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    featured_image: str | None = None
    alt_text: str | None = None
    meta_title: str | None = None
    meta_description: str | None = None
    focus_keyword: str | None = None
    secondary_keywords: list[str] | None = None
    seo_keywords: str | None = None
    reading_time: str | None = None
    canonical_url: str | None = None
    og_title: str | None = None
    og_description: str | None = None
    og_image: str | None = None
    robots_index: bool | None = None
    robots_follow: bool | None = None
    schema_type: str | None = None
    sources: list[SourceRef] | None = None

    @field_validator("slug")
    @classmethod
    def _normalize_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return slugify(value)

    def fields(self) -> dict:
        return self.model_dump(exclude_unset=True, exclude_none=True)


class BlogSummary(BaseModel):
    id: str
    title: str
    slug: str
    status: BlogStatus
    category: str = ""
    published_at: datetime | None = None
    updated_at: datetime | None = None
    created_at: datetime | None = None
    url: str = ""
    simulated: bool = False


class BlogList(BaseModel):
    items: list[BlogSummary] = Field(default_factory=list)
    total: int = 0
    limit: int = 20
    offset: int = 0


class PublishResult(BaseModel):
    blog_id: str
    status: Literal["published", "unpublished", "failed"]
    url: str = ""
    simulated: bool = False
    cms_mode: str = "mock"
    published_at: datetime | None = None
    message: str = ""


class DeleteResult(BaseModel):
    """Outcome of a permanent blog deletion."""

    slug: str
    deleted: bool = True
    simulated: bool = False
    cms_mode: str = "mock"
    message: str = ""


class OutlineSection(BaseModel):
    heading: str
    level: int = Field(default=2, ge=2, le=4)
    key_points: list[str] = Field(default_factory=list)
    target_words: int = 0


class FAQItem(BaseModel):
    question: str
    answer: str


class BlogOutline(BaseModel):
    title: str
    search_intent: str = ""
    primary_keyword: str = ""
    secondary_keywords: list[str] = Field(default_factory=list)
    target_word_count: int = 1200
    sections: list[OutlineSection] = Field(default_factory=list)
    faq: list[FAQItem] = Field(default_factory=list)


class ArticleDraft(BaseModel):
    title: str
    excerpt: str = ""
    body_markdown: str
    tags: list[str] = Field(default_factory=list)
    category: str = ""


class GeneratedBlog(BaseModel):
    """Result of the complete research → SEO → generate → validate → save workflow."""

    mode: Literal["draft", "published", "failed"] = "draft"
    blog: Blog
    validation: ValidationReport
    publish_result: PublishResult | None = None
    steps: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    research_source_type: str = ""
    research_note: str = ""
