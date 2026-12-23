"""AI SEO Optimizer REST endpoints for existing CMS blog posts.

Reuses the existing CMS/BlogService, SeoService and configured AI provider.
Optimization never publishes and never changes an existing post's slug/URL.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Path, Query

from fillip_content.container import Runtime
from fillip_content.schemas.seo_optimizer import (
    OptimizationRecordStatus,
    SeoAuditResult,
    SeoBulkAuditRequest,
    SeoBulkAuditResult,
    SeoBulkOptimizeRequest,
    SeoBulkOptimizeResult,
    SeoOptimizationRecord,
    SeoOptimizationRecordList,
    SeoOptimizationRecordView,
    SeoOptimizerBlogDetail,
    SeoOptimizerBlogList,
    SeoOptimizeRequest,
    SeoSaveRequest,
    SeoSaveResult,
)
from fillip_content.services.seo_optimizer_service import SeoOptimizerService

from .deps import get_runtime

router = APIRouter(tags=["seo-optimizer"])


def _svc(runtime: Runtime) -> SeoOptimizerService:
    return runtime.seo_optimizer_service


@router.get(
    "/blogs",
    response_model=SeoOptimizerBlogList,
    summary="List existing CMS blogs available for SEO optimization",
)
async def list_blogs(
    runtime: Runtime = Depends(get_runtime),
    status: str | None = Query(default=None, pattern="^(draft|published|unpublished)$"),
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> SeoOptimizerBlogList:
    return await _svc(runtime).list_blogs(
        status=status, q=q, limit=limit, offset=offset
    )


@router.post(
    "/blogs/bulk-audit",
    response_model=SeoBulkAuditResult,
    summary="Deterministically audit multiple existing blogs",
)
async def bulk_audit(
    runtime: Runtime = Depends(get_runtime),
    payload: SeoBulkAuditRequest = Body(...),
) -> SeoBulkAuditResult:
    return await _svc(runtime).bulk_audit(payload.blog_ids)


@router.post(
    "/blogs/bulk-optimize",
    response_model=SeoBulkOptimizeResult,
    summary="Queue AI optimization for multiple existing blogs",
)
async def bulk_optimize(
    runtime: Runtime = Depends(get_runtime),
    payload: SeoBulkOptimizeRequest = Body(...),
) -> SeoBulkOptimizeResult:
    return await _svc(runtime).bulk_optimize(
        payload.blog_ids,
        focus_keyword=payload.focus_keyword,
        idempotency_key=payload.idempotency_key,
    )


@router.get(
    "/blogs/{blog_id}",
    response_model=SeoOptimizerBlogDetail,
    summary="Get one existing blog with deterministic audit and optimization history",
)
async def get_blog_detail(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="CMS blog ID"),
) -> SeoOptimizerBlogDetail:
    return await _svc(runtime).get_blog_detail(blog_id)


@router.post(
    "/blogs/{blog_id}/audit",
    response_model=SeoAuditResult,
    summary="Deterministically audit one existing blog",
)
async def audit_blog(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="CMS blog ID"),
) -> SeoAuditResult:
    return await _svc(runtime).audit_blog(blog_id)


@router.post(
    "/blogs/{blog_id}/optimize",
    response_model=SeoOptimizationRecord,
    summary="Start AI SEO optimization for one existing blog",
)
async def optimize_blog(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="CMS blog ID"),
    payload: SeoOptimizeRequest | None = Body(default=None),
) -> SeoOptimizationRecord:
    request = payload or SeoOptimizeRequest()
    return await _svc(runtime).optimize_blog(
        blog_id,
        focus_keyword=request.focus_keyword,
        idempotency_key=request.idempotency_key,
        background=request.background,
    )


@router.get(
    "/records",
    response_model=SeoOptimizationRecordList,
    summary="List persisted SEO optimization history",
)
async def list_records(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Query(default="", max_length=200),
    status: OptimizationRecordStatus | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> SeoOptimizationRecordList:
    records = await _svc(runtime).list_records(
        blog_id=blog_id, status=status, limit=limit
    )
    return SeoOptimizationRecordList(items=records, total=len(records))


@router.post(
    "/records/retry-failed",
    response_model=list[SeoOptimizationRecord],
    summary="Retry all failed SEO optimizations",
)
async def retry_all_failed(
    runtime: Runtime = Depends(get_runtime),
) -> list[SeoOptimizationRecord]:
    return await _svc(runtime).retry_failed(background=True)


@router.get(
    "/records/{record_id}",
    response_model=SeoOptimizationRecordView,
    summary="Get an optimization result with original-vs-optimized comparison",
)
async def get_record(
    runtime: Runtime = Depends(get_runtime),
    record_id: str = Path(..., description="Optimization record ID"),
) -> SeoOptimizationRecordView:
    return await _svc(runtime).get_record_view(record_id)


@router.post(
    "/records/{record_id}/retry",
    response_model=SeoOptimizationRecord,
    summary="Safely retry one failed SEO optimization",
)
async def retry_record(
    runtime: Runtime = Depends(get_runtime),
    record_id: str = Path(..., description="Failed optimization record ID"),
) -> SeoOptimizationRecord:
    return await _svc(runtime).retry_record(record_id, background=True)


@router.post(
    "/records/{record_id}/save",
    response_model=SeoSaveResult,
    summary="Save optimized content as a new draft or explicitly update the original",
)
async def save_record(
    runtime: Runtime = Depends(get_runtime),
    record_id: str = Path(..., description="Completed optimization record ID"),
    payload: SeoSaveRequest = Body(...),
) -> SeoSaveResult:
    return await _svc(runtime).save_record(
        record_id,
        target=payload.target,
        confirm=payload.confirm,
        idempotency_key=payload.idempotency_key,
    )
