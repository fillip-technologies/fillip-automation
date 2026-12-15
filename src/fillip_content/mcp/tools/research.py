"""Research tools."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.common import TopicResearch
from fillip_content.schemas.seo import KeywordResearch


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "Research a blog topic: summary, key points, intent and related questions. "
            "Sources are real only when a research provider is configured."
        )
    )
    @guard
    async def research_blog_topic(topic: str, max_sources: int = 5) -> TopicResearch:
        return await runtime.research_service.research_topic(
            topic, max_sources=max_sources
        )

    @server.tool(
        description=(
            "Discover a primary keyword, secondary keywords, search intent and related "
            "questions for a blog topic."
        )
    )
    @guard
    async def research_seo_keywords(
        topic: str,
        primary_keyword: str = "",
        secondary_keywords: list[str] | None = None,
    ) -> KeywordResearch:
        result = await runtime.seo_service.research_keywords(
            topic, explicit_primary=primary_keyword
        )
        if secondary_keywords:
            result.secondary_keywords = secondary_keywords
        return result
