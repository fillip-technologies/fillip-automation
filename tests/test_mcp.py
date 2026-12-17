"""MCP startup, registration and tool-level error messages."""

from __future__ import annotations

import asyncio
import logging

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.mcp.server import create_server
from fillip_content.mcp.tools import guard

REQUIRED_TOOLS = {
    "get_company_profile",
    "research_blog_topic",
    "research_seo_keywords",
    "generate_blog_outline",
    "generate_blog_content",
    "optimize_blog_seo",
    "generate_featured_image",
    "validate_blog_content",
    "create_blog",
    "save_blog_draft",
    "get_blog",
    "list_blogs",
    "update_blog",
    "publish_blog",
    "delete_blog",
    "import_blog_files",
    "schedule_blog",
    "create_blog_schedule",
    "list_scheduled_blogs",
    "cancel_scheduled_blog",
    "generate_blog",  # complete workflow per plan §7
    "list_social_platforms",
    "start_social_connection",
    "complete_social_connection",
    "list_social_accounts",
    "disconnect_social_account",
    "generate_social_post",
    "preview_social_post",
    "publish_social_post",
    "get_social_post",
    "list_social_posts",
    "schedule_social_post",
    "list_scheduled_posts",
    "cancel_scheduled_post",
    "process_due_posts",
    "create_automation",
    "list_automations",
    "get_automation",
    "set_automation_enabled",
    "delete_automation",
    "run_automation_now",
    "list_automation_runs",
    "distribute_blog_to_social",
    "get_post_analytics",
    "get_account_analytics",
    "summarise_post_performance",
    "social_diagnostic",
}


def test_server_registers_all_tools(runtime: Runtime) -> None:
    server = create_server(runtime=runtime)
    tools = asyncio.run(server.list_tools())
    names = {tool.name for tool in tools}
    assert REQUIRED_TOOLS <= names
    assert len(names) == len(REQUIRED_TOOLS)


def test_company_profile_tool(runtime: Runtime) -> None:
    server = create_server(runtime=runtime)
    result = asyncio.run(server.call_tool("get_company_profile", {}))
    assert result.is_error is False
    assert result.structured_content["name"] == "Fillip Technologies"
    assert "Artificial Intelligence" in result.structured_content["categories"]


def test_missing_blog_is_a_clear_tool_error(runtime: Runtime) -> None:
    server = create_server(runtime=runtime)
    # The SDK's direct call_tool raises ToolError; MCP clients receive it as isError.
    with pytest.raises(ToolError, match="not found"):
        asyncio.run(server.call_tool("get_blog", {"blog_id": "missing"}))


def test_missing_image_provider_is_a_clear_tool_error(runtime: Runtime) -> None:
    server = create_server(runtime=runtime)
    with pytest.raises(ToolError, match="IMAGE_PROVIDER"):
        asyncio.run(
            server.call_tool("generate_featured_image", {"title": "AI automation"})
        )


def test_live_mode_requires_credentials() -> None:
    settings = Settings(
        cms_mode="live",
        fillip_cms_base_url="",
        fillip_cms_api_key="",
        _env_file=None,
    )
    with pytest.raises(ConfigurationRequiredError, match="FILLIP_CMS_BASE_URL"):
        Runtime(settings)


def test_guard_sanitizes_unexpected_exceptions(caplog) -> None:
    @guard
    async def failing_tool() -> None:
        raise RuntimeError(
            "boom access_token=super-secret-token sk-abcdef123456"
        )

    with caplog.at_level(logging.ERROR, logger="fillip_content.mcp.tools"):
        with pytest.raises(ToolError) as exc_info:
            asyncio.run(failing_tool())

    message = str(exc_info.value)
    assert "[internal]" in message
    assert "boom" in message
    assert "super-secret-token" not in message
    assert "sk-abcdef123456" not in message
    assert "access_token=[redacted]" in message

    # The traceback is logged server-side, but sanitized.
    assert "RuntimeError" in caplog.text
    assert "super-secret-token" not in caplog.text
    assert "sk-abcdef123456" not in caplog.text


def test_guard_categorizes_permission_and_configuration_errors() -> None:
    @guard
    async def denied() -> None:
        raise PermissionError("Access is denied")

    @guard
    async def unconfigured() -> None:
        raise ConfigurationRequiredError("SOCIAL_TOKEN_KEY is not set")

    with pytest.raises(ToolError, match=r"\[permission\]"):
        asyncio.run(denied())
    with pytest.raises(ToolError, match=r"\[configuration\]"):
        asyncio.run(unconfigured())
