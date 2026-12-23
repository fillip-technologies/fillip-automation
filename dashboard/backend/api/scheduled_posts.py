"""Scheduler REST endpoints for social posts and the unified calendar."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Body, Depends, Path, Query
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.errors import ContentValidationError
from fillip_content.schemas.automation import ProcessDueResult
from fillip_content.schemas.social import (
    SocialPlatform,
    SocialPost,
    SocialPostList,
    SocialPostStatus,
)
from fillip_content.services.social_service import SocialService

from .deps import get_runtime

router = APIRouter(tags=["scheduled-posts"])

_VALID_POST_STATUSES = {
    "draft",
    "scheduled",
    "publishing",
    "published",
    "failed",
    "cancelled",
}


class ReschedulePostRequest(BaseModel):
    scheduled_at: datetime | str
    timezone: str = ""


class ProcessDueRequest(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)


def _get_svc(runtime: Runtime) -> SocialService:
    return runtime.social_service


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


@router.get("", response_model=SocialPostList, summary="List social posts by status")
async def list_scheduled_posts(
    runtime: Runtime = Depends(get_runtime),
    platform: SocialPlatform | None = Query(default=None, description="Filter by platform"),
    status: str = Query(default="scheduled", description="scheduled|failed|published|cancelled|all"),
    limit: int = Query(default=50, ge=1, le=1000, description="Max items"),
) -> SocialPostList:
    """List social posts, defaulting to scheduled ones for compatibility."""
    svc = _get_svc(runtime)
    normalized = (status or "scheduled").strip().lower()
    status_filter: SocialPostStatus | None
    if normalized == "all":
        status_filter = None
    elif normalized in _VALID_POST_STATUSES:
        status_filter = normalized  # type: ignore[assignment]
    else:
        raise ContentValidationError(
            "Invalid status filter. Use all, scheduled, failed, published, cancelled, draft or publishing."
        )
    return await svc.list_posts(platform=platform, limit=limit, status=status_filter)


@router.get("/calendar", summary="Unified schedule calendar (blog schedules + social posts)")
async def schedule_calendar(
    runtime: Runtime = Depends(get_runtime),
    kind: Literal["all", "social", "blog"] = Query(default="all"),
    status: str = Query(default="all", description="Filter by status or all"),
    limit: int = Query(default=500, ge=1, le=1000),
) -> dict:
    """Return blog schedules and social posts normalized into one list."""
    normalized_status = (status or "all").strip().lower()
    items: list[dict] = []
    if kind in ("all", "social"):
        social_status = None if normalized_status == "all" else normalized_status
        if social_status is not None and social_status not in _VALID_POST_STATUSES:
            raise ContentValidationError(f"Invalid status filter '{status}'.")
        posts = await runtime.social_service.list_posts(
            platform=None, limit=min(limit * 2, 1000), status=social_status
        )
        for post in posts.items:
            moment = post.scheduled_at or post.published_at or post.created_at
            items.append(
                {
                    "kind": "social",
                    "id": post.id,
                    "post_id": post.id,
                    "platform": post.platform,
                    "title": post.title or post.caption or "Social post",
                    "preview": (post.caption or post.description or "")[:160],
                    "status": post.status,
                    "scheduled_at": _iso(post.scheduled_at or post.published_at),
                    "published_at": _iso(post.published_at),
                    "timezone": runtime.settings.scheduler_timezone,
                    "account_id": post.account_id,
                    "error": post.error,
                    "attempts": post.attempts,
                    "next_attempt_at": _iso(post.next_attempt_at),
                    "url": post.url,
                    "simulated": post.simulated,
                    "_sort": _iso(moment) or _iso(post.created_at),
                }
            )
    if kind in ("all", "blog"):
        if normalized_status == "all":
            schedules = await runtime.blog_schedule_service.list_schedules(limit=limit)
        else:
            if normalized_status not in {
                "scheduled",
                "publishing",
                "published",
                "failed",
                "cancelled",
            }:
                raise ContentValidationError(f"Invalid status filter '{status}'.")
            schedules = await runtime.blog_schedule_service.list_schedules(
                status=normalized_status,  # type: ignore[arg-type]
                limit=limit,
            )
        for schedule in schedules.items:
            items.append(
                {
                    "kind": "blog",
                    "id": schedule.id,
                    "schedule_id": schedule.id,
                    "blog_id": schedule.blog_id,
                    "platform": "blog",
                    "title": schedule.blog_title or schedule.blog_id,
                    "preview": schedule.blog_slug,
                    "status": schedule.status,
                    "scheduled_at": _iso(schedule.scheduled_at),
                    "published_at": _iso(schedule.published_at),
                    "timezone": schedule.timezone,
                    "error": schedule.last_error,
                    "attempts": schedule.attempts,
                    "next_attempt_at": _iso(schedule.next_attempt_at),
                    "url": schedule.published_url,
                    "simulated": runtime.settings.cms_mode == "mock",
                    "_sort": _iso(schedule.scheduled_at),
                }
            )
    items.sort(key=lambda item: item["_sort"] or "")
    if len(items) > limit:
        items = items[:limit]
    for item in items:
        item.pop("_sort", None)
    return {"items": items, "total": len(items)}


@router.post("/process-due", response_model=ProcessDueResult, summary="Process due social, blog and automation jobs")
async def process_due(
    runtime: Runtime = Depends(get_runtime),
    payload: ProcessDueRequest | None = Body(default=None),
) -> ProcessDueResult:
    """Manually run due work through the existing scheduler/automation service."""
    limit = payload.limit if payload is not None else 25
    return await runtime.automation_service.process_due(limit=limit)


@router.post("/{post_id}/cancel", response_model=SocialPost, summary="Cancel a scheduled post")
async def cancel_scheduled_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Post ID"),
) -> SocialPost:
    """Cancel a scheduled social post."""
    return await _get_svc(runtime).cancel_scheduled_post(post_id=post_id)


@router.post("/{post_id}/retry", response_model=SocialPost, summary="Retry a failed social post")
async def retry_failed_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Failed post ID"),
) -> SocialPost:
    """Retry publishing a failed social post immediately."""
    return await _get_svc(runtime).retry_failed_post(post_id=post_id)


@router.post("/{post_id}/reschedule", response_model=SocialPost, summary="Reschedule a scheduled post")
async def reschedule_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Scheduled post ID"),
    payload: ReschedulePostRequest = Body(...),
) -> SocialPost:
    """Move a scheduled social post to a new future time."""
    return await _get_svc(runtime).reschedule_scheduled_post(
        post_id,
        payload.scheduled_at,
        timezone_name=payload.timezone,
    )
