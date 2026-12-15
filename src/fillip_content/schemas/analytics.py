"""Analytics schemas: only metrics a platform API actually returns."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from fillip_content.schemas.social import SocialPlatform, utcnow


class PostMetrics(BaseModel):
    post_id: str
    platform: SocialPlatform
    external_post_id: str = ""
    url: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    simulated: bool = False
    fetched_at: datetime = Field(default_factory=utcnow)
    notes: list[str] = Field(default_factory=list)


class AccountMetrics(BaseModel):
    account_id: str
    platform: SocialPlatform
    metrics: dict[str, Any] = Field(default_factory=dict)
    simulated: bool = False
    fetched_at: datetime = Field(default_factory=utcnow)
    notes: list[str] = Field(default_factory=list)


class PerformanceInsight(BaseModel):
    """AI commentary generated strictly from supplied metrics."""

    summary: str
    strengths: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)


class PerformanceSummary(BaseModel):
    post_id: str
    platform: SocialPlatform
    external_post_id: str = ""
    url: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    simulated: bool = False
    fetched_at: datetime = Field(default_factory=utcnow)
    insights: PerformanceInsight | None = None
    notes: list[str] = Field(default_factory=list)
