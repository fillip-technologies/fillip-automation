"""Company profile tool."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.common import CompanyProfile


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description="Return the configured Fillip Technologies company profile and blog categories."
    )
    @guard
    def get_company_profile() -> CompanyProfile:
        return runtime.settings.company_profile()
