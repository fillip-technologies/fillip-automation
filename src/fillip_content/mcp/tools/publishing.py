"""Validation, blog management, publishing and full workflow tools."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.blog import (
    Blog,
    BlogInput,
    BlogList,
    BlogPatch,
    BlogStatus,
    DeleteResult,
    GeneratedBlog,
    PublishResult,
)
from fillip_content.schemas.common import ValidationReport


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "Validate blog content. strict=true checks publish readiness (SEO fields and "
            "minimum depth). ai_review adds optional Claude editorial notes."
        )
    )
    @guard
    async def validate_blog_content(
        blog: BlogInput, strict: bool = True, ai_review: bool = False
    ) -> ValidationReport:
        report = runtime.validation_service.validate(blog, strict=strict)
        if ai_review:
            review = await runtime.validation_service.editorial_review(blog)
            notes = [f"Editorial issue: {item}" for item in review.issues]
            notes += [f"Editorial suggestion: {item}" for item in review.suggestions]
            report = report.model_copy(
                update={"warnings": report.warnings + notes}
            )
        return report

    @server.tool(
        description=(
            "Create a new blog draft in the CMS. Never publishes: new posts always "
            "default to published=false. Content should be HTML (set "
            "content_format='html'); Markdown is converted to HTML for the live CMS."
        )
    )
    @guard
    async def create_blog(
        blog: BlogInput, idempotency_key: str = ""
    ) -> Blog:
        return await runtime.blog_service.create_blog(
            blog, idempotency_key=idempotency_key or None
        )

    @server.tool(
        description="Save a new blog draft in the CMS (alias of create_blog). Never publishes."
    )
    @guard
    async def save_blog_draft(
        blog: BlogInput, idempotency_key: str = ""
    ) -> Blog:
        return await runtime.blog_service.save_draft(
            blog, idempotency_key=idempotency_key or None
        )

    @server.tool(
        description=(
            "Retrieve a blog. In mock mode use the CMS ID; in live CMS mode use the "
            "slug (the REST API is slug-addressed)."
        )
    )
    @guard
    async def get_blog(blog_id: str) -> Blog:
        return await runtime.blog_service.get_blog(blog_id)

    @server.tool(
        description=(
            "List blogs with pagination, optionally filtered by status, published "
            "state or category. Live CMS pagination uses page/limit."
        )
    )
    @guard
    async def list_blogs(
        status: BlogStatus | None = None,
        category: str = "",
        limit: int = 20,
        offset: int = 0,
        page: int = 1,
        published: bool | None = None,
    ) -> BlogList:
        if published is not None:
            status = "published" if published else "draft"
        if page > 1:
            offset = max(offset, (page - 1) * max(1, limit))
        return await runtime.blog_service.list_blogs(
            status=status,
            category=category or None,
            limit=limit,
            offset=offset,
        )

    @server.tool(
        description=(
            "Update fields of an existing blog. Status changes only happen through "
            "publish_blog."
        )
    )
    @guard
    async def update_blog(blog_id: str, patch: BlogPatch) -> Blog:
        return await runtime.blog_service.update_blog(blog_id, patch)

    @server.tool(
        description=(
            "Publish or unpublish a blog. Publishing must be explicitly requested by "
            "the user; duplicate publication is prevented. Set published=false to "
            "unpublish. Use the slug as blog_id in live CMS mode."
        )
    )
    @guard
    async def publish_blog(blog_id: str, published: bool = True) -> PublishResult:
        return await runtime.blog_service.publish_blog(blog_id, published=published)

    @server.tool(
        description=(
            "Permanently delete a blog. Deletion has no undo, so confirm must be "
            "true and the user must have explicitly confirmed. Never call this in "
            "automated flows without user confirmation."
        )
    )
    @guard
    async def delete_blog(blog_id: str, confirm: bool = False) -> DeleteResult:
        return await runtime.blog_service.delete_blog(blog_id, confirm=confirm)

    @server.tool(
        description=(
            "Run the complete workflow: research → SEO keywords → outline → article → SEO "
            "metadata → featured image → validate → save draft (or publish when publish=true)."
        )
    )
    @guard
    async def generate_blog(
        topic: str,
        category: str = "",
        publish: bool = False,
        generate_image: bool = True,
        target_word_count: int = 1200,
        idempotency_key: str = "",
    ) -> GeneratedBlog:
        return await runtime.blog_service.generate_blog(
            topic=topic,
            category=category,
            publish=publish,
            generate_image=generate_image,
            target_word_count=target_word_count,
            idempotency_key=idempotency_key or None,
        )
