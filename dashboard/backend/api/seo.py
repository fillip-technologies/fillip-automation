"""SEO management REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field

from fillip_content.container import Runtime
from fillip_content.schemas.blog import BlogInput
from fillip_content.schemas.seo import (
    KeywordResearch,
    SeoAudit,
    SeoMetadata,
    SeoOptimization,
)
from fillip_content.services.seo_service import SeoService

from .deps import get_runtime

router = APIRouter(tags=["seo"])


class KeywordResearchRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    explicit_primary: str = Field(default="", max_length=200)
    language: str | None = None


class MetadataRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body_markdown: str = Field(min_length=1)
    keywords: KeywordResearch
    category: str = ""
    excerpt: str = ""


class AuditRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body_markdown: str = Field(min_length=1)
    focus_keyword: str = ""
    category: str = ""
    excerpt: str = ""
    secondary_keywords: list[str] = Field(default_factory=list)


class OptimizeRequest(AuditRequest):
    pass


def _get_svc(runtime: Runtime) -> SeoService:
    return runtime.seo_service


@router.get("", summary="Get SEO tool capabilities")
async def seo_capabilities(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Return available SEO tools and the deterministic audit dimensions."""
    return {
        "features": ["keyword research", "metadata generation", "SEO audit", "optimize"],
        "search_intents": ["informational", "commercial", "transactional", "navigational"],
        "meaningful_field_limits": {
            "meta_title_max_chars": 60,
            "meta_description_max_chars": 155,
            "excerpt_max_chars": 200,
            "max_tags": 6,
        },
    }


@router.post("/keywords", response_model=KeywordResearch, summary="Research SEO keywords")
async def research_keywords(
    runtime: Runtime = Depends(get_runtime),
    payload: KeywordResearchRequest = Body(...),
) -> KeywordResearch:
    """Research SEO keywords for a given topic using the configured AI provider."""
    svc = _get_svc(runtime)
    return await svc.research_keywords(
        topic=payload.topic,
        explicit_primary=payload.explicit_primary,
        language=payload.language,
    )


@router.post("/metadata", response_model=SeoMetadata, summary="Generate SEO metadata")
async def generate_metadata(
    runtime: Runtime = Depends(get_runtime),
    payload: MetadataRequest = Body(...),
) -> SeoMetadata:
    """Generate SEO metadata including title, description, slug, and tags."""
    svc = _get_svc(runtime)
    return await svc.generate_metadata(
        title=payload.title,
        body_markdown=payload.body_markdown,
        keywords=payload.keywords,
        category=payload.category,
        excerpt=payload.excerpt,
    )


@router.post("/audit", response_model=SeoAudit, summary="Audit SEO optimization")
async def audit_seo(
    runtime: Runtime = Depends(get_runtime),
    payload: AuditRequest = Body(...),
) -> SeoAudit:
    """Perform deterministic SEO audit and return score with issues."""
    candidate = BlogInput(
        title=payload.title,
        body_markdown=payload.body_markdown,
        category=payload.category,
        excerpt=payload.excerpt,
        focus_keyword=payload.focus_keyword,
        secondary_keywords=payload.secondary_keywords,
    )
    return SeoService.audit(candidate)


@router.post("/optimize", response_model=SeoOptimization, summary="Optimize SEO")
async def optimize_seo(
    runtime: Runtime = Depends(get_runtime),
    payload: OptimizeRequest = Body(...),
) -> SeoOptimization:
    """Generate SEO metadata and perform audit optimization."""
    svc = _get_svc(runtime)
    return await svc.optimize(
        title=payload.title,
        body_markdown=payload.body_markdown,
        focus_keyword=payload.focus_keyword,
        category=payload.category,
        excerpt=payload.excerpt,
        secondary_keywords=payload.secondary_keywords,
    )
