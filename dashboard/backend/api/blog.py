"""Blog management REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Path, Query
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.schemas.blog import (
    Blog,
    BlogInput,
    BlogList,
    BlogOutline,
    BlogPatch,
    BlogStatus,
    BlogSummary,
    DeleteResult,
    GeneratedBlog,
    PublishResult,
)
from fillip_content.schemas.common import MediaAsset
from fillip_content.services.blog_service import BlogService

from .deps import get_runtime

router = APIRouter(tags=["blogs"])


class PublishBlogRequest(BaseModel):
    published: bool = True


class OutlineRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    primary_keyword: str = Field(default="", max_length=200)
    secondary_keywords: list[str] = Field(default_factory=list)
    category: str = Field(default="", max_length=120)
    target_word_count: int = Field(default=1200, ge=300, le=5000)


class GenerateBlogRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=1000)
    audience: str = Field(default="", max_length=200)
    tone: str = Field(default="", max_length=80)
    category: str = Field(default="", max_length=120)
    generate_image: bool = False
    target_word_count: int = Field(default=1200, ge=300, le=5000)
    language: str | None = None
    idempotency_key: str | None = None


class GenerateImageRequest(BaseModel):
    title: str = ""
    category: str = ""
    focus_keyword: str = ""
    alt_text: str = ""


def _get_svc(runtime: Runtime) -> BlogService:
    return runtime.blog_service


@router.get("", response_model=BlogList, summary="List/search blogs with filters")
async def list_blogs(
    runtime: Runtime = Depends(get_runtime),
    status: BlogStatus | None = Query(default=None, description="Filter by status"),
    category: str | None = Query(default=None, description="Filter by category"),
    q: str | None = Query(default=None, max_length=200, description="Search title/slug/category"),
    limit: int = Query(default=20, ge=1, le=200, description="Max items"),
    offset: int = Query(default=0, ge=0, description="Offset for pagination"),
) -> BlogList:
    """List blogs from the CMS. Search is filtered server-side without fabrication."""
    svc = _get_svc(runtime)
    term = (q or "").strip().lower()
    if not term:
        return await svc.list_blogs(
            status=status, category=category, limit=limit, offset=offset
        )

    collected: list[BlogSummary] = []
    total = 0
    page_offset = 0
    page_size = 100
    while page_offset < 2000:
        page = await svc.list_blogs(
            status=status,
            category=category,
            limit=page_size,
            offset=page_offset,
        )
        total = page.total
        collected.extend(page.items)
        page_offset += page_size
        if page_offset >= total or not page.items:
            break
    filtered = [
        item
        for item in collected
        if term in (item.title or "").lower()
        or term in (item.slug or "").lower()
        or term in (item.category or "").lower()
        or term in (item.id or "").lower()
    ]
    window = filtered[offset : offset + limit]
    return BlogList(items=window, total=len(filtered), limit=limit, offset=offset)


@router.post("", status_code=201, response_model=Blog, summary="Create a new blog draft")
async def create_blog(
    runtime: Runtime = Depends(get_runtime),
    blog: BlogInput = Body(...),
) -> Blog:
    """Create a new blog draft (never publishes)."""
    svc = _get_svc(runtime)
    return await svc.save_draft(blog)


@router.post("/generate", response_model=GeneratedBlog, summary="Generate an AI blog draft")
async def generate_blog(
    runtime: Runtime = Depends(get_runtime),
    payload: GenerateBlogRequest = Body(...),
) -> GeneratedBlog:
    """Run research -> SEO -> outline -> article -> metadata -> optional image -> draft.

    Generation always saves a draft; publishing requires a separate explicit
    Publish action. No provider fallback is attempted.
    """
    svc = _get_svc(runtime)
    return await svc.generate_blog(
        topic=payload.topic,
        description=payload.description,
        audience=payload.audience,
        tone=payload.tone,
        category=payload.category,
        publish=False,
        generate_image=payload.generate_image,
        target_word_count=payload.target_word_count,
        language=payload.language,
        idempotency_key=payload.idempotency_key,
    )


@router.post("/outline", response_model=BlogOutline, summary="Generate a blog outline using AI")
async def generate_outline(
    runtime: Runtime = Depends(get_runtime),
    payload: OutlineRequest = Body(...),
) -> BlogOutline:
    """Generate an SEO blog outline using the configured AI provider."""
    svc = _get_svc(runtime)
    keywords = BlogService.keyword_hint(
        payload.topic, payload.primary_keyword, payload.secondary_keywords
    )
    return await svc.generate_outline(
        topic=payload.topic,
        keywords=keywords,
        category=payload.category,
        target_word_count=payload.target_word_count,
    )


@router.get("/{blog_id}", response_model=Blog, summary="Get a blog by ID (full content)")
async def get_blog(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="Blog ID"),
) -> Blog:
    """Get a specific blog by ID, including body and SEO fields."""
    svc = _get_svc(runtime)
    return await svc.get_blog(blog_id)


@router.patch("/{blog_id}", response_model=Blog, summary="Update a blog (status changes only via publish)")
async def update_blog(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="Blog ID"),
    patch: BlogPatch = Body(...),
) -> Blog:
    """Update a blog. Status changes only happen through publish_blog."""
    svc = _get_svc(runtime)
    return await svc.update_blog(blog_id, patch)


@router.post("/{blog_id}/publish", response_model=PublishResult, summary="Publish or unpublish a blog")
async def publish_blog(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="Blog ID"),
    payload: PublishBlogRequest | None = Body(default=None),
) -> PublishResult:
    """Publish or unpublish a blog (explicit action)."""
    svc = _get_svc(runtime)
    published = payload.published if payload is not None else True
    return await svc.publish_blog(blog_id, published=published)


@router.post("/{blog_id}/image", summary="Generate and attach a featured image")
async def generate_blog_image(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="Blog ID"),
    payload: GenerateImageRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Generate a featured image for an existing blog and attach it."""
    svc = _get_svc(runtime)
    blog = await svc.get_blog(blog_id)
    options = payload or GenerateImageRequest()
    title = options.title.strip() or blog.title
    category = options.category.strip() or blog.category
    focus_keyword = options.focus_keyword.strip() or blog.focus_keyword
    asset: MediaAsset | None = await runtime.media_service.generate_and_upload(
        title=title,
        category=category,
        focus_keyword=focus_keyword,
        alt_text=options.alt_text.strip() or blog.alt_text,
        required=True,
    )
    if asset is None:  # pragma: no cover - required=True raises instead
        raise RuntimeError("Image generation returned no asset.")
    updated = await svc.update_blog(
        blog_id,
        BlogPatch(
            featured_image=asset.url,
            alt_text=asset.alt_text or blog.alt_text,
            og_image=asset.url,
        ),
    )
    return {"asset": asset, "blog": updated}


@router.delete("/{blog_id}", response_model=DeleteResult, summary="Delete a blog (requires confirmation)")
async def delete_blog(
    runtime: Runtime = Depends(get_runtime),
    blog_id: str = Path(..., description="Blog ID"),
    confirm: bool = Query(default=False, description="Must be True to delete permanently"),
) -> DeleteResult:
    """Delete a blog permanently. Requires confirm=True."""
    svc = _get_svc(runtime)
    return await svc.delete_blog(blog_id, confirm=confirm)
