"""Analytics REST endpoints for the Fillip Dashboard.

All overview values are computed from real stored records (CMS blogs, social
posts/accounts, schedules). No engagement numbers are invented; per-post and
per-account metrics come from the platform APIs only.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, Path
from pydantic import BaseModel

from fillip_content.container import Runtime
from fillip_content.schemas.analytics import (
    AccountMetrics,
    PerformanceSummary,
    PostMetrics,
)
from fillip_content.services.analytics_service import AnalyticsService

from .deps import get_runtime

router = APIRouter(tags=["analytics"])

log = logging.getLogger(__name__)

_BLOG_STATUSES = ("draft", "publishing", "published", "failed")
# One slow upstream CMS call must not hang the whole dashboard overview. The
# live CMS calls run concurrently, so the overview is bounded by this timeout.
_OVERVIEW_STATUS_TIMEOUT_SECONDS = 12.0


class SummaryRequest(BaseModel):
    include_insights: bool = False


def _get_svc(runtime: Runtime) -> AnalyticsService:
    return runtime.analytics_service


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: Any) -> str:
    parsed = _parse_dt(value)
    return parsed.isoformat() if parsed else ""


async def _all_blogs(
    runtime: Runtime, status: str
) -> tuple[int, list[Any]]:
    items: list[Any] = []
    total = 0
    offset = 0
    while offset < 1000:
        page = await runtime.blog_service.list_blogs(
            status=status, limit=100, offset=offset
        )
        total = page.total
        items.extend(page.items)
        offset += 100
        if offset >= total or not page.items:
            break
    return total, items


async def _fetch_status_blogs(
    runtime: Runtime, status: str
) -> tuple[int, list[Any]]:
    """Load one status bucket, degrading gracefully on upstream failures."""
    timeout: float | None = None
    if runtime.settings.cms_mode == "live":
        timeout = min(
            float(runtime.settings.fillip_cms_timeout_seconds),
            _OVERVIEW_STATUS_TIMEOUT_SECONDS,
        )
    try:
        if timeout is not None:
            return await asyncio.wait_for(
                _all_blogs(runtime, status), timeout=timeout
            )
        return await _all_blogs(runtime, status)
    except Exception as exc:  # noqa: BLE001 - overview stays usable
        log.warning("Overview could not load %s blogs: %s", status, exc)
        return 0, []


@router.get("/overview", summary="Dashboard overview from real stored records")
async def overview(runtime: Runtime = Depends(get_runtime)) -> dict[str, Any]:
    """Aggregate real blog, schedule, social account/post activity."""
    now = datetime.now(timezone.utc)

    # ---------------------------------------------------------------- blogs
    blog_counts: dict[str, int] = {status: 0 for status in _BLOG_STATUSES}
    blog_summaries: list[Any] = []
    # The live CMS only distinguishes published and drafts; asking it for
    # `publishing`/`failed` returns the unfiltered list and double-counts.
    statuses = (
        ("draft", "published")
        if runtime.settings.cms_mode == "live"
        else _BLOG_STATUSES
    )
    status_results = await asyncio.gather(
        *(_fetch_status_blogs(runtime, status) for status in statuses)
    )
    for status, (total, items) in zip(statuses, status_results):
        blog_counts[status] = total
        blog_summaries.extend(items)
    blog_total = sum(blog_counts.values())
    category_counts: dict[str, int] = {}
    for summary in blog_summaries:
        key = (getattr(summary, "category", "") or "Uncategorized").strip()
        category_counts[key] = category_counts.get(key, 0) + 1
    categories = [
        {"category": key, "count": count}
        for key, count in sorted(category_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    recent_blogs = list(blog_summaries)
    recent_blogs.sort(
        key=lambda b: _parse_dt(b.updated_at or b.published_at or b.created_at)
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    recent_blogs = recent_blogs[:12]

    # --------------------------------------------------------------- social
    accounts = await runtime.social_service.list_accounts()
    posts = await runtime.social_service.list_posts(limit=1000)
    post_status_counts: dict[str, int] = {}
    for post in posts.items:
        post_status_counts[post.status] = post_status_counts.get(post.status, 0) + 1
    capabilities = runtime.social_service.platform_capabilities().items
    platform_rows = []
    for capability in capabilities:
        platform = capability.platform
        platform_posts = [p for p in posts.items if p.platform == platform]
        platform_rows.append(
            {
                "platform": platform,
                "label": capability.label,
                "connected_accounts": sum(
                    1 for a in accounts.items if a.platform == platform
                ),
                "published": sum(1 for p in platform_posts if p.status == "published"),
                "scheduled": sum(1 for p in platform_posts if p.status == "scheduled"),
                "failed": sum(1 for p in platform_posts if p.status == "failed"),
                "cancelled": sum(1 for p in platform_posts if p.status == "cancelled"),
                "draft": sum(1 for p in platform_posts if p.status == "draft"),
                "total": len(platform_posts),
            }
        )

    # ------------------------------------------------------------ schedules
    schedules = await runtime.blog_schedule_service.list_schedules(limit=500)
    schedule_status_counts: dict[str, int] = {}
    for item in schedules.items:
        schedule_status_counts[item.status] = (
            schedule_status_counts.get(item.status, 0) + 1
        )

    # ------------------------------------------------------------- upcoming
    upcoming: list[dict[str, Any]] = []
    for item in schedules.items:
        if item.status == "scheduled":
            upcoming.append(
                {
                    "kind": "blog",
                    "id": item.id,
                    "schedule_id": item.id,
                    "blog_id": item.blog_id,
                    "platform": "blog",
                    "title": item.blog_title or item.blog_id,
                    "status": item.status,
                    "scheduled_at": _iso(item.scheduled_at),
                    "timezone": item.timezone,
                    "error": item.last_error,
                    "attempts": item.attempts,
                }
            )
    for post in posts.items:
        if post.status == "scheduled":
            upcoming.append(
                {
                    "kind": "social",
                    "id": post.id,
                    "post_id": post.id,
                    "platform": post.platform,
                    "title": post.title or post.caption or "Social post",
                    "status": post.status,
                    "scheduled_at": _iso(post.scheduled_at),
                    "timezone": runtime.settings.scheduler_timezone,
                    "error": post.error,
                    "attempts": post.attempts,
                }
            )
    upcoming.sort(key=lambda x: x["scheduled_at"] or "9999")
    upcoming = upcoming[:15]

    # ------------------------------------------------------ needs attention
    attention: list[dict[str, Any]] = []
    for item in schedules.items:
        if item.status == "failed":
            attention.append(
                {
                    "kind": "blog_schedule",
                    "id": item.id,
                    "title": item.blog_title or item.blog_id,
                    "platform": "blog",
                    "status": item.status,
                    "error": item.last_error,
                    "timestamp": _iso(item.updated_at or item.scheduled_at),
                    "attempts": item.attempts,
                }
            )
    for post in posts.items:
        if post.status == "failed":
            attention.append(
                {
                    "kind": "social_post",
                    "id": post.id,
                    "title": post.title or post.caption or "Social post",
                    "platform": post.platform,
                    "status": post.status,
                    "error": post.error,
                    "timestamp": _iso(post.updated_at),
                    "attempts": post.attempts,
                }
            )
    attention.sort(key=lambda x: x["timestamp"] or "", reverse=True)
    attention = attention[:10]

    # ------------------------------------------------------ recent activity
    activity: list[dict[str, Any]] = []
    for blog in recent_blogs:
        moment = _iso(blog.published_at or blog.updated_at or blog.created_at)
        if not moment:
            continue
        action = (
            "Blog published"
            if blog.status == "published"
            else f"Blog {blog.status}"
        )
        activity.append(
            {
                "type": "blog",
                "id": blog.id,
                "action": action,
                "title": blog.title or "Untitled blog",
                "status": blog.status,
                "platform": "blog",
                "timestamp": moment,
                "detail": blog.category or "",
                "simulated": blog.simulated,
            }
        )
    for item in schedules.items[:20]:
        moment = _iso(item.updated_at or item.scheduled_at)
        if not moment:
            continue
        activity.append(
            {
                "type": "blog_schedule",
                "id": item.id,
                "action": f"Blog schedule {item.status}",
                "title": item.blog_title or item.blog_id,
                "status": item.status,
                "platform": "blog",
                "timestamp": moment,
                "detail": item.last_error or item.timezone,
                "simulated": runtime.settings.cms_mode == "mock",
            }
        )
    for post in posts.items[:40]:
        moment = _iso(
            post.published_at or post.updated_at or post.scheduled_at or post.created_at
        )
        if not moment:
            continue
        activity.append(
            {
                "type": "social",
                "id": post.id,
                "action": f"Social post {post.status}",
                "title": post.title or post.caption or "Social post",
                "status": post.status,
                "platform": post.platform,
                "timestamp": moment,
                "detail": post.error or "",
                "simulated": post.simulated or runtime.settings.social_mode == "mock",
            }
        )
    activity.sort(key=lambda x: x["timestamp"], reverse=True)
    activity = activity[:20]

    # --------------------------------------------------------------- trends
    published_days: list[dict[str, Any]] = []
    upcoming_days: list[dict[str, Any]] = []
    today = now.date()
    for offset in range(-13, 1):
        day = today + timedelta(days=offset)
        blogs_count = sum(
            1
            for blog in blog_summaries
            if blog.status == "published"
            and blog.published_at
            and _parse_dt(blog.published_at) is not None
            and _parse_dt(blog.published_at).date() == day
        )
        social_count = sum(
            1
            for post in posts.items
            if post.status == "published"
            and post.published_at
            and _parse_dt(post.published_at)
            and _parse_dt(post.published_at).date() == day
        )
        published_days.append(
            {
                "date": day.isoformat(),
                "blogs": blogs_count,
                "social": social_count,
                "total": blogs_count + social_count,
            }
        )
    for offset in range(0, 14):
        day = today + timedelta(days=offset)
        blogs_count = sum(
            1
            for item in schedules.items
            if item.status == "scheduled"
            and _parse_dt(item.scheduled_at) is not None
            and _parse_dt(item.scheduled_at).date() == day
        )
        social_count = sum(
            1
            for post in posts.items
            if post.status == "scheduled"
            and post.scheduled_at
            and _parse_dt(post.scheduled_at) is not None
            and _parse_dt(post.scheduled_at).date() == day
        )
        upcoming_days.append(
            {
                "date": day.isoformat(),
                "blogs": blogs_count,
                "social": social_count,
                "total": blogs_count + social_count,
            }
        )

    return {
        "generated_at": now.isoformat(),
        "modes": {
            "cms": runtime.settings.cms_mode,
            "social": runtime.settings.social_mode,
            "ai_provider": runtime.settings.ai_provider,
            "simulated": runtime.settings.cms_mode == "mock",
        },
        "blogs": {
            "total": blog_total,
            "draft": blog_counts.get("draft", 0),
            "published": blog_counts.get("published", 0),
            "publishing": blog_counts.get("publishing", 0),
            "failed": blog_counts.get("failed", 0),
            "categories": categories,
        },
        "social": {
            "accounts_total": accounts.total,
            "posts_total": posts.total,
            "published": post_status_counts.get("published", 0),
            "scheduled": post_status_counts.get("scheduled", 0),
            "failed": post_status_counts.get("failed", 0),
            "cancelled": post_status_counts.get("cancelled", 0),
            "draft": post_status_counts.get("draft", 0),
            "publishing": post_status_counts.get("publishing", 0),
            "platforms": platform_rows,
            "warnings": accounts.warnings,
        },
        "schedules": {
            "total": schedules.total,
            "scheduled": schedule_status_counts.get("scheduled", 0),
            "published": schedule_status_counts.get("published", 0),
            "failed": schedule_status_counts.get("failed", 0),
            "cancelled": schedule_status_counts.get("cancelled", 0),
            "publishing": schedule_status_counts.get("publishing", 0),
        },
        "upcoming": upcoming,
        "attention": attention,
        "recent_activity": activity,
        "trends": {
            "basis": "Counts of stored publication records only; no values are invented.",
            "published_by_day": published_days,
            "upcoming_by_day": upcoming_days,
        },
        "metrics_note": (
            "Engagement metrics (views, likes, comments) are fetched only from "
            "platform APIs via per-post/account metrics and may be unavailable for "
            "some platforms; nothing is estimated."
        ),
    }


@router.post("/post/{post_id}", response_model=PostMetrics, summary="Get post metrics")
async def post_metrics(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Post ID"),
) -> PostMetrics:
    """Get real platform metrics for a specific published post."""
    return await _get_svc(runtime).get_post_metrics(post_id=post_id)


@router.post("/account/{account_id}", response_model=AccountMetrics, summary="Get account metrics")
async def account_metrics(
    runtime: Runtime = Depends(get_runtime),
    account_id: str = Path(..., description="Account ID"),
) -> AccountMetrics:
    """Get real platform metrics for a specific social account."""
    return await _get_svc(runtime).get_account_metrics(account_id=account_id)


@router.post("/summary/{post_id}", response_model=PerformanceSummary, summary="Get performance summary")
async def performance_summary(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Post ID"),
    payload: SummaryRequest | None = Body(default=None),
) -> PerformanceSummary:
    """Get real metrics summary with optional AI insights from those metrics."""
    include_insights = payload.include_insights if payload is not None else False
    return await _get_svc(runtime).summarise_post_performance(
        post_id=post_id, include_insights=include_insights
    )
