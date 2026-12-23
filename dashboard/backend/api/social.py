"""Social media REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Body, Depends, Path, Query
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountList,
    SocialConnectionStart,
    SocialDiagnostic,
    SocialPlatform,
    SocialPlatformList,
    SocialPost,
    SocialPostDraft,
    SocialPostList,
    SocialPostPreview,
    SocialPostStatus,
    SocialPublishResult,
)
from fillip_content.services.social_service import SocialService

from .deps import get_runtime

router = APIRouter(tags=["social"])


class ConnectRequest(BaseModel):
    account_type: Literal["person", "page", "channel"] = "person"


class CompleteConnectionRequest(BaseModel):
    code: str = ""
    state: str = Field(min_length=1)
    external_id: str = ""


class GeneratePostRequest(BaseModel):
    platform: SocialPlatform
    topic: str = ""
    account_id: str = ""
    source_blog_id: str = ""
    tone: str = Field(default="professional", max_length=80)
    language: str = ""


class PreviewRequest(BaseModel):
    draft: SocialPostDraft


class PublishPostRequest(BaseModel):
    draft: SocialPostDraft
    idempotency_key: str = ""


class ReschedulePostRequest(BaseModel):
    scheduled_at: datetime | str
    timezone: str = ""


def _get_svc(runtime: Runtime) -> SocialService:
    return runtime.social_service


@router.get("", response_model=SocialAccountList, summary="List connected social accounts")
@router.get("/accounts", response_model=SocialAccountList, include_in_schema=False)
async def list_accounts(
    runtime: Runtime = Depends(get_runtime),
    platform: SocialPlatform | None = Query(default=None, description="Filter by platform"),
    refresh: bool = Query(default=False, description="Refresh accounts"),
) -> SocialAccountList:
    """List connected social accounts with mode and warnings."""
    svc = _get_svc(runtime)
    return await svc.list_accounts(platform=platform, refresh=refresh)


@router.get("/capabilities", response_model=SocialPlatformList, summary="Get platform capabilities")
async def capabilities(runtime: Runtime = Depends(get_runtime)) -> SocialPlatformList:
    """Return supported platforms and their content capabilities/limits."""
    return _get_svc(runtime).platform_capabilities()


@router.get("/diagnostic", response_model=SocialDiagnostic, summary="Get social diagnostic info")
async def diagnostic(runtime: Runtime = Depends(get_runtime)) -> SocialDiagnostic:
    """Get safe diagnostic info about social configuration (no secrets)."""
    return _get_svc(runtime).diagnostic()


@router.get("/status", summary="Combined social status for dashboard")
async def social_status(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Return mode, accounts, capabilities and safe diagnostics in one call."""
    svc = _get_svc(runtime)
    accounts = await svc.list_accounts()
    return {
        "mode": accounts.mode,
        "accounts": accounts,
        "capabilities": svc.platform_capabilities(),
        "diagnostic": svc.diagnostic(),
        "warnings": accounts.warnings,
    }


@router.get("/posts", response_model=SocialPostList, summary="List social post history/failures")
@router.get("/history", response_model=SocialPostList, include_in_schema=False)
async def list_posts(
    runtime: Runtime = Depends(get_runtime),
    platform: SocialPlatform | None = Query(default=None, description="Filter by platform"),
    status: SocialPostStatus | None = Query(default=None, description="Filter by status"),
    limit: int = Query(default=100, ge=1, le=1000, description="Max items"),
) -> SocialPostList:
    """List stored social posts (published, scheduled, failed, cancelled)."""
    svc = _get_svc(runtime)
    return await svc.list_posts(platform=platform, limit=limit, status=status)


@router.get("/failures", response_model=SocialPostList, summary="List failed social posts")
async def list_failed_posts(
    runtime: Runtime = Depends(get_runtime),
    platform: SocialPlatform | None = Query(default=None, description="Filter by platform"),
    limit: int = Query(default=100, ge=1, le=1000, description="Max items"),
) -> SocialPostList:
    """List only failed social posts awaiting retry."""
    svc = _get_svc(runtime)
    return await svc.list_posts(platform=platform, limit=limit, status="failed")


