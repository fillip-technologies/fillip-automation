"""Automation schemas: scheduled posts, blog distribution and recurring rules."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from fillip_content.schemas.social import SocialPlatform, utcnow

AutomationMode = Literal["manual", "automatic"]


class AutomationTarget(BaseModel):
    """One connected account that receives distributed content."""

    platform: SocialPlatform
    account_id: str


class AutomationTargetResult(BaseModel):
    platform: SocialPlatform
    account_id: str
    post_id: str = ""
    status: str = ""
    error: str = ""


class Automation(BaseModel):
    """A reusable blog-to-social rule.

    `manual` rules run only when explicitly triggered. `automatic` rules with
    `interval_seconds > 0` run from the scheduler once due. Publishing from an
    enabled rule needs no per-post approval (by design), but a rule only ever
    publishes because the user created and enabled it.
    """

    id: str = ""
    name: str
    enabled: bool = True
    mode: AutomationMode = "manual"
    blog_id: str = ""
    targets: list[AutomationTarget] = Field(default_factory=list)
    interval_seconds: int = Field(default=0, ge=0)
    timezone: str = "UTC"
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_status: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AutomationList(BaseModel):
    items: list[Automation] = Field(default_factory=list)
    total: int = 0


class AutomationRun(BaseModel):
    id: str
    automation_id: str
    status: str = "running"
    blog_id: str = ""
    results: list[AutomationTargetResult] = Field(default_factory=list)
    error: str = ""
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None


class AutomationRunList(BaseModel):
    items: list[AutomationRun] = Field(default_factory=list)
    total: int = 0


class DistributeResult(BaseModel):
    blog_id: str
    results: list[AutomationTargetResult] = Field(default_factory=list)


class ProcessDueResult(BaseModel):
    published: int = 0
    failed: int = 0
    retried: int = 0
    automations_run: int = 0
    post_ids: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
    blogs_published: int = 0
    blogs_failed: int = 0
    blogs_retried: int = 0
    schedule_ids: list[str] = Field(default_factory=list)
    blog_ids: list[str] = Field(default_factory=list)
    autopilot_generated: int = 0
    autopilot_scheduled: int = 0
    autopilot_failed: int = 0
