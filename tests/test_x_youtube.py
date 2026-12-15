"""X integration: OAuth 2.0 PKCE, text/image/video publishing, error mapping."""

from __future__ import annotations

import asyncio
import base64
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    ConfigurationRequiredError,
    SocialAuthError,
    SocialRateLimitError,
)
from fillip_content.integrations.social.base import build_social_client
from fillip_content.integrations.social.x import XClient
from fillip_content.schemas.social import SocialAccount, SocialPostDraft


def _settings(tmp_path, **overrides) -> Settings:
    values = {
        "anthropic_api_key": "test-key",
        "social_mode": "live",
        "x_client_id": "x-client-id",
        "x_client_secret": "x-client-secret",
        "x_redirect_uri": "http://127.0.0.1:8765/callback",
        "youtube_client_id": "yt-client-id",
        "youtube_client_secret": "yt-client-secret",
        "youtube_redirect_uri": "http://127.0.0.1:8765/callback",
        "social_store_path": str(tmp_path / "social.json"),
        "social_token_key": "test-token-key",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def _account() -> SocialAccount:
    return SocialAccount(
        id="x-1",
        platform="x",
        display_name="Fillip",
        external_id="12345",
        username="FillipTech",
    )


from fillip_content.integrations.social.base import OAuthTokens


def _tokens() -> OAuthTokens:
    return OAuthTokens(access_token="x-access", refresh_token="x-refresh")


def test_x_authorization_url_uses_pkce(tmp_path) -> None:
    client = XClient(_settings(tmp_path))
    verifier, challenge = client.pkce_pair("state-1")
    url = client.authorization_url(
        redirect_uri="http://127.0.0.1:8765/callback",
        state="state-1",
        scopes=client.default_scopes("person"),
        code_challenge=challenge,
    )
    parsed = parse_qs(urlparse(url).query)
    assert parsed["response_type"][0] == "code"
    assert parsed["code_challenge"][0] == challenge
    assert parsed["code_challenge_method"][0] == "S256"
    assert "tweet.write" in parsed["scope"][0]
    assert "offline.access" in parsed["scope"][0]
    assert verifier


def test_x_oauth_and_text_publish(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/2/oauth2/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "x-access",
                    "refresh_token": "x-refresh",
                    "expires_in": 7200,
                    "scope": "tweet.read tweet.write users.read media.write offline.access",
                    "token_type": "bearer",
                },
            )
        if request.url.path == "/2/users/me":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "12345",
                        "name": "Fillip Technologies",
                        "username": "FillipTech",
                    }
                },
            )
        if request.url.path == "/2/tweets":
            return httpx.Response(201, json={"data": {"id": "tweet-999"}})
        return httpx.Response(404, json={"detail": "unexpected"})

    async def scenario() -> None:
        client = XClient(_settings(tmp_path), transport=httpx.MockTransport(handler))
        try:
            verifier, challenge = client.pkce_pair("state-9")
            client.authorization_url(
                redirect_uri="http://127.0.0.1:8765/callback",
                state="state-9",
                code_challenge=challenge,
            )
            tokens = await client.exchange_code(
                code="oauth-code",
                redirect_uri="http://127.0.0.1:8765/callback",
                code_verifier=verifier,
            )
            assert tokens.access_token == "x-access"
            assert tokens.refresh_token == "x-refresh"

            identities = await client.fetch_identities(tokens)
            assert identities[0].external_id == "12345"
            assert identities[0].username == "FillipTech"

            draft = SocialPostDraft(
                platform="x",
                account_id="x-1",
                caption="AI automation, minus the hype.",
                hashtags=["AI"],
            )
            result = await client.publish(
                account=_account(), tokens=tokens, draft=draft
            )
            assert result.external_post_id == "tweet-999"
            assert result.url == "https://x.com/FillipTech/status/tweet-999"
        finally:
            await client.aclose()

    asyncio.run(scenario())

    token_req = next(r for r in seen if r.url.path == "/2/oauth2/token")
    expected_basic = "Basic " + base64.b64encode(b"x-client-id:x-client-secret").decode()
    assert token_req.headers["authorization"] == expected_basic
    body = parse_qs(token_req.content.decode())
    assert body["grant_type"][0] == "authorization_code"
    assert body["code_verifier"][0]
    tweet_req = next(r for r in seen if r.url.path == "/2/tweets")
    payload = json.loads(tweet_req.content)
    assert payload["text"].startswith("AI automation")
    assert "#AI" in payload["text"]


