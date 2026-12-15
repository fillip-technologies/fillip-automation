"""Analytics tools: post/account metrics and performance summaries."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.analytics import (
    AccountMetrics,
    PerformanceSummary,
    PostMetrics,
)


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "Fetch platform metrics for a published social post by local post "
            "id. Only metrics the platform API returns are included."
        )
    )
    @guard
    async def get_post_analytics(post_id: str) -> PostMetrics:
        return await runtime.analytics_service.get_post_metrics(post_id)

    @server.tool(
        description=(
            "Fetch platform metrics for a connected account by account id. "
            "Only metrics the platform API returns are included."
        )
    )
    @guard
    async def get_account_analytics(account_id: str) -> AccountMetrics:
        return await runtime.analytics_service.get_account_metrics(account_id)

    @server.tool(
        description=(
            "Summarise one post's performance from real platform metrics. "
            "Set include_insights=true for an AI commentary built only from "
            "the returned metrics."
        )
    )
    @guard
    async def summarise_post_performance(
        post_id: str, include_insights: bool = False
    ) -> PerformanceSummary:
        return await runtime.analytics_service.summarise_post_performance(
            post_id, include_insights=include_insights
        )
