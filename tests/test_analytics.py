"""Analytics: mock metrics, empty-metrics honesty, Meta/X/YouTube mappings."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.integrations.social.base import OAuthTokens
from fillip_content.integrations.social.meta import MetaGraphClient
from fillip_content.integrations.social.x import XClient
from fillip_content.integrations.social.youtube import YouTubeClient
from fillip_content.mcp.server import create_server
from fillip_content.schemas.social import SocialAccount, SocialPostDraft


async def _connect_and_publish(runtime: Runtime, platform: str):
    service = runtime.social_service
    start = await service.start_connection(platform)
    account = await service.complete_connection(
        platform, code="mock-code", state=start.state
    )
    extra = {}
    if platform == "youtube":
        extra = {
            "title": "Demo video",
            "video_url": "https://example.com/video.mp4",
        }
    if platform == "instagram":
        extra = {"image_url": "https://example.com/image.png"}
    draft = SocialPostDraft(
        platform=platform,
        account_id=account.id,
        caption="Analytics test post.",
        **extra,
    )
    result = await service.publish(draft)
    return account, result.post


def test_mock_post_and_account_metrics(runtime: Runtime) -> None:
    async def scenario() -> None:
        account, post = await _connect_and_publish(runtime, "linkedin")
        metrics = await runtime.analytics_service.get_post_metrics(post.id)
        assert metrics.simulated is True
        assert metrics.metrics["impressions"] == 1200
        assert "simulated" not in metrics.metrics

        account_metrics = await runtime.analytics_service.get_account_metrics(
            account.id
        )
        assert account_metrics.metrics["followers"] == 250

        summary = await runtime.analytics_service.summarise_post_performance(
            post.id, include_insights=True
        )
        assert summary.insights is not None
        assert "1,200" in summary.insights.summary
        await runtime.social_service.aclose()

    asyncio.run(scenario())


def test_analytics_tools_through_mcp(runtime: Runtime) -> None:
    server = create_server(runtime=runtime)

    async def scenario() -> None:
        account, post = await _connect_and_publish(runtime, "x")
        result = await server.call_tool(
            "get_post_analytics", {"post_id": post.id}
        )
        assert result.structured_content["metrics"]["impressions"] == 1200
        summary = await server.call_tool(
            "summarise_post_performance",
            {"post_id": post.id, "include_insights": True},
        )
        assert summary.structured_content["insights"]["summary"]
        await runtime.social_service.aclose()

    asyncio.run(scenario())


def _live(tmp_path, **overrides) -> Settings:
    values = {
        "anthropic_api_key": "test-key",
        "social_mode": "live",
        "meta_app_id": "meta-id",
        "meta_app_secret": "meta-secret",
        "x_client_id": "x-id",
        "x_client_secret": "x-secret",
        "youtube_client_id": "yt-id",
        "youtube_client_secret": "yt-secret",
        "social_store_path": str(tmp_path / "social.json"),
        "social_token_key": "test-token-key",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def _tokens() -> OAuthTokens:
    return OAuthTokens(access_token="tok")


def test_meta_facebook_post_metrics(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "reactions": {"total_count": 42},
                "comments": {"total_count": 7},
                "shares": {"count": 3},
            },
        )

    async def scenario() -> None:
        client = MetaGraphClient(
            "facebook", _live(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            metrics = await client.fetch_post_metrics(
                account=SocialAccount(
                    id="fb-1", platform="facebook", display_name="P", external_id="page-1"
                ),
                tokens=_tokens(),
                external_post_id="page-1_post-9",
            )
            assert metrics == {"reactions": 42, "comments": 7, "shares": 3}
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_meta_instagram_metrics_merge_insights(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/insights"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "reach", "values": [{"value": 800}]},
                        {"name": "impressions", "values": [{"value": 1100}]},
                    ]
                },
            )
        return httpx.Response(200, json={"like_count": 31, "comments_count": 4})

    async def scenario() -> None:
        client = MetaGraphClient(
            "instagram", _live(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            metrics = await client.fetch_post_metrics(
                account=SocialAccount(
                    id="ig-1", platform="instagram", display_name="ig", external_id="ig-9"
                ),
                tokens=_tokens(),
                external_post_id="media-9",
            )
            assert metrics["like_count"] == 31
            assert metrics["reach"] == 800
            assert metrics["impressions"] == 1100
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_x_post_metrics(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": "t1",
                    "public_metrics": {
                        "like_count": 10,
                        "retweet_count": 2,
                        "reply_count": 1,
                        "quote_count": 0,
                        "impression_count": 500,
                    },
                }
            },
        )

    async def scenario() -> None:
        client = XClient(_live(tmp_path), transport=httpx.MockTransport(handler))
        try:
            metrics = await client.fetch_post_metrics(
                account=SocialAccount(
                    id="x-1", platform="x", display_name="X", external_id="1"
                ),
                tokens=_tokens(),
                external_post_id="t1",
            )
            assert metrics["impression_count"] == 500
            assert metrics["like_count"] == 10
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_youtube_post_metrics(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "statistics": {
                            "viewCount": "1234",
                            "likeCount": "56",
                            "commentCount": "7",
                            "favoriteCount": "0",
                        }
                    }
                ]
            },
        )

    async def scenario() -> None:
        client = YouTubeClient(_live(tmp_path), transport=httpx.MockTransport(handler))
        try:
            metrics = await client.fetch_post_metrics(
                account=SocialAccount(
                    id="yt-1",
                    platform="youtube",
                    account_type="channel",
                    display_name="YT",
                    external_id="UC1",
                ),
                tokens=_tokens(),
                external_post_id="vid1",
            )
            assert metrics == {
                "viewCount": 1234,
                "likeCount": 56,
                "commentCount": 7,
                "favoriteCount": 0,
            }
        finally:
            await client.aclose()

    asyncio.run(scenario())
