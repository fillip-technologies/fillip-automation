"""MCP server construction and tool registration."""

from __future__ import annotations

from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer

from fillip_content import __version__
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.mcp.tools import (
    analytics,
    automation,
    company,
    content,
    media,
    publishing,
    research,
    seo,
    social,
)

INSTRUCTIONS = (
    "Fillip AI Content Marketing Platform. Blog workflow: research → SEO keywords → "
    "outline → article → SEO metadata → featured image → validate → save draft or "
    "publish. Social workflow: list platforms → start/complete OAuth → generate copy → "
    "preview → publish on explicit request. Automation: schedule posts, distribute "
    "blogs, create polling rules. Analytics: fetch only metrics each platform API "
    "actually returns. Nothing is published unless publish is explicitly requested, "
    "scheduled, or covered by an enabled automation the user created. Mock CMS and "
    "mock social results are simulated. Never invent sources or metrics; check "
    "source_type and simulated flags before citing."
)


def create_server(
    settings: Settings | None = None, *, runtime: Runtime | None = None
) -> MCPServer:
    rt = runtime or Runtime(settings)

    @asynccontextmanager
    async def lifespan(_server: MCPServer):
        # Optional scheduler poll (AUTOMATION_POLL_SECONDS=0 keeps it off).
        try:
            rt.automation_service.start_polling()
        except Exception:
            pass
        try:
            yield rt
        finally:
            await rt.aclose()

    server = MCPServer(
        name="fillip-blog-manager",
        version=__version__,
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
    )
    company.register(server, rt)
    research.register(server, rt)
    content.register(server, rt)
    seo.register(server, rt)
    media.register(server, rt)
    publishing.register(server, rt)
    social.register(server, rt)
    automation.register(server, rt)
    analytics.register(server, rt)
    return server
