"""Schemas for the AI SEO Optimizer for existing CMS content."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from fillip_content.schemas.blog import Blog, FAQItem
from fillip_content.schemas.seo import SeoAudit
from fillip_content.schemas.social import utcnow

OptimizationRecordStatus = Literal[
    "queued", "running", "completed", "failed", "saved_draft", "updated"
]

OPTIMIZER_DISCLAIMER = (
    "SEO suggestions are content recommendations, not ranking guarantees. "
    "No tool can guarantee search rankings or traffic. Review facts, links and "
    "claims before publishing."
)

AUDIT_BASIS_DESCRIPTION = (
    "Deterministic 10-check content audit (focus keyword placement in title, "
    "intro, meta title, meta description and slug; meta lengths; H2/H3 heading "
    "count; minimum 600 words). It does not crawl the web, measure readability, "
    "backlinks or real search rankings."
)


class InternalLinkSuggestion(BaseModel):
    """A suggested internal link restricted to an existing CMS blog post."""

    anchor_text: str = ""
    target_blog_id: str = ""
    target_slug: str = ""
    target_title: str = ""
    reason: str = ""
    verified: bool = False


class SeoOptimizationDraft(BaseModel):
    """Structured AI output for optimizing one existing blog post."""

    title: str = ""
    meta_title: str = ""
    meta_description: str = ""
    excerpt: str = ""
    slug_suggestion: str = ""
    focus_keyword: str = ""
    secondary_keywords: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    headings: list[str] = Field(default_factory=list)
    body_markdown: str = ""
    content_gaps: list[str] = Field(default_factory=list)
    internal_link_suggestions: list[InternalLinkSuggestion] = Field(
        default_factory=list
    )
    faq: list[FAQItem] = Field(default_factory=list)
    image_alt_text: str = ""
    outdated_sections: list[str] = Field(default_factory=list)
    change_summary: list[str] = Field(default_factory=list)


class SeoOptimizedBlog(BaseModel):
    """Normalized, unapplied optimized content for a blog post."""

    title: str
    slug: str = ""
    slug_suggestion: str = ""
    excerpt: str = ""
    body_markdown: str
    meta_title: str = ""
    meta_description: str = ""
    focus_keyword: str = ""
    secondary_keywords: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    alt_text: str = ""
    headings: list[str] = Field(default_factory=list)
    content_gaps: list[str] = Field(default_factory=list)
    internal_link_suggestions: list[InternalLinkSuggestion] = Field(
        default_factory=list
    )
    faq: list[FAQItem] = Field(default_factory=list)
    outdated_sections: list[str] = Field(default_factory=list)
    change_summary: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class SeoOptimizationRecord(BaseModel):
    """Persisted optimizer job/result history item."""

    id: str
    blog_id: str
    blog_title: str = ""
    source_status: str = ""
    status: OptimizationRecordStatus = "queued"
    stage: str = "queued"
    progress: int = 0
    original: Blog | None = None
    optimized: SeoOptimizedBlog | None = None
    audit_before: SeoAudit | None = None
    audit_after: SeoAudit | None = None
    focus_keyword_requested: str = ""
    error: str = ""
    error_code: str = ""
    attempts: int = 0
    idempotency_key: str = ""
    slug_before: str = ""
    slug_after: str = ""
    url_before: str = ""
    url_after: str = ""
    slug_preserved: bool = True
    url_changed: bool = False
    original_preserved: bool = True
    saved_mode: str = ""
    saved_blog_id: str = ""
    saved_blog_url: str = ""
    saved_at: datetime | None = None
    disclaimer: str = OPTIMIZER_DISCLAIMER
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class SeoFieldChange(BaseModel):
    field: str
    label: str
    before: str = ""
    after: str = ""
    changed: bool = False


class SeoOptimizationComparison(BaseModel):
    changes: list[SeoFieldChange] = Field(default_factory=list)
    audit_before: SeoAudit | None = None
    audit_after: SeoAudit | None = None
    score_delta: int = 0
    slug_before: str = ""
    slug_after: str = ""
    slug_preserved: bool = True
    url_changed: bool = False
    original_preserved: bool = True
    ranking_improvement_claimed: bool = False
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoOptimizationRecordView(BaseModel):
    record: SeoOptimizationRecord
    comparison: SeoOptimizationComparison | None = None
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoOptimizationRecordList(BaseModel):
    items: list[SeoOptimizationRecord] = Field(default_factory=list)
    total: int = 0
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoAuditBasis(BaseModel):
    description: str = AUDIT_BASIS_DESCRIPTION
    checks: list[str] = Field(
        default_factory=lambda: [
            "keyword_set",
            "keyword_in_title",
            "keyword_in_intro",
            "keyword_in_meta_title",
            "keyword_in_meta_description",
            "keyword_in_slug",
            "meta_title_length",
            "meta_description_length",
            "heading_structure",
            "min_words",
        ]
    )
    limitations: str = (
        "Score measures only the deterministic checks listed above; it is not a "
        "search-engine ranking score."
    )


class SeoOptimizerBlogItem(BaseModel):
    id: str
    title: str
    slug: str = ""
    status: str = "draft"
    category: str = ""
    url: str = ""
    simulated: bool = False
    focus_keyword: str = ""
    meta_title: str = ""
    meta_description: str = ""
    published_at: datetime | None = None
    updated_at: datetime | None = None
    created_at: datetime | None = None
    latest_record: SeoOptimizationRecord | None = None


class SeoOptimizerBlogList(BaseModel):
    items: list[SeoOptimizerBlogItem] = Field(default_factory=list)
    total: int = 0
    limit: int = 20
    offset: int = 0
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoOptimizerBlogDetail(BaseModel):
    blog: Blog
    audit: SeoAudit
    audit_basis: SeoAuditBasis = Field(default_factory=SeoAuditBasis)
    latest_record: SeoOptimizationRecord | None = None
    history: list[SeoOptimizationRecord] = Field(default_factory=list)
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoAuditResult(BaseModel):
    blog_id: str
    audit: SeoAudit
    audit_basis: SeoAuditBasis = Field(default_factory=SeoAuditBasis)
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoOptimizeRequest(BaseModel):
    idempotency_key: str = Field(default="", max_length=200)
    focus_keyword: str = Field(default="", max_length=200)
    background: bool = True


class SeoBulkAuditRequest(BaseModel):
    blog_ids: list[str] = Field(min_length=1, max_length=100)


class SeoBulkAuditItem(BaseModel):
    blog_id: str
    title: str = ""
    audit: SeoAudit | None = None
    error: str = ""


class SeoBulkAuditResult(BaseModel):
    items: list[SeoBulkAuditItem] = Field(default_factory=list)
    total: int = 0
    audit_basis: SeoAuditBasis = Field(default_factory=SeoAuditBasis)
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoBulkOptimizeRequest(BaseModel):
    blog_ids: list[str] = Field(min_length=1, max_length=50)
    idempotency_key: str = Field(default="", max_length=120)
    focus_keyword: str = Field(default="", max_length=200)


class SeoBulkOptimizeResult(BaseModel):
    records: list[SeoOptimizationRecord] = Field(default_factory=list)
    total: int = 0
    created: int = 0
    message: str = ""
    disclaimer: str = OPTIMIZER_DISCLAIMER


class SeoSaveRequest(BaseModel):
    target: Literal["new_draft", "update_existing"] = "new_draft"
    confirm: bool = False
    idempotency_key: str = Field(default="", max_length=200)


class SeoSaveResult(BaseModel):
    record: SeoOptimizationRecord
    blog: Blog | None = None
    comparison: SeoOptimizationComparison | None = None
    already_saved: bool = False
    message: str = ""
    disclaimer: str = OPTIMIZER_DISCLAIMER
