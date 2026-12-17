"""Social account and publishing tools."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from fillip_content.container import Runtime
from fillip_content.mcp.tools import guard
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountList,
    SocialAccountType,
    SocialConnectionStart,
    SocialDiagnostic,
    SocialPlatform,
    SocialPlatformList,
    SocialPost,
    SocialPostDraft,
    SocialPostList,
    SocialPostPreview,
    SocialPublishResult,
)


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(
        description=(
            "List supported social platforms, content limits and media support. "
            "SOCIAL_MODE=mock simulates connections and publishing."
        )
    )
    @guard
    async def list_social_platforms() -> SocialPlatformList:
        return runtime.social_service.platform_capabilities()

    @server.tool(
        description=(
            "Start OAuth for a platform. Returns an authorization URL and single-use "
            "state; open the URL and approve access. In live mode a local loopback "
            "callback listener captures the code automatically (when the redirect "
            "URI is local and the port is free); otherwise pass the redirect code "
            "to complete_social_connection."
        )
    )
    @guard
    async def start_social_connection(
        platform: SocialPlatform, account_type: SocialAccountType = "person"
    ) -> SocialConnectionStart:
        return await runtime.social_service.start_connection(
            platform, account_type=account_type
        )

    @server.tool(
        description=(
            "Finish OAuth: exchange the authorization code and single-use state, "
            "store the encrypted token and register the account/page/channel. "
            "code may be omitted when the local callback listener captured it."
        )
    )
    @guard
    async def complete_social_connection(
        platform: SocialPlatform,
        code: str = "",
        state: str = "",
        external_id: str = "",
    ) -> SocialAccount:
        return await runtime.social_service.complete_connection(
            platform, code=code, state=state, external_id=external_id
        )

    @server.tool(
        description=(
            "List connected social accounts, pages and channels with safe "
            "diagnostics. refresh=true also discovers an Instagram Professional "
            "account linked to each connected Facebook Page (live mode only)."
        )
    )
    @guard
    async def list_social_accounts(
        platform: SocialPlatform | None = None, refresh: bool = False
    ) -> SocialAccountList:
        return await runtime.social_service.list_accounts(
            platform, refresh=refresh
        )

    @server.tool(
        description="Disconnect an account: revoke the token when possible and delete it."
    )
    @guard
    async def disconnect_social_account(account_id: str) -> SocialAccount:
        return await runtime.social_service.disconnect(account_id)

    @server.tool(
        description=(
            "Generate platform-specific copy for a topic or an existing blog. Draft "
            "only; nothing is published."
        )
    )
    @guard
    async def generate_social_post(
        platform: SocialPlatform,
        topic: str = "",
        account_id: str = "",
        source_blog_id: str = "",
        tone: str = "professional",
        language: str = "",
    ) -> SocialPostDraft:
        return await runtime.social_service.generate_post(
            platform=platform,
            topic=topic,
            account_id=account_id,
            source_blog_id=source_blog_id,
            tone=tone,
            language=language,
        )

    @server.tool(
        description=(
            "Preview a social post: final caption, character/hashtag counts and "
            "platform-limit warnings. Does not publish."
        )
    )
    @guard
    async def preview_social_post(draft: SocialPostDraft) -> SocialPostPreview:
        return runtime.social_service.preview(draft)

    @server.tool(
        description=(
            "Publish a social post immediately to a connected account, or schedule "
            "it when draft.scheduled_at is in the future. Explicit call only; "
            "duplicate publication is prevented by idempotency key."
        )
    )
    @guard
    async def publish_social_post(
        draft: SocialPostDraft, idempotency_key: str = ""
    ) -> SocialPublishResult:
        return await runtime.social_service.publish(
            draft, idempotency_key=idempotency_key
        )

    @server.tool(description="Get a local social post record, including platform URL.")
    @guard
    async def get_social_post(post_id: str) -> SocialPost:
        return await runtime.social_service.get_post(post_id)

    @server.tool(description="List recently created social posts, newest first.")
    @guard
    async def list_social_posts(
        platform: SocialPlatform | None = None, limit: int = 20
    ) -> SocialPostList:
        return await runtime.social_service.list_posts(platform, limit=limit)

    @server.tool(
        description=(
            "Diagnostic: reports effective redirect URIs per platform and SOCIAL_MODE "
            "without exposing any secrets. Useful for verifying OAuth configuration."
        )
    )
    @guard
    async def social_diagnostic() -> SocialDiagnostic:
        return runtime.social_service.diagnostic()