def test_x_image_upload_is_chunked(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "images.example":
            return httpx.Response(
                200,
                content=b"\x89PNG" + b"0" * 64,
                headers={"content-type": "image/png"},
            )
        if request.url.path == "/2/media/upload":
            if b"INIT" in request.content:
                return httpx.Response(202, json={"data": {"media_id_string": "media-7"}})
            if b"FINALIZE" in request.content:
                return httpx.Response(
                    201, json={"data": {"media_id_string": "media-7", "processing_info": {"state": "succeeded"}}}
                )
            return httpx.Response(204)
        if request.url.path == "/2/tweets":
            return httpx.Response(201, json={"data": {"id": "tweet-1000"}})
        return httpx.Response(404, json={"detail": "unexpected"})

    async def scenario() -> None:
        client = XClient(_settings(tmp_path), transport=httpx.MockTransport(handler))
        try:
            draft = SocialPostDraft(
                platform="x",
                account_id="x-1",
                caption="Launch day.",
                image_url="https://images.example/launch.png",
            )
            result = await client.publish(
                account=_account(), tokens=_tokens(), draft=draft
            )
            assert result.external_post_id == "tweet-1000"
        finally:
            await client.aclose()

    asyncio.run(scenario())
    tweet_req = next(r for r in seen if r.url.path == "/2/tweets")
    payload = json.loads(tweet_req.content)
    assert payload["media"]["media_ids"] == ["media-7"]


def test_x_rejects_image_and_video_together(tmp_path) -> None:
    async def scenario() -> None:
        client = XClient(_settings(tmp_path))
        try:
            with pytest.raises(Exception, match="either an image or a video"):
                await client.publish(
                    account=_account(),
                    tokens=_tokens(),
                    draft=SocialPostDraft(
                        platform="x",
                        account_id="x-1",
                        caption="Both.",
                        image_url="https://example.com/a.png",
                        video_url="https://example.com/a.mp4",
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_x_exchange_requires_verifier(tmp_path) -> None:
    async def scenario() -> None:
        client = XClient(_settings(tmp_path))
        try:
            with pytest.raises(SocialAuthError, match="PKCE"):
                await client.exchange_code(
                    code="c", redirect_uri="http://127.0.0.1:8765/callback"
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_x_rate_limit_is_reported(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"title": "Too Many Requests"})

    async def scenario() -> None:
        client = XClient(_settings(tmp_path), transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(SocialRateLimitError):
                await client.publish(
                    account=_account(),
                    tokens=_tokens(),
                    draft=SocialPostDraft(
                        platform="x", account_id="x-1", caption="Hi"
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_x_factory_requires_credentials(tmp_path) -> None:
    settings = _settings(tmp_path, x_client_id="", x_client_secret="")
    with pytest.raises(ConfigurationRequiredError, match="X_CLIENT_ID"):
        build_social_client("x", settings)


def test_x_factory_builds_with_credentials(tmp_path) -> None:
    client = build_social_client("x", _settings(tmp_path))
    assert isinstance(client, XClient)


# --------------------------------------------------------------------- YouTube

from fillip_content.integrations.social.youtube import YouTubeClient


def _yt_account() -> SocialAccount:
    return SocialAccount(
        id="yt-1",
        platform="youtube",
        account_type="channel",
        display_name="Fillip Technologies",
        external_id="UC123",
        username="@FillipTech",
    )


def test_youtube_oauth_and_resumable_upload(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "videos.example":
            return httpx.Response(
                200, content=b"fake-video-bytes", headers={"content-type": "video/mp4"}
            )
        if request.url.path == "/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "yt-access",
                    "refresh_token": "yt-refresh",
                    "expires_in": 3600,
                    "scope": "https://www.googleapis.com/auth/youtube.upload",
                    "token_type": "Bearer",
                },
            )
        if request.url.path.endswith("/channels"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "UC123",
                            "snippet": {
                                "title": "Fillip Technologies",
                                "customUrl": "@FillipTech",
                            },
                        }
                    ]
                },
            )
        if "upload" in request.url.path and request.method == "POST":
            return httpx.Response(
                200, headers={"Location": "https://upload.example/session-1"}
            )
        if request.url.host == "upload.example":
            return httpx.Response(201, json={"id": "vid-42"})
        return httpx.Response(404, json={"error": {"message": "unexpected"}})

    async def scenario() -> None:
        client = YouTubeClient(
            _settings(tmp_path), transport=httpx.MockTransport(handler)
        )
        try:
            url = client.authorization_url(
                redirect_uri="http://127.0.0.1:8765/callback", state="st-1"
            )
            parsed = parse_qs(urlparse(url).query)
            assert parsed["access_type"][0] == "offline"
            assert parsed["prompt"][0] == "consent"
            assert "youtube.upload" in parsed["scope"][0]

            tokens = await client.exchange_code(
                code="yt-code", redirect_uri="http://127.0.0.1:8765/callback"
            )
            assert tokens.access_token == "yt-access"

            identities = await client.fetch_identities(tokens, account_type="channel")
            assert identities[0].external_id == "UC123"
            assert identities[0].account_type == "channel"

            draft = SocialPostDraft(
                platform="youtube",
                account_id="yt-1",
                title="AI Automation in Practice",
                caption="A practical walkthrough.",
                description="Full description with details.",
                hashtags=["AI", "automation"],
                video_url="https://videos.example/demo.mp4",
                visibility="public",
            )
            result = await client.publish(
                account=_yt_account(), tokens=tokens, draft=draft
            )
            assert result.external_post_id == "vid-42"
            assert result.url == "https://www.youtube.com/watch?v=vid-42"
        finally:
            await client.aclose()

    asyncio.run(scenario())

    init_req = next(
        r
        for r in seen
        if "upload" in r.url.path and r.url.host == "www.googleapis.com"
    )
    assert init_req.url.params["uploadType"] == "resumable"
    assert init_req.headers["x-upload-content-type"] == "video/mp4"
    meta = json.loads(init_req.content)
    assert meta["snippet"]["title"] == "AI Automation in Practice"
    assert meta["snippet"]["categoryId"] == "28"
    assert meta["status"]["privacyStatus"] == "public"
    put_req = next(r for r in seen if r.url.host == "upload.example")
    assert put_req.method == "PUT"
    assert put_req.content == b"fake-video-bytes"


def test_youtube_requires_video(tmp_path) -> None:
    async def scenario() -> None:
        client = YouTubeClient(_settings(tmp_path))
        try:
            with pytest.raises(Exception, match="requires a video_url"):
                await client.publish(
                    account=_yt_account(),
                    tokens=_tokens(),
                    draft=SocialPostDraft(
                        platform="youtube",
                        account_id="yt-1",
                        title="Only an image",
                        caption="No video here.",
                        image_url="https://example.com/thumb.png",
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_youtube_factory_requires_credentials(tmp_path) -> None:
    settings = _settings(tmp_path, youtube_client_id="", youtube_client_secret="")
    with pytest.raises(ConfigurationRequiredError, match="YOUTUBE_CLIENT_ID"):
        build_social_client("youtube", settings)
