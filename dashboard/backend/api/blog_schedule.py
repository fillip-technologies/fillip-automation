"""Blog scheduling REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, Depends, Path, Query
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.schemas.blog_schedule import (
    BlogSchedule,
    BlogScheduleList,
    BlogScheduleStatus,
    ProcessDueBlogSchedulesResult,
)
from fillip_content.services.blog_schedule_service import BlogScheduleService

from .deps import get_runtime

router = APIRouter(tags=["blogs"])


class ScheduleBlogRequest(BaseModel):
    blog_id: str = Field(min_length=1)
    scheduled_at: datetime | str
    timezone: str = ""
    idempotency_key: str = ""


class RescheduleBlogRequest(BaseModel):
    scheduled_at: datetime | str
    timezone: str = ""


class RetryBlogScheduleRequest(BaseModel):
    run_now: bool = True


class ProcessDueBlogsRequest(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)


def _get_svc(runtime: Runtime) -> BlogScheduleService:
    return runtime.blog_schedule_service


@router.post("", response_model=BlogSchedule, summary="Schedule a draft blog for publication")
async def schedule_blog(
    runtime: Runtime = Depends(get_runtime),
    payload: ScheduleBlogRequest = Body(...),
) -> BlogSchedule:
    """Schedule an existing draft blog for automatic publication."""
    svc = _get_svc(runtime)
    return await svc.schedule_blog(
        blog_id=payload.blog_id,
        scheduled_at=payload.scheduled_at,
        timezone_name=payload.timezone,
        idempotency_key=payload.idempotency_key,
    )


@router.get("", response_model=BlogScheduleList, summary="List scheduled blogs")
async def list_scheduled_blogs(
    runtime: Runtime = Depends(get_runtime),
    status: BlogScheduleStatus | None = Query(default=None, description="Filter by status"),
    blog_id: str = Query(default="", description="Filter by blog ID"),
    limit: int = Query(default=100, ge=1, le=500, description="Max items"),
) -> BlogScheduleList:
    """List scheduled blog publications with status, attempts, error and time."""
    svc = _get_svc(runtime)
    return await svc.list_schedules(status=status, blog_id=blog_id, limit=limit)


@router.post("/process-due", response_model=ProcessDueBlogSchedulesResult, summary="Process due blog schedules manually")
async def process_due_blogs(
    runtime: Runtime = Depends(get_runtime),
    payload: ProcessDueBlogsRequest | None = Body(default=None),
) -> ProcessDueBlogSchedulesResult:
    """Manually trigger processing of due blog schedules."""
    svc = _get_svc(runtime)
    limit = payload.limit if payload is not None else 25
    return await svc.process_due(limit=limit)


@router.post("/{schedule_id}/cancel", response_model=BlogSchedule, summary="Cancel a scheduled blog")
async def cancel_scheduled_blog(
    runtime: Runtime = Depends(get_runtime),
    schedule_id: str = Path(..., description="Schedule ID to cancel"),
) -> BlogSchedule:
    """Cancel a scheduled blog publication."""
    svc = _get_svc(runtime)
    return await svc.cancel_schedule(schedule_id=schedule_id)


@router.post("/{schedule_id}/reschedule", response_model=BlogSchedule, summary="Reschedule a blog publication")
async def reschedule_blog(
    runtime: Runtime = Depends(get_runtime),
    schedule_id: str = Path(..., description="Schedule ID to reschedule"),
    payload: RescheduleBlogRequest = Body(...),
) -> BlogSchedule:
    """Change the scheduled time of an active or failed blog schedule."""
    svc = _get_svc(runtime)
    return await svc.reschedule_schedule(
        schedule_id,
        payload.scheduled_at,
        timezone_name=payload.timezone,
    )


@router.post("/{schedule_id}/retry", response_model=BlogSchedule, summary="Retry a failed blog schedule")
async def retry_blog_schedule(
    runtime: Runtime = Depends(get_runtime),
    schedule_id: str = Path(..., description="Failed schedule ID"),
    payload: RetryBlogScheduleRequest | None = Body(default=None),
) -> BlogSchedule:
    """Retry a failed blog schedule now (or reset it to scheduled)."""
    svc = _get_svc(runtime)
    run_now = payload.run_now if payload is not None else True
    return await svc.retry_schedule(schedule_id, run_now=run_now)
