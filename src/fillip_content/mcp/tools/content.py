"""Content generation tools (outline and article)."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.blog import ArticleDraft, BlogOutline
from fillip_content.services.blog_service import BlogService


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description="Generate an SEO blog outline (sections, keywords and FAQ) for a topic."
    )
    @guard
    async def generate_blog_outline(
        topic: str,
        primary_keyword: str = "",
        secondary_keywords: list[str] | None = None,
        category: str = "",
        target_word_count: int = 1200,
    ) -> BlogOutline:
        keywords = BlogService.keyword_hint(
            topic, primary_keyword, secondary_keywords
        )
        return await runtime.blog_service.generate_outline(
            topic=topic,
            keywords=keywords,
            category=category,
            target_word_count=target_word_count,
        )

    @server.tool(
        description=(
            "Write a complete Markdown article from an outline (or generate the outline "
            "first). Does not save or publish."
        )
    )
    @guard
    async def generate_blog_content(
        topic: str,
        outline: BlogOutline | None = None,
        primary_keyword: str = "",
        secondary_keywords: list[str] | None = None,
        category: str = "",
        target_word_count: int = 1200,
    ) -> ArticleDraft:
        keywords = BlogService.keyword_hint(
            topic, primary_keyword, secondary_keywords
        )
        resolved_outline = outline
        if resolved_outline is None:
            resolved_outline = await runtime.blog_service.generate_outline(
                topic=topic,
                keywords=keywords,
                category=category,
                target_word_count=target_word_count,
            )
        return await runtime.blog_service.generate_article(
            topic=topic,
            outline=resolved_outline,
            keywords=keywords,
            category=category,
            target_word_count=target_word_count,
        )