@router.post("/generate", response_model=SocialPostDraft, summary="Generate AI social content")
async def generate_post(
    runtime: Runtime = Depends(get_runtime),
    payload: GeneratePostRequest = Body(...),
) -> SocialPostDraft:
    """Generate platform-specific social copy with the configured AI provider."""
    svc = _get_svc(runtime)
    return await svc.generate_post(
        platform=payload.platform,
        topic=payload.topic,
        account_id=payload.account_id,
        source_blog_id=payload.source_blog_id,
        tone=payload.tone,
        language=payload.language,
    )


@router.post("/preview", response_model=SocialPostPreview, summary="Preview social post")
async def preview_post(
    runtime: Runtime = Depends(get_runtime),
    payload: PreviewRequest = Body(...),
) -> SocialPostPreview:
    """Deterministically preview a social post and check platform limits."""
    svc = _get_svc(runtime)
    return svc.preview(payload.draft)


@router.post("/connect/{platform}", response_model=SocialConnectionStart, summary="Start social connection")
async def start_connection(
    runtime: Runtime = Depends(get_runtime),
    platform: SocialPlatform = Path(..., description="Social platform"),
    payload: ConnectRequest | None = Body(default=None),
) -> SocialConnectionStart:
    """Start an OAuth connection for a social platform."""
    svc = _get_svc(runtime)
    account_type = payload.account_type if payload is not None else "person"
    return await svc.start_connection(platform=platform, account_type=account_type)


@router.post("/complete/{platform}", response_model=SocialAccount, summary="Complete social connection")
async def complete_connection(
    runtime: Runtime = Depends(get_runtime),
    platform: SocialPlatform = Path(..., description="Social platform"),
    payload: CompleteConnectionRequest = Body(...),
) -> SocialAccount:
    """Complete an OAuth connection for a social platform."""
    svc = _get_svc(runtime)
    return await svc.complete_connection(
        platform=platform,
        code=payload.code,
        state=payload.state,
        external_id=payload.external_id,
    )


@router.post("/disconnect/{account_id}", response_model=SocialAccount, summary="Disconnect social account")
async def disconnect_account(
    runtime: Runtime = Depends(get_runtime),
    account_id: str = Path(..., description="Account ID"),
) -> SocialAccount:
    """Disconnect a social account."""
    svc = _get_svc(runtime)
    return await svc.disconnect(account_id=account_id)


@router.post("/publish/{account_id}", response_model=SocialPublishResult, include_in_schema=False)
@router.post("/{account_id}/publish", response_model=SocialPublishResult, summary="Publish or schedule social post")
async def publish_post(
    runtime: Runtime = Depends(get_runtime),
    account_id: str = Path(..., description="Account ID"),
    payload: PublishPostRequest = Body(...),
) -> SocialPublishResult:
    """Publish a social post immediately, or schedule it when scheduled_at is future."""
    svc = _get_svc(runtime)
    draft = payload.draft.model_copy(update={"account_id": account_id})
    return await svc.publish(draft, idempotency_key=payload.idempotency_key)


@router.get("/posts/{post_id}", response_model=SocialPost, summary="Get a social post")
async def get_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Post ID"),
) -> SocialPost:
    return await _get_svc(runtime).get_post(post_id)


@router.post("/posts/{post_id}/retry", response_model=SocialPost, summary="Retry a failed social post")
async def retry_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Failed post ID"),
) -> SocialPost:
    """Retry publishing a failed social post immediately."""
    return await _get_svc(runtime).retry_failed_post(post_id)


@router.post("/posts/{post_id}/cancel", response_model=SocialPost, summary="Cancel a scheduled social post")
async def cancel_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Scheduled post ID"),
) -> SocialPost:
    return await _get_svc(runtime).cancel_scheduled_post(post_id)


@router.post("/posts/{post_id}/reschedule", response_model=SocialPost, summary="Reschedule a scheduled social post")
async def reschedule_post(
    runtime: Runtime = Depends(get_runtime),
    post_id: str = Path(..., description="Scheduled post ID"),
    payload: ReschedulePostRequest = Body(...),
) -> SocialPost:
    return await _get_svc(runtime).reschedule_scheduled_post(
        post_id, payload.scheduled_at, timezone_name=payload.timezone
    )
