"""Scheduling and automation tools."""

from __future__ import annotations

from datetime import datetime

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.automation import (
    Automation,
    AutomationList,
    AutomationRun,
    AutomationRunList,
    AutomationTarget,
    DistributeResult,
    ProcessDueResult,
)
from fillip_content.schemas.social import (
    SocialPlatform,
    SocialPost,
    SocialPostDraft,
    SocialPostList,
    SocialPublishResult,
)


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "Schedule a social post for a future time (draft.scheduled_at). "
            "A past/absent time publishes immediately. Duplicate-safe."
        )
    )
    @guard
    async def schedule_social_post(
        draft: SocialPostDraft, idempotency_key: str = ""
    ) -> SocialPublishResult:
        return await runtime.social_service.publish(
            draft, idempotency_key=idempotency_key
        )

    @server.tool(description="List scheduled (not yet published) social posts.")
    @guard
    async def list_scheduled_posts(limit: int = 20) -> SocialPostList:
        return await runtime.social_service.list_posts(status="scheduled", limit=limit)

    @server.tool(description="Cancel a scheduled post so it is never published.")
    @guard
    async def cancel_scheduled_post(post_id: str) -> SocialPost:
        return await runtime.social_service.cancel_scheduled_post(post_id)

    @server.tool(
        description=(
            "Publish all due scheduled social posts, due scheduled blogs and due "
            "automatic automations (with retry/backoff). Safe to call repeatedly."
        )
    )
    @guard
    async def process_due_posts(limit: int = 25) -> ProcessDueResult:
        return await runtime.automation_service.process_due(limit=limit)

    @server.tool(
        description=(
            "Create a blog-to-social automation rule. Targets are connected "
            "account_ids. automatic + interval_seconds>0 runs on schedule; "
            "manual runs only via run_automation_now."
        )
    )
    @guard
    async def create_automation(automation: Automation) -> Automation:
        return await runtime.automation_service.create_automation(automation)

    @server.tool(description="List automation rules, optionally only enabled ones.")
    @guard
    async def list_automations(enabled: bool | None = None) -> AutomationList:
        items = await runtime.automation_service.list_automations(enabled=enabled)
        return AutomationList(items=items, total=len(items))

    @server.tool(description="Get one automation rule by id.")
    @guard
    async def get_automation(automation_id: str) -> Automation:
        return await runtime.automation_service.get_automation(automation_id)

    @server.tool(description="Enable or disable an automation rule.")
    @guard
    async def set_automation_enabled(
        automation_id: str, enabled: bool
    ) -> Automation:
        return await runtime.automation_service.set_enabled(automation_id, enabled)

    @server.tool(description="Delete an automation rule.")
    @guard
    async def delete_automation(automation_id: str) -> Automation:
        return await runtime.automation_service.delete_automation(automation_id)

    @server.tool(
        description=(
            "Run an automation rule now: generate platform copy from its blog "
            "(or the latest published blog) and publish to each target. "
            "Duplicate runs for the same blog are prevented."
        )
    )
    @guard
    async def run_automation_now(automation_id: str) -> AutomationRun:
        return await runtime.automation_service.run_automation(automation_id)

    @server.tool(description="List recent automation runs, newest first.")
    @guard
    async def list_automation_runs(
        automation_id: str | None = None, limit: int = 20
    ) -> AutomationRunList:
        items = await runtime.automation_service.list_runs(automation_id, limit=limit)
        return AutomationRunList(items=items, total=len(items))

    @server.tool(
        description=(
            "Distribute one blog to connected social accounts now, or at "
            "scheduled_at when provided. Per-target results are returned."
        )
    )
    @guard
    async def distribute_blog_to_social(
        blog_id: str,
        targets: list[AutomationTarget],
        scheduled_at: datetime | None = None,
    ) -> DistributeResult:
        return await runtime.automation_service.distribute_blog(
            blog_id, targets, scheduled_at=scheduled_at
        )
