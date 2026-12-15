"""Featured image tool."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.mcp.tools import guard
from fillip_content.schemas.common import MediaAsset


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "Generate a featured image and upload it to the CMS. Requires a configured "
            "image provider."
        )
    )
    @guard
    async def generate_featured_image(
        title: str,
        category: str = "",
        focus_keyword: str = "",
        alt_text: str = "",
    ) -> MediaAsset:
        asset = await runtime.media_service.generate_and_upload(
            title=title,
            category=category,
            focus_keyword=focus_keyword,
            alt_text=alt_text,
            required=True,
        )
        if asset is None:  # pragma: no cover - required=True never returns None
            raise ConfigurationRequiredError("Image generation is not configured.")
        return asset
