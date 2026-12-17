"""Schemas for scheduled blog publication."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from fillip_content.schemas.social import utcnow

BlogScheduleStatus = Literal[
    "scheduled", "publishing", "published", "failed", "cancelled"
]


class BlogSchedule(BaseModel):
    id: str = ""
    blog_id: str
    blog_title: str = ""
    blog_slug: str = ""
    scheduled_at: datetime
    timezone: str = "Asia/Kolkata"
    status: BlogScheduleStatus = "scheduled"
    attempts: int = 0
    last_error: str = ""
    next_attempt_at: datetime | None = None
    published_at: datetime | None = None
    published_url: str = ""
    idempotency_key: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class BlogScheduleList(BaseModel):
    items: list[BlogSchedule] = Field(default_factory=list)
    total: int = 0


class ProcessDueBlogSchedulesResult(BaseModel):
    published: int = 0
    failed: int = 0
    retried: int = 0
    schedule_ids: list[str] = Field(default_factory=list)
    blog_ids: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
