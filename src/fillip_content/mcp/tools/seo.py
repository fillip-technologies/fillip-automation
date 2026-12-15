"""SEO optimisation tool."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.seo import SeoOptimization


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "Generate SEO metadata (meta title/description, slug, tags, OG fields) and "
            "audit an existing article. Does not modify the saved blog."
        )
    )
    @guard
    async def optimize_blog_seo(
        title: str,
        body_markdown: str,
        focus_keyword: str = "",
        category: str = "",
        excerpt: str = "",
        secondary_keywords: list[str] | None = None,
    ) -> SeoOptimization:
        return await runtime.seo_service.optimize(
            title=title,
            body_markdown=body_markdown,
            focus_keyword=focus_keyword,
            category=category,
            excerpt=excerpt,
            secondary_keywords=secondary_keywords,
        )
