"""Schemas for AI Autopilot: one-click publishing, campaigns and topic plans."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from fillip_content.schemas.blog import ArticleDraft, BlogOutline
from fillip_content.schemas.common import MediaAsset, TopicResearch
from fillip_content.schemas.seo import KeywordResearch, SeoMetadata
from fillip_content.schemas.social import utcnow

AutopilotRunStatus = Literal["running", "completed", "failed"]
AutopilotStepStatus = Literal["pending", "running", "completed", "skipped", "failed"]
AutopilotCampaignMode = Literal["auto_publish", "review_first"]
AutopilotCampaignStatus = Literal["active", "paused", "cancelled", "completed"]
AutopilotFrequency = Literal["daily", "alternate_days", "weekly", "custom"]
AutopilotPostStatus = Literal[
    "pending",
    "generating",
    "draft",
    "scheduled",
    "publishing",
    "published",
    "failed",
    "paused",
    "cancelled",
]


class AutopilotTopicPlan(BaseModel):
    """Structured AI output for a set of fresh blog topics."""

    topics: list[str] = Field(default_factory=list)


class AutopilotStep(BaseModel):
    key: str
    label: str
    status: AutopilotStepStatus = "pending"
    message: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AutopilotArtifacts(BaseModel):
    """Intermediate content results persisted so retries can resume safely."""

    research: TopicResearch | None = None
    keywords: KeywordResearch | None = None
    outline: BlogOutline | None = None
    article: ArticleDraft | None = None
    metadata: SeoMetadata | None = None
    image: MediaAsset | None = None
    image_skipped: bool = False


class AutopilotRun(BaseModel):
    """A one-click autonomous blog publication run with per-stage progress."""

    id: str = ""
    idempotency_key: str = ""
    status: AutopilotRunStatus = "running"
    stage: str = "researching"
    steps: list[AutopilotStep] = Field(default_factory=list)
    attempt: int = 0
    discovery_research: TopicResearch | None = None
    topic: str = ""
    topic_plan: AutopilotTopicPlan | None = None
    artifacts: AutopilotArtifacts = Field(default_factory=AutopilotArtifacts)
    blog_id: str = ""
    title: str = ""
    slug: str = ""
    excerpt: str = ""
    blog_url: str = ""
    published_url: str = ""
    published_at: datetime | None = None
    simulated: bool = False
    warnings: list[str] = Field(default_factory=list)
    error: str = ""
    error_code: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AutopilotRunList(BaseModel):
    items: list[AutopilotRun] = Field(default_factory=list)
    total: int = 0


class AutopilotCampaignPost(BaseModel):
    id: str = ""
    order: int = 0
    topic: str
    title: str = ""
    slug: str = ""
    excerpt: str = ""
    status: AutopilotPostStatus = "pending"
    scheduled_at: datetime | None = None
    blog_id: str = ""
    schedule_id: str = ""
    blog_url: str = ""
    published_url: str = ""
    published_at: datetime | None = None
    simulated: bool = False
    attempts: int = 0
    error: str = ""
    warnings: list[str] = Field(default_factory=list)
    generated_at: datetime | None = None
    approved_at: datetime | None = None
    artifacts: AutopilotArtifacts = Field(default_factory=AutopilotArtifacts)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AutopilotCampaign(BaseModel):
    id: str = ""
    name: str
    mode: AutopilotCampaignMode = "review_first"
    status: AutopilotCampaignStatus = "active"
    posts_count: int = Field(ge=1, le=50)
    start_date: str
    frequency: AutopilotFrequency = "daily"
    interval_days: int = 0
    preferred_time: str = "09:00"
    timezone: str = "UTC"
    destination: str = "website"
    category: str = ""
    language: str = ""
    target_word_count: int = Field(default=1200, ge=300, le=5000)
    posts: list[AutopilotCampaignPost] = Field(default_factory=list)
    idempotency_key: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    paused_at: datetime | None = None
    cancelled_at: datetime | None = None
    completed_at: datetime | None = None


class AutopilotCampaignTotals(BaseModel):
    total: int = 0
    generated: int = 0
    scheduled: int = 0
    published: int = 0
    failed: int = 0
    draft: int = 0
    pending: int = 0
    cancelled: int = 0


class AutopilotCampaignView(BaseModel):
    """Campaign plus derived totals and the next planned publication time."""

    campaign: AutopilotCampaign
    totals: AutopilotCampaignTotals = Field(default_factory=AutopilotCampaignTotals)
    next_publish_at: datetime | None = None


class AutopilotCampaignList(BaseModel):
    items: list[AutopilotCampaignView] = Field(default_factory=list)
    total: int = 0


class AutopilotProcessResult(BaseModel):
    posts_generated: int = 0
    posts_scheduled: int = 0
    posts_failed: int = 0
    posts_recovered: int = 0
    campaign_posts_processed: int = 0
    messages: list[str] = Field(default_factory=list)


class AutopilotCampaignInput(BaseModel):
    """User-facing request to create an AI content campaign."""

    name: str = Field(min_length=1, max_length=120)
    posts_count: int = Field(ge=1, le=50)
    start_date: str = Field(min_length=10, max_length=10)
    frequency: AutopilotFrequency = "daily"
    custom_interval_days: int = Field(default=0, ge=0, le=90)
    preferred_time: str = Field(default="09:00", min_length=1, max_length=5)
    timezone: str = Field(default="", max_length=80)
    destination: str = Field(default="website", max_length=80)
    mode: AutopilotCampaignMode = "review_first"
    category: str = Field(default="", max_length=120)
    language: str = Field(default="", max_length=20)
    target_word_count: int = Field(default=1200, ge=300, le=5000)
    idempotency_key: str = Field(default="", max_length=200)


class AutopilotStatus(BaseModel):
    """Read-only configuration status for the Autopilot screen (no secrets)."""

    cms_mode: str = "mock"
    simulated_publishing: bool = True
    image_generation_configured: bool = False
    timezone: str = "UTC"
    batch_size: int = 2
    enabled: bool = True
    default_mode: str = "review_first"
    default_frequency: str = "daily"
    default_time: str = "09:00"
    max_campaign_posts: int = 50

