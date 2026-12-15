"""Social foundation: encrypted accounts, mock publishing, limits, LinkedIn HTTP."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import (
    ConfigurationRequiredError,
    ContentValidationError,
    SocialAuthError,
    SocialPermissionError,
    SocialRateLimitError,
    SocialRequestError,
)
from fillip_content.integrations.cms.mock.client import MockCMSClient
from fillip_content.integrations.social.base import (
    OAuthTokens,
    build_social_client,
)
from fillip_content.integrations.social.linkedin import LinkedInClient
from fillip_content.integrations.social.meta import MetaGraphClient
from fillip_content.integrations.social.store import SocialStore
from fillip_content.mcp.server import create_server
from fillip_content.schemas.social import SocialAccount, SocialPlatform, SocialPostDraft
from fillip_content.services.social_service import SocialService


async def _connect(
    runtime: Runtime,
    platform: SocialPlatform,
    *,
    account_type: str = "person",
    code: str = "mock-code",
) -> SocialAccount:
    service = runtime.social_service
    start = await service.start_connection(platform, account_type=account_type)
    assert start.authorization_url.startswith(f"https://mock.social.local/{platform}/")
    return await service.complete_connection(
        platform, code=code, state=start.state
    )


def _live_settings(tmp_path, **overrides) -> Settings:
    values = {
        "anthropic_api_key": "test-key",
        "social_mode": "live",
        "linkedin_client_id": "client-id",
        "linkedin_client_secret": "client-secret",
        "linkedin_redirect_uri": "http://127.0.0.1:8765/callback",
        "linkedin_api_version": "202506",
        "meta_app_id": "meta-app-id",
        "meta_app_secret": "meta-app-secret",
        "meta_redirect_uri": "http://127.0.0.1:8765/callback",
        "meta_graph_version": "v23.0",
        "social_store_path": str(tmp_path / "social.json"),
        "social_token_key": "test-token-key",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def _account(platform: SocialPlatform = "linkedin") -> SocialAccount:
    return SocialAccount(
        id="acc-1",
        platform=platform,
        display_name="Test Account",
        external_id="urn:li:person:abc123",
    )


def _tokens() -> OAuthTokens:
    return OAuthTokens(access_token="access-token", refresh_token="refresh-token")


def test_mock_connection_generation_and_publish(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        account = await _connect(runtime, "linkedin")
        assert account.platform == "linkedin"
        assert account.external_id.startswith("urn:mock:person:linkedin")
        assert account.scopes

        draft = await service.generate_post(
            platform="linkedin", topic="AI automation for small business", account_id=account.id
        )
        preview = service.preview(draft)
        assert preview.valid is True, preview.warnings
        assert preview.character_count > 0

        first = await service.publish(draft)
        assert first.post.status == "published"
        assert first.post.simulated is True
        assert first.post.url.startswith("https://mock.social.local/linkedin/posts/")

        second = await service.publish(draft)
        assert second.duplicate is True
        assert second.post.id == first.post.id

        listed = await service.list_posts(platform="linkedin")
        assert listed.total == 1

        fetched = await service.get_post(first.post.id)
        assert fetched.external_post_id == first.post.external_post_id

        disconnected = await service.disconnect(account.id)
        assert disconnected.id == account.id
        assert (await service.list_accounts()).total == 0
        await service.aclose()

    asyncio.run(scenario())


def test_oauth_state_is_single_use(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        start = await service.start_connection("x")
        await service.complete_connection("x", code="mock-code", state=start.state)
        with pytest.raises(SocialAuthError, match="invalid or expired"):
            await service.complete_connection("x", code="mock-code", state=start.state)
        await service.aclose()

    asyncio.run(scenario())


def test_tokens_are_encrypted_at_rest(runtime: Runtime, tmp_path) -> None:
    async def scenario() -> None:
        await _connect(runtime, "facebook")
        await runtime.social_service.aclose()

    asyncio.run(scenario())
    stored = (tmp_path / "social.json").read_text(encoding="utf-8")
    assert "mock-facebook-access-token" not in stored
    assert "mock-facebook-refresh-token" not in stored
    payload = json.loads(stored)
    assert payload["accounts"]
    assert "secrets" in next(iter(payload["accounts"].values()))


def test_platform_limits_block_overlong_x_post(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        account = await _connect(runtime, "x")
        draft = SocialPostDraft(
            platform="x",
            account_id=account.id,
            caption="x" * 300,
            hashtags=["AI"],
        )
        preview = service.preview(draft)
        assert preview.valid is False
        assert any("280" in warning for warning in preview.warnings)
        with pytest.raises(ContentValidationError, match="not publishable"):
            await service.publish(draft)
        await service.aclose()

    asyncio.run(scenario())


def test_instagram_requires_media(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        account = await _connect(runtime, "instagram")
        draft = SocialPostDraft(
            platform="instagram", account_id=account.id, caption="Behind the scenes."
        )
        preview = service.preview(draft)
        assert preview.valid is False
        assert any("requires an image or video" in item for item in preview.warnings)
        with pytest.raises(ContentValidationError):
            await service.publish(draft)
        await service.aclose()

    asyncio.run(scenario())


def test_instagram_omits_non_clickable_link(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        draft = SocialPostDraft(
            platform="instagram",
            caption="Behind the scenes.",
            link="https://example.com/blog",
            image_url="https://example.com/image.png",
        )
        preview = service.preview(draft)
        assert preview.valid is True
        assert "https://example.com/blog" not in preview.caption
        await service.aclose()

    asyncio.run(scenario())


def test_future_scheduled_post_is_stored_not_published(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        account = await _connect(runtime, "linkedin")
        draft = SocialPostDraft(
            platform="linkedin",
            account_id=account.id,
            caption="Scheduled later.",
            scheduled_at="2030-01-01T09:00:00+00:00",
        )
        result = await service.publish(draft)
        assert result.post.status == "scheduled"
        assert result.post.external_post_id == ""
        scheduled = await service.list_posts(status="scheduled")
        assert scheduled.total == 1
        # Scheduling the same draft again is a duplicate, not a second post.
        again = await service.publish(draft)
        assert again.duplicate is True
        assert again.post.id == result.post.id
        await service.aclose()

    asyncio.run(scenario())


def test_linkedin_oauth_and_text_publish(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/oauth/v2/accessToken":
            return httpx.Response(
                200,
                json={
                    "access_token": "li-access",
                    "expires_in": 3600,
                    "scope": "openid profile w_member_social",
                    "token_type": "Bearer",
                },
            )
        if request.url.path == "/v2/userinfo":
            return httpx.Response(
                200,
                json={"sub": "abc123", "name": "Ankit Sharma", "email": "a@example.com"},
            )
        if request.url.path == "/rest/posts":
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:999"})
        return httpx.Response(404)

    async def scenario() -> None:
        client = LinkedInClient(
            _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            tokens = await client.exchange_code(
                code="code-1", redirect_uri="http://127.0.0.1:8765/callback"
            )
            assert tokens.access_token == "li-access"

            identities = await client.fetch_identities(tokens)
            assert identities[0].external_id == "urn:li:person:abc123"
            assert identities[0].display_name == "Ankit Sharma"

            account = _account()
            draft = SocialPostDraft(
                platform="linkedin",
                account_id=account.id,
                caption="Practical AI automation.",
                hashtags=["AI", "automation"],
            )
            result = await client.publish(
                account=account, tokens=tokens, draft=draft
            )
            assert result.external_post_id == "urn:li:share:999"
            assert "urn:li:share:999" in result.url
        finally:
            await client.aclose()

    asyncio.run(scenario())

    token_request = next(r for r in seen if r.url.path == "/oauth/v2/accessToken")
    assert b"grant_type=authorization_code" in token_request.content
    post_request = next(r for r in seen if r.url.path == "/rest/posts")
    body = json.loads(post_request.content)
    assert body["author"] == "urn:li:person:abc123"
    assert body["lifecycleState"] == "PUBLISHED"
    assert body["commentary"].startswith("Practical AI automation.")
    assert "#AI" in body["commentary"]
    assert post_request.headers["linkedin-version"] == "202506"
    assert post_request.headers["authorization"] == "Bearer li-access"


def test_linkedin_image_publish(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "images.example":
            return httpx.Response(
                200, content=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
                headers={"content-type": "image/png"},
            )
        if request.url.path == "/rest/images":
            return httpx.Response(
                200,
                json={
                    "value": {
                        "uploadUrl": "https://upload.example/image",
                        "image": "urn:li:image:555",
                    }
                },
            )
        if request.url.host == "upload.example":
            return httpx.Response(201)
        if request.url.path == "/rest/posts":
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:1000"})
        return httpx.Response(404)

    async def scenario() -> None:
        client = LinkedInClient(
            _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            draft = SocialPostDraft(
                platform="linkedin",
                account_id="acc-1",
                caption="Image post.",
                image_url="https://images.example/pic.png",
            )
            result = await client.publish(
                account=_account(), tokens=_tokens(), draft=draft
            )
            assert result.external_post_id == "urn:li:share:1000"
        finally:
            await client.aclose()

    asyncio.run(scenario())
    post_request = next(r for r in seen if r.url.path == "/rest/posts")
    body = json.loads(post_request.content)
    assert body["content"]["media"]["id"] == "urn:li:image:555"
    assert any(r.url.host == "upload.example" for r in seen)


def test_linkedin_rate_limit_is_reported(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "30"})

    async def scenario() -> None:
        client = LinkedInClient(
            _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(SocialRateLimitError) as exc_info:
                await client.publish(
                    account=_account(),
                    tokens=_tokens(),
                    draft=SocialPostDraft(
                        platform="linkedin", account_id="acc-1", caption="Hi"
                    ),
                )
        finally:
            await client.aclose()
        assert exc_info.value.retry_after == 30

    asyncio.run(scenario())


def test_live_social_mode_requires_linkedin_credentials() -> None:
    settings = Settings(
        social_mode="live",
        linkedin_client_id="",
        linkedin_client_secret="",
        _env_file=None,
    )
    with pytest.raises(ConfigurationRequiredError, match="LINKEDIN_CLIENT_ID"):
        settings.validate_startup()


def test_live_mode_rejects_unimplemented_platforms(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    with pytest.raises(ConfigurationRequiredError, match="X_CLIENT_ID"):
        build_social_client("x", settings)


def test_live_mode_requires_meta_credentials_for_facebook(tmp_path) -> None:
    settings = _live_settings(tmp_path, meta_app_id="", meta_app_secret="")
    with pytest.raises(ConfigurationRequiredError, match="META_APP_ID"):
        build_social_client("facebook", settings)


def test_live_mode_requires_at_least_one_platform_app() -> None:
    settings = Settings(
        social_mode="live",
        linkedin_client_id="",
        linkedin_client_secret="",
        meta_app_id="",
        meta_app_secret="",
        _env_file=None,
    )
    with pytest.raises(ConfigurationRequiredError, match="at least one platform"):
        settings.validate_startup()


def test_social_tools_through_mcp(runtime: Runtime) -> None:
    server = create_server(runtime=runtime)

    async def scenario() -> None:
        platforms = await server.call_tool("list_social_platforms", {})
        names = {item["platform"] for item in platforms.structured_content["items"]}
        assert names == {"linkedin", "facebook", "instagram", "x", "youtube"}

        start = await server.call_tool("start_social_connection", {"platform": "linkedin"})
        account = await server.call_tool(
            "complete_social_connection",
            {
                "platform": "linkedin",
                "code": "mock-code",
                "state": start.structured_content["state"],
            },
        )
        account_id = account.structured_content["id"]

        draft = await server.call_tool(
            "generate_social_post",
            {
                "platform": "linkedin",
                "topic": "AI automation",
                "account_id": account_id,
            },
        )
        preview = await server.call_tool(
            "preview_social_post", {"draft": draft.structured_content}
        )
        assert preview.structured_content["valid"] is True

        result = await server.call_tool(
            "publish_social_post", {"draft": draft.structured_content}
        )
        assert result.structured_content["post"]["status"] == "published"
        assert result.structured_content["post"]["simulated"] is True
        await runtime.social_service.aclose()

    asyncio.run(scenario())


def test_facebook_page_oauth_and_text_publish(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v23.0/oauth/access_token":
            return httpx.Response(
                200, json={"access_token": "user-token", "expires_in": 3600}
            )
        if request.url.path == "/v23.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "page-1",
                            "name": "Fillip Technologies",
                            "access_token": "page-token",
                        }
                    ]
                },
            )
        if request.url.path == "/v23.0/page-1/feed":
            return httpx.Response(200, json={"id": "page-1_123"})
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    async def scenario() -> None:
        client = MetaGraphClient(
            "facebook", _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            tokens = await client.exchange_code(
                code="fb-code", redirect_uri="http://127.0.0.1:8765/callback"
            )
            assert tokens.access_token == "user-token"
            assert "pages_manage_posts" in tokens.scopes

            identities = await client.fetch_identities(tokens, account_type="page")
            assert identities[0].external_id == "page-1"
            assert identities[0].display_name == "Fillip Technologies"
            page_tokens = identities[0].tokens
            assert page_tokens is not None
            assert page_tokens.access_token == "page-token"

            account = SocialAccount(
                id="fb-1",
                platform="facebook",
                account_type="page",
                display_name="Fillip Technologies",
                external_id="page-1",
            )
            draft = SocialPostDraft(
                platform="facebook",
                account_id="fb-1",
                caption="AI automation for teams.",
                hashtags=["AI"],
            )
            result = await client.publish(
                account=account, tokens=page_tokens, draft=draft
            )
            assert result.external_post_id == "page-1_123"
            assert result.url == "https://www.facebook.com/page-1/posts/123"
        finally:
            await client.aclose()

    asyncio.run(scenario())

    token_requests = [
        r for r in seen if r.url.path == "/v23.0/oauth/access_token"
    ]
    code_request = next(
        r for r in token_requests if b"code=fb-code" in r.content
    )
    assert parse_qs(code_request.content.decode())["code"][0] == "fb-code"
    assert any(
        b"grant_type=fb_exchange_token" in r.content for r in token_requests
    )
    accounts_request = next(r for r in seen if r.url.path == "/v23.0/me/accounts")
    assert accounts_request.headers["authorization"] == "Bearer user-token"
    feed_request = next(r for r in seen if r.url.path == "/v23.0/page-1/feed")
    assert feed_request.headers["authorization"] == "Bearer page-token"
    body = parse_qs(feed_request.content.decode())
    assert body["message"][0] == "AI automation for teams.\n\n#AI"


def test_instagram_container_and_publish(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v23.0/oauth/access_token":
            return httpx.Response(200, json={"access_token": "user-token"})
        if request.url.path == "/v23.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "page-1",
                            "name": "Fillip",
                            "access_token": "page-token",
                            "instagram_business_account": {
                                "id": "ig-1",
                                "username": "fillip.ai",
                            },
                        }
                    ]
                },
            )
        if str(request.url) == "https://example.com/image.png":
            return httpx.Response(
                200,
                headers={"content-type": "image/png"},
                content=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
            )
        if request.url.path == "/v23.0/ig-1/media":
            return httpx.Response(200, json={"id": "container-1"})
        if request.url.path == "/v23.0/container-1":
            return httpx.Response(200, json={"id": "container-1", "status_code": "FINISHED"})
        if request.url.path == "/v23.0/ig-1/media_publish":
            return httpx.Response(200, json={"id": "media-1"})
        if request.url.path == "/v23.0/media-1":
            return httpx.Response(
                200, json={"id": "media-1", "permalink": "https://www.instagram.com/p/abc123/"}
            )
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    async def scenario() -> None:
        client = MetaGraphClient(
            "instagram",
            _live_settings(tmp_path),
            transport=httpx.MockTransport(handler),
        )
        try:
            tokens = await client.exchange_code(
                code="ig-code", redirect_uri="http://127.0.0.1:8765/callback"
            )
            assert "instagram_content_publish" in tokens.scopes
            identities = await client.fetch_identities(tokens, account_type="page")
            assert identities[0].external_id == "ig-1"
            assert identities[0].username == "fillip.ai"
            assert identities[0].metadata["page_id"] == "page-1"

            account = SocialAccount(
                id="ig-acc",
                platform="instagram",
                account_type="page",
                display_name="fillip.ai",
                external_id="ig-1",
                username="fillip.ai",
            )
            draft = SocialPostDraft(
                platform="instagram",
                account_id="ig-acc",
                caption="Behind the scenes.",
                link="https://example.com/blog",
                image_url="https://example.com/image.png",
                hashtags=["AI"],
            )
            result = await client.publish(
                account=account, tokens=identities[0].tokens or tokens, draft=draft
            )
            assert result.external_post_id == "media-1"
            assert result.url == "https://www.instagram.com/p/abc123/"
        finally:
            await client.aclose()

    asyncio.run(scenario())

    media_request = next(r for r in seen if r.url.path == "/v23.0/ig-1/media")
    body = parse_qs(media_request.content.decode())
    assert body["image_url"][0] == "https://example.com/image.png"
    assert "https://example.com/blog" not in body["caption"][0]
    assert body["caption"][0].startswith("Behind the scenes.")
    publish_request = next(
        r for r in seen if r.url.path == "/v23.0/ig-1/media_publish"
    )
    assert parse_qs(publish_request.content.decode())["creation_id"][0] == "container-1"


def test_instagram_publish_requires_image(tmp_path) -> None:
    async def scenario() -> None:
        client = MetaGraphClient(
            "instagram", _live_settings(tmp_path), transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={})
            )
        )
        try:
            with pytest.raises(SocialRequestError, match="requires an image_url"):
                await client.publish(
                    account=SocialAccount(
                        id="ig-acc",
                        platform="instagram",
                        display_name="fillip.ai",
                        external_id="ig-1",
                    ),
                    tokens=_tokens(),
                    draft=SocialPostDraft(
                        platform="instagram", account_id="ig-acc", caption="No media"
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_meta_publish_rejects_video(tmp_path) -> None:
    async def scenario() -> None:
        client = MetaGraphClient(
            "facebook", _live_settings(tmp_path), transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={})
            )
        )
        try:
            with pytest.raises(SocialRequestError, match="video publishing"):
                await client.publish(
                    account=SocialAccount(
                        id="fb-1",
                        platform="facebook",
                        display_name="Fillip Page",
                        external_id="page-1",
                    ),
                    tokens=_tokens(),
                    draft=SocialPostDraft(
                        platform="facebook",
                        account_id="fb-1",
                        caption="Video post.",
                        video_url="https://example.com/video.mp4",
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_meta_rate_limit_and_permission_errors(tmp_path) -> None:
    def rate_limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "30"},
            json={
                "error": {
                    "message": "Application request limit reached",
                    "code": 4,
                    "fbtrace_id": "trace-1",
                }
            },
        )

    def forbidden(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": {
                    "message": "Permissions error",
                    "code": 10,
                    "fbtrace_id": "trace-2",
                }
            },
        )

    def expired(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": "Invalid OAuth access token",
                    "code": 190,
                    "fbtrace_id": "trace-3",
                }
            },
        )

    async def scenario() -> None:
        account = SocialAccount(
            id="fb-1",
            platform="facebook",
            display_name="Fillip Page",
            external_id="page-1",
        )
        draft = SocialPostDraft(
            platform="facebook", account_id="fb-1", caption="Hello"
        )
        for handler, error_type, match in (
            (rate_limited, SocialRateLimitError, "rate limit"),
            (forbidden, SocialPermissionError, "denied"),
            (expired, SocialAuthError, "authorization failed"),
        ):
            client = MetaGraphClient(
                "facebook",
                _live_settings(tmp_path),
                transport=httpx.MockTransport(handler),
            )
            try:
                with pytest.raises(error_type, match=match) as exc_info:
                    await client.publish(
                        account=account, tokens=_tokens(), draft=draft
                    )
                if error_type is SocialRateLimitError:
                    assert exc_info.value.retry_after == 30
            finally:
                await client.aclose()

    asyncio.run(scenario())


def test_meta_page_token_is_not_refreshable(tmp_path) -> None:
    async def scenario() -> None:
        client = MetaGraphClient("facebook", _live_settings(tmp_path))
        try:
            with pytest.raises(SocialAuthError, match="Reconnect"):
                await client.refresh_tokens(_tokens())
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_meta_uses_long_lived_user_token_before_page_lookup(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v23.0/oauth/access_token":
            body = parse_qs(request.content.decode())
            if body.get("grant_type") == ["fb_exchange_token"]:
                assert body["fb_exchange_token"] == ["short-token"]
                return httpx.Response(
                    200,
                    json={"access_token": "long-user-token", "expires_in": 5184000},
                )
            assert body["code"] == ["short-code"]
            return httpx.Response(
                200, json={"access_token": "short-token", "expires_in": 3600}
            )
        if request.url.path == "/v23.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "page-1",
                            "name": "Fillip Technologies",
                            "access_token": "page-token",
                            "instagram_business_account": {
                                "id": "ig-1",
                                "username": "fillip.ai",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    async def scenario() -> None:
        client = MetaGraphClient(
            "instagram", _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            tokens = await client.exchange_code(
                code="short-code", redirect_uri="http://127.0.0.1:8765/callback"
            )
            assert tokens.access_token == "long-user-token"
            assert tokens.expires_at is not None

            identities = await client.fetch_identities(tokens, account_type="page")
            assert identities[0].external_id == "ig-1"
            assert identities[0].metadata["page_id"] == "page-1"
            assert identities[0].tokens is not None
            assert identities[0].tokens.access_token == "page-token"
        finally:
            await client.aclose()

    asyncio.run(scenario())

    token_requests = [
        r for r in seen if r.url.path == "/v23.0/oauth/access_token"
    ]
    assert len(token_requests) == 2
    for request in token_requests:
        assert b"client_secret" not in request.url.query
    accounts_request = next(r for r in seen if r.url.path == "/v23.0/me/accounts")
    assert accounts_request.headers["authorization"] == "Bearer long-user-token"
    assert accounts_request.url.params["appsecret_proof"]
    assert "meta-app-secret" not in str(accounts_request.url)


def test_facebook_image_publish_verifies_url_and_uses_permalink(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == "https://cdn.example.com/cover.png":
            return httpx.Response(
                200,
                headers={"content-type": "image/png"},
                content=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
            )
        if request.url.path == "/v23.0/page-1/photos":
            return httpx.Response(
                200, json={"id": "photo-1", "post_id": "page-1_456"}
            )
        if request.url.path == "/v23.0/page-1_456":
            return httpx.Response(
                200,
                json={"permalink_url": "https://www.facebook.com/fillip/posts/456"},
            )
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    async def scenario() -> None:
        client = MetaGraphClient(
            "facebook", _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            result = await client.publish(
                account=SocialAccount(
                    id="fb-1",
                    platform="facebook",
                    account_type="page",
                    display_name="Fillip Technologies",
                    external_id="page-1",
                ),
                tokens=OAuthTokens(access_token="page-token"),
                draft=SocialPostDraft(
                    platform="facebook",
                    account_id="fb-1",
                    caption="Cover image post.",
                    image_url="https://cdn.example.com/cover.png",
                ),
            )
            assert result.external_post_id == "page-1_456"
            assert result.url == "https://www.facebook.com/fillip/posts/456"
        finally:
            await client.aclose()

    asyncio.run(scenario())
    assert any(r.method == "HEAD" for r in seen)
    photo_request = next(r for r in seen if r.url.path == "/v23.0/page-1/photos")
    body = parse_qs(photo_request.content.decode())
    assert body["url"][0] == "https://cdn.example.com/cover.png"
    assert body["caption"][0] == "Cover image post."


def test_instagram_rejects_unreachable_image_before_container(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == "https://cdn.example.com/missing.png":
            return httpx.Response(404)
        return httpx.Response(200, json={"id": "container-1"})

    async def scenario() -> None:
        client = MetaGraphClient(
            "instagram", _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(SocialRequestError, match="HTTP 404"):
                await client.publish(
                    account=SocialAccount(
                        id="ig-1",
                        platform="instagram",
                        account_type="page",
                        display_name="fillip.ai",
                        external_id="ig-1",
                    ),
                    tokens=OAuthTokens(access_token="page-token"),
                    draft=SocialPostDraft(
                        platform="instagram",
                        account_id="ig-1",
                        caption="Image post.",
                        image_url="https://cdn.example.com/missing.png",
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())
    assert not any(r.url.path == "/v23.0/ig-1/media" for r in seen)


def test_instagram_rejects_private_image_host_without_request(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "container-1"})

    async def scenario() -> None:
        client = MetaGraphClient(
            "instagram", _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(SocialRequestError, match="private or loopback"):
                await client.publish(
                    account=SocialAccount(
                        id="ig-1",
                        platform="instagram",
                        account_type="page",
                        display_name="fillip.ai",
                        external_id="ig-1",
                    ),
                    tokens=OAuthTokens(access_token="page-token"),
                    draft=SocialPostDraft(
                        platform="instagram",
                        account_id="ig-1",
                        caption="Image post.",
                        image_url="http://127.0.0.1/cover.png",
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())
    assert seen == []


def test_meta_error_does_not_echo_page_token(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "error": {
                    "message": "Invalid OAuth access token",
                    "code": 190,
                }
            },
        )

    async def scenario() -> None:
        client = MetaGraphClient(
            "facebook", _live_settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            with pytest.raises(SocialAuthError) as exc_info:
                await client.publish(
                    account=SocialAccount(
                        id="fb-1",
                        platform="facebook",
                        account_type="page",
                        display_name="Fillip",
                        external_id="page-1",
                    ),
                    tokens=OAuthTokens(access_token="super-secret-page-token"),
                    draft=SocialPostDraft(
                        platform="facebook", account_id="fb-1", caption="Hello"
                    ),
                )
        finally:
            await client.aclose()
        assert "super-secret-page-token" not in str(exc_info.value)

    asyncio.run(scenario())


def test_list_accounts_skips_malformed_records_with_diagnostics(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    runtime = Runtime(settings)

    async def scenario() -> None:
        await runtime.social_store.save_account(
            SocialAccount(
                id="fb-1",
                platform="facebook",
                account_type="page",
                display_name="Fillip Technologies",
                external_id="page-1",
            ),
            OAuthTokens(access_token="page-token"),
        )
        path = tmp_path / "social.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["accounts"]["broken"] = {
            "id": "broken",
            "platform": "not-a-platform",
            "display_name": "Broken record",
        }
        path.write_text(json.dumps(data), encoding="utf-8")

        result = await runtime.social_service.list_accounts()
        assert result.total == 1
        assert result.mode == "live"
        assert result.items[0].id == "fb-1"
        assert any("Skipped malformed account record" in w for w in result.warnings)
        assert any("platform" in w for w in result.warnings)
        assert all("page-token" not in w for w in result.warnings)
        await runtime.aclose()

    asyncio.run(scenario())


def test_list_accounts_unreadable_store_is_a_clear_error(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    (tmp_path / "social.json").write_text("{not-json", encoding="utf-8")
    runtime = Runtime(settings)

    async def scenario() -> None:
        with pytest.raises(SocialRequestError, match="not readable JSON"):
            await runtime.social_service.list_accounts()
        await runtime.aclose()

    asyncio.run(scenario())


def test_list_accounts_refresh_discovers_linked_instagram(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    store = SocialStore(settings.social_store_path, "test-token-key")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v23.0/page-1":
            return httpx.Response(
                200,
                json={
                    "id": "page-1",
                    "instagram_business_account": {
                        "id": "ig-1",
                        "username": "fillip.ai",
                    },
                },
            )
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    client = MetaGraphClient(
        "facebook", settings, transport=httpx.MockTransport(handler)
    )
    service = SocialService(
        settings, store, MockCMSClient(settings), lambda: None,
        clients={"facebook": client},
    )

    async def scenario() -> None:
        await store.save_account(
            SocialAccount(
                id="fb-1",
                platform="facebook",
                account_type="page",
                display_name="Fillip Technologies",
                external_id="page-1",
            ),
            OAuthTokens(access_token="page-token"),
        )
        first = await service.list_accounts(refresh=True)
        assert first.total == 2
        assert any(item.platform == "instagram" for item in first.items)
        assert any("Discovered Instagram account" in w for w in first.warnings)

        second = await service.list_accounts(refresh=True)
        assert second.total == 2
        assert len([item for item in second.items if item.platform == "instagram"]) == 1
        await service.aclose()

    asyncio.run(scenario())
    lookup = next(r for r in seen if r.url.path == "/v23.0/page-1")
    assert lookup.headers["authorization"] == "Bearer page-token"


def test_facebook_publish_through_mcp_tool(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    store = SocialStore(settings.social_store_path, "test-token-key")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v23.0/page-1/feed":
            return httpx.Response(200, json={"id": "page-1_789"})
        if request.url.path == "/v23.0/page-1_789":
            return httpx.Response(
                200,
                json={"permalink_url": "https://www.facebook.com/fillip/posts/789"},
            )
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    client = MetaGraphClient(
        "facebook", settings, transport=httpx.MockTransport(handler)
    )
    service = SocialService(
        settings, store, MockCMSClient(settings), lambda: None,
        clients={"facebook": client},
    )
    runtime = Runtime(settings)
    runtime._social_service = service

    async def scenario() -> None:
        await store.save_account(
            SocialAccount(
                id="fb-1",
                platform="facebook",
                account_type="page",
                display_name="Fillip Technologies",
                external_id="page-1",
            ),
            OAuthTokens(access_token="page-token"),
        )
        server = create_server(runtime=runtime)
        result = await server.call_tool(
            "publish_social_post",
            {
                "draft": {
                    "platform": "facebook",
                    "account_id": "fb-1",
                    "caption": "Facebook post from the MCP tool.",
                    "hashtags": ["AI"],
                }
            },
        )
        post = result.structured_content["post"]
        assert post["status"] == "published"
        assert post["simulated"] is False
        assert post["external_post_id"] == "page-1_789"
        assert post["url"] == "https://www.facebook.com/fillip/posts/789"
        await runtime.aclose()

    asyncio.run(scenario())


def test_instagram_publish_through_mcp_tool(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    store = SocialStore(settings.social_store_path, "test-token-key")

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://cdn.example.com/ig.png":
            return httpx.Response(
                200,
                headers={"content-type": "image/png"},
                content=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
            )
        if request.url.path == "/v23.0/ig-1/media":
            return httpx.Response(200, json={"id": "container-1"})
        if request.url.path == "/v23.0/container-1":
            return httpx.Response(
                200, json={"id": "container-1", "status_code": "FINISHED"}
            )
        if request.url.path == "/v23.0/ig-1/media_publish":
            return httpx.Response(200, json={"id": "media-1"})
        if request.url.path == "/v23.0/media-1":
            return httpx.Response(
                200,
                json={"permalink": "https://www.instagram.com/p/abc123/"},
            )
        return httpx.Response(
            404, json={"error": {"message": "unexpected", "code": 100}}
        )

    client = MetaGraphClient(
        "instagram", settings, transport=httpx.MockTransport(handler)
    )
    service = SocialService(
        settings, store, MockCMSClient(settings), lambda: None,
        clients={"instagram": client},
    )
    runtime = Runtime(settings)
    runtime._social_service = service

    async def scenario() -> None:
        await store.save_account(
            SocialAccount(
                id="ig-1",
                platform="instagram",
                account_type="page",
                display_name="fillip.ai",
                external_id="ig-1",
                username="fillip.ai",
            ),
            OAuthTokens(access_token="page-token"),
        )
        server = create_server(runtime=runtime)
        result = await server.call_tool(
            "publish_social_post",
            {
                "draft": {
                    "platform": "instagram",
                    "account_id": "ig-1",
                    "caption": "Instagram post from the MCP tool.",
                    "image_url": "https://cdn.example.com/ig.png",
                }
            },
        )
        post = result.structured_content["post"]
        assert post["status"] == "published"
        assert post["simulated"] is False
        assert post["external_post_id"] == "media-1"
        assert post["url"] == "https://www.instagram.com/p/abc123/"
        await runtime.aclose()

    asyncio.run(scenario())


def test_list_accounts_refresh_is_ignored_in_mock_mode(runtime: Runtime) -> None:
    async def scenario() -> None:
        result = await runtime.social_service.list_accounts(refresh=True)
        assert result.mode == "mock"
        assert result.refreshed is True
        assert any("ignored in SOCIAL_MODE=mock" in w for w in result.warnings)
        assert all("Mock" not in item.display_name for item in result.items)

    asyncio.run(scenario())


def test_store_unwritable_key_location_is_a_configuration_error(tmp_path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ConfigurationRequiredError, match="SOCIAL_TOKEN_KEY"):
        SocialStore(blocked / "social.json", "")


def test_store_invalid_existing_key_file_is_a_configuration_error(tmp_path) -> None:
    (tmp_path / ".social_token_key").write_text(
        "definitely-not-a-fernet-key", encoding="utf-8"
    )
    with pytest.raises(ConfigurationRequiredError, match="not a valid Fernet key"):
        SocialStore(tmp_path / "social.json", "")


def test_store_write_failure_is_a_clear_social_error(tmp_path, monkeypatch) -> None:
    import types

    import fillip_content.integrations.social.store as store_module

    store = SocialStore(tmp_path / "social.json", "test-token-key")

    def fail_replace(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(store_module, "os", types.SimpleNamespace(replace=fail_replace))

    async def scenario() -> None:
        with pytest.raises(SocialRequestError, match="could not be written"):
            await store.save_account(_account(), _tokens())

    asyncio.run(scenario())


def test_missing_meta_credentials_are_a_clear_configuration_error(tmp_path) -> None:
    settings = _live_settings(tmp_path, meta_app_id="", meta_app_secret="")
    with pytest.raises(ConfigurationRequiredError, match="META_APP_ID"):
        build_social_client("facebook", settings)

    async def scenario() -> None:
        store = SocialStore(settings.social_store_path, "test-token-key")
        service = SocialService(
            settings, store, MockCMSClient(settings), lambda: None
        )
        with pytest.raises(ConfigurationRequiredError, match="META_APP_ID"):
            await service.start_connection("facebook", account_type="page")
        await service.aclose()

    asyncio.run(scenario())


def test_live_settings_require_at_least_one_platform_app() -> None:
    settings = Settings(
        social_mode="live",
        linkedin_client_id="",
        linkedin_client_secret="",
        meta_app_id="",
        meta_app_secret="",
        x_client_id="",
        x_client_secret="",
        youtube_client_id="",
        youtube_client_secret="",
        _env_file=None,
    )
    with pytest.raises(
        ConfigurationRequiredError, match="SOCIAL_MODE=live requires at least one"
    ):
        settings.validate_startup()


def test_meta_oauth_url_generation_and_single_use_state(tmp_path) -> None:
    settings = _live_settings(tmp_path)
    store = SocialStore(settings.social_store_path, "test-token-key")
    service = SocialService(settings, store, MockCMSClient(settings), lambda: None)

    async def scenario() -> None:
        start = await service.start_connection("facebook", account_type="page")
        assert start.authorization_url.startswith(
            "https://www.facebook.com/v23.0/dialog/oauth?"
        )
        query = parse_qs(start.authorization_url.split("?", 1)[1])
        assert query["client_id"] == ["meta-app-id"]
        assert query["state"] == [start.state]
        assert query["response_type"] == ["code"]
        assert query["redirect_uri"] == ["http://127.0.0.1:8765/callback"]
        assert "pages_manage_posts" in query["scope"][0]
        assert "client_secret" not in start.authorization_url

        # Persisted once, consumed once. Completing it would call Meta, so the
        # state is consumed directly here instead.
        record = await store.consume_state(start.state)
        assert record is not None and record["platform"] == "facebook"
        assert await store.consume_state(start.state) is None
        await service.aclose()

    asyncio.run(scenario())


def test_relative_data_paths_are_cwd_independent(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    settings = Settings(_env_file=None)
    assert Path(settings.social_store_path).is_absolute()
    assert Path(settings.mock_cms_path).is_absolute()

    monkeypatch.setenv("FILLIP_HOME", str(tmp_path))
    overridden = Settings(_env_file=None)
    assert Path(overridden.social_store_path) == (
        tmp_path / "data" / "social.json"
    ).resolve()


def test_env_file_loaded_from_project_root(monkeypatch, tmp_path) -> None:
    """Verify only the project-root .env is loaded, not cwd .env."""
    # Create a different cwd with a conflicting .env
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    (other_dir / ".env").write_text("META_REDIRECT_URI=https://cwd.example/callback\n")

    # Change to the other directory
    monkeypatch.chdir(other_dir)

    # Settings should load from project root (where pyproject.toml is), not cwd
    settings = Settings()
    # The real project .env has the ngrok URL
    assert settings.meta_redirect_uri == "https://overstate-cabdriver-unmarked.ngrok-free.dev/callback"


def test_store_detects_changed_encryption_key(tmp_path) -> None:
    path = tmp_path / "social.json"
    first = SocialStore(path, "first-key")
    asyncio.run(first.save_account(_account(), _tokens()))
    second = SocialStore(path, "different-key")
    with pytest.raises(SocialAuthError, match="could not be decrypted"):
        asyncio.run(second.get_account("acc-1"))


def test_store_configuration_error_is_a_useful_mcp_error(tmp_path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    settings = Settings(
        social_mode="mock",
        social_store_path=str(blocked / "social.json"),
        social_token_key="",
        _env_file=None,
    )
    runtime = Runtime(settings)
    server = create_server(runtime=runtime)

    async def scenario() -> None:
        with pytest.raises(
            ToolError, match=r"list_social_platforms failed \[configuration"
        ):
            await server.call_tool("list_social_platforms", {})
        await runtime.aclose()

    asyncio.run(scenario())



def test_env_and_storage_resolve_from_a_foreign_working_directory(tmp_path) -> None:
    """Claude Desktop starts the server outside the repo; .env must still load."""
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = \"foreign-home\"\n", encoding="utf-8"
    )
    (tmp_path / ".env").write_text(
        "SOCIAL_MODE=mock\n"
        "SOCIAL_STORE_PATH=state/social.json\n"
        "SOCIAL_TOKEN_KEY=test-token-key\n",
        encoding="utf-8",
    )
    src = Path(__file__).resolve().parents[1] / "src"
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "FILLIP_HOME",
            "SOCIAL_MODE",
            "SOCIAL_STORE_PATH",
            "SOCIAL_TOKEN_KEY",
            "MOCK_CMS_PATH",
        }
    }
    env["PYTHONPATH"] = str(src)
    code = (
        "from fillip_content.config.settings import Settings;"
        "s = Settings();"
        "print(s.social_mode);"
        "print(s.social_store_path)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    mode, store = result.stdout.strip().splitlines()
    assert mode == "mock"
    assert Path(store) == (tmp_path / "state" / "social.json").resolve()
