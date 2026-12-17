"""Social platform schemas: accounts, drafts, previews, posts and results."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SocialPlatform = Literal["linkedin", "facebook", "instagram", "x", "youtube"]
SocialAccountType = Literal["person", "page", "channel"]
SocialPostStatus = Literal[
    "draft", "scheduled", "publishing", "published", "failed", "cancelled"
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_hashtags(values: list[str]) -> list[str]:
    """Strip leading #, de-duplicate case-insensitively and preserve order."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        tag = value.strip().lstrip("#").strip()
        if not tag:
            continue
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
    return result


class SocialAccount(BaseModel):
    """A connected account, page or channel (tokens are never exposed here)."""

    id: str
    platform: SocialPlatform
    account_type: SocialAccountType = "person"
    display_name: str
    external_id: str = ""
    username: str = ""
    connected: bool = True
    scopes: list[str] = Field(default_factory=list)
    token_expires_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SocialAccountList(BaseModel):
    items: list[SocialAccount] = Field(default_factory=list)
    total: int = 0
    mode: Literal["mock", "live"] = "mock"
    warnings: list[str] = Field(default_factory=list)
    refreshed: bool = False


class SocialPlatformCapability(BaseModel):
    platform: SocialPlatform
    label: str
    caption_limit: int
    hashtag_limit: int
    title_limit: int = 0
    description_limit: int = 0
    supports_image: bool = False
    supports_video: bool = False
    supports_title: bool = False
    supports_link: bool = False
    requires_media: bool = False
    notes: str = ""


class SocialPlatformList(BaseModel):
    items: list[SocialPlatformCapability] = Field(default_factory=list)
    total: int = 0


class SocialConnectionStart(BaseModel):
    """OAuth authorization hand-off returned to the caller."""

    platform: SocialPlatform
    authorization_url: str
    state: str
    redirect_uri: str
    expires_at: datetime
    instructions: str = (
        "Open the authorization_url, approve access, then call "
        "complete_social_connection with the returned code and this state."
    )


class SocialCopy(BaseModel):
    """AI-generated platform copy, edited by deterministic platform limits."""

    caption: str
    title: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)


class SocialPostDraft(BaseModel):
    """A platform-specific post that has not been published yet."""

    platform: SocialPlatform
    account_id: str = ""
    caption: str
    title: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    link: str = ""
    image_url: str = ""
    video_url: str = ""
    visibility: Literal["public", "connections", "private"] = "public"
    scheduled_at: datetime | None = None

    @field_validator("hashtags")
    @classmethod
    def _normalize(cls, value: list[str]) -> list[str]:
        return normalize_hashtags(value)


class SocialPostPreview(BaseModel):
    """Deterministic preview: final text plus platform limit checks."""

    platform: SocialPlatform
    caption: str
    title: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    link: str = ""
    character_count: int = 0
    caption_limit: int = 0
    hashtag_count: int = 0
    hashtag_limit: int = 0
    valid: bool = False
    warnings: list[str] = Field(default_factory=list)


class SocialPost(BaseModel):
    """A local record of a social post and its platform identifiers."""

    id: str
    platform: SocialPlatform
    account_id: str
    status: SocialPostStatus = "draft"
    caption: str = ""
    title: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    link: str = ""
    image_url: str = ""
    video_url: str = ""
    external_post_id: str = ""
    url: str = ""
    simulated: bool = False
    idempotency_key: str = ""
    error: str = ""
    scheduled_at: datetime | None = None
    attempts: int = 0
    next_attempt_at: datetime | None = None
    published_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SocialPostList(BaseModel):
    items: list[SocialPost] = Field(default_factory=list)
    total: int = 0


class SocialPublishResult(BaseModel):
    post: SocialPost
    duplicate: bool = False
    message: str = ""


class SocialDiagnostic(BaseModel):
    """Safe diagnostic info: effective redirect URIs and SOCIAL_MODE, no secrets."""

    social_mode: str
    redirect_uris: dict[str, str]
    meta_configured: bool
    linkedin_configured: bool
    x_configured: bool
    youtube_configured: bool
    project_root: str
    env_files_loaded: list[str]
