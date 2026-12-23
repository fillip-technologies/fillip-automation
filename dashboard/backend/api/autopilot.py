"""AI Autopilot REST endpoints for the Fillip Dashboard.

These endpoints only orchestrate the existing blog, research, SEO, image,
validation, CMS and scheduling services; no new scheduler or MCP server.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Path, Query
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.schemas.automation import ProcessDueResult
from fillip_content.schemas.autopilot import (
    AutopilotCampaignInput,
    AutopilotCampaignList,
    AutopilotCampaignStatus,
    AutopilotCampaignView,
    AutopilotRun,
    AutopilotRunList,
    AutopilotStatus,
)
from fillip_content.services.autopilot_service import AutopilotService

from .deps import get_runtime

router = APIRouter(tags=["autopilot"])


class StartRunRequest(BaseModel):
    idempotency_key: str = Field(default="", max_length=200)


class ProcessDueRequest(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)


def _svc(runtime: Runtime) -> AutopilotService:
    return runtime.autopilot_service


@router.get("/status", response_model=AutopilotStatus, summary="Autopilot setup status")
async def autopilot_status(runtime: Runtime = Depends(get_runtime)) -> AutopilotStatus:
    """Report whether publishing is simulated and whether images are configured."""
    return _svc(runtime).status()


@router.post(
    "/runs",
    response_model=AutopilotRun,
    summary="Start the one-click AI blog publication",
)
async def start_run(
    runtime: Runtime = Depends(get_runtime),
    payload: StartRunRequest | None = Body(default=None),
) -> AutopilotRun:
    """Start a one-click autonomous publish run (idempotent per key)."""
    key = payload.idempotency_key if payload is not None else ""
    svc = _svc(runtime)
    run = await svc.start_one_click(idempotency_key=key)
    return await svc.get_run(run.id)


@router.get("/runs", response_model=AutopilotRunList, summary="List one-click runs")
async def list_runs(
    runtime: Runtime = Depends(get_runtime),
    limit: int = Query(default=20, ge=1, le=100),
) -> AutopilotRunList:
    return await _svc(runtime).list_runs(limit=limit)


@router.get("/runs/{run_id}", response_model=AutopilotRun, summary="Get a one-click run")
async def get_run(
    runtime: Runtime = Depends(get_runtime),
    run_id: str = Path(..., description="Autopilot run ID"),
) -> AutopilotRun:
    return await _svc(runtime).get_run(run_id)


@router.post(
    "/runs/{run_id}/retry",
    response_model=AutopilotRun,
    summary="Safely retry a failed one-click run",
)
async def retry_run(
    runtime: Runtime = Depends(get_runtime),
    run_id: str = Path(..., description="Failed Autopilot run ID"),
) -> AutopilotRun:
    return await _svc(runtime).retry_run(run_id)


@router.post(
    "/campaigns",
    response_model=AutopilotCampaignView,
    summary="Create an AI content campaign",
)
async def create_campaign(
    runtime: Runtime = Depends(get_runtime),
    payload: AutopilotCampaignInput = Body(...),
) -> AutopilotCampaignView:
    """Plan fresh topics, build the posting schedule and queue content creation."""
    return await _svc(runtime).create_campaign(payload)


@router.get(
    "/campaigns",
    response_model=AutopilotCampaignList,
    summary="List AI content campaigns",
)
async def list_campaigns(
    runtime: Runtime = Depends(get_runtime),
    status: AutopilotCampaignStatus | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
) -> AutopilotCampaignList:
    return await _svc(runtime).list_campaigns(status=status, limit=limit)


@router.get(
    "/campaigns/{campaign_id}",
    response_model=AutopilotCampaignView,
    summary="Get an AI content campaign",
)
async def get_campaign(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).get_campaign_view(campaign_id)


@router.post(
    "/campaigns/{campaign_id}/pause",
    response_model=AutopilotCampaignView,
    summary="Pause a campaign without deleting content",
)
async def pause_campaign(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).pause_campaign(campaign_id)


@router.post(
    "/campaigns/{campaign_id}/resume",
    response_model=AutopilotCampaignView,
    summary="Resume a paused campaign",
)
async def resume_campaign(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).resume_campaign(campaign_id)


@router.post(
    "/campaigns/{campaign_id}/cancel",
    response_model=AutopilotCampaignView,
    summary="Cancel a campaign without deleting content",
)
async def cancel_campaign(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).cancel_campaign(campaign_id)


@router.post(
    "/campaigns/{campaign_id}/retry-failed",
    response_model=AutopilotCampaignView,
    summary="Retry all failed campaign posts",
)
async def retry_failed_posts(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).retry_failed_posts(campaign_id)


@router.post(
    "/campaigns/{campaign_id}/posts/{post_id}/retry",
    response_model=AutopilotCampaignView,
    summary="Retry one failed campaign post",
)
async def retry_failed_post(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
    post_id: str = Path(..., description="Campaign post ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).retry_failed_post(campaign_id, post_id)


@router.post(
    "/campaigns/{campaign_id}/posts/{post_id}/approve",
    response_model=AutopilotCampaignView,
    summary="Approve a review-first draft for publication",
)
async def approve_post(
    runtime: Runtime = Depends(get_runtime),
    campaign_id: str = Path(..., description="Campaign ID"),
    post_id: str = Path(..., description="Campaign post ID"),
) -> AutopilotCampaignView:
    return await _svc(runtime).approve_campaign_post(campaign_id, post_id)


@router.post(
    "/process-due",
    response_model=ProcessDueResult,
    summary="Process due Autopilot and scheduled blog work",
)
async def process_due(
    runtime: Runtime = Depends(get_runtime),
    payload: ProcessDueRequest | None = Body(default=None),
) -> ProcessDueResult:
    """Run due work through the existing AutomationService scheduler path."""
    limit = payload.limit if payload is not None else 25
    return await runtime.automation_service.process_due(limit=limit)
