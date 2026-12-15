"""Mock CMS CRUD/publishing and live adapter error handling."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    CMSAuthError,
    CMSNotFoundError,
    CMSRequestError,
    ConfigurationRequiredError,
)
from fillip_content.integrations.cms.fillip_nextjs.client import FillipNextjsCMSClient
from fillip_content.integrations.cms.mock.client import MockCMSClient
from fillip_content.schemas.blog import Blog


def _blog() -> Blog:
    return Blog(
        title="Hello World",
        slug="hello-world",
        body_markdown="# Hello\n\nA body.",
        focus_keyword="hello world",
    )


def _mock_settings(tmp_path, **overrides) -> Settings:
    return Settings(
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        _env_file=None,
        **overrides,
    )


def _live_settings() -> Settings:
    return Settings(
        cms_mode="live",
        fillip_cms_base_url="https://cms.example.com",
        fillip_cms_api_key="secret",
        _env_file=None,
    )


def test_mock_create_get_list_and_persistence(tmp_path) -> None:
    async def scenario() -> None:
        settings = _mock_settings(tmp_path)
        client = MockCMSClient(settings)
        created = await client.create_blog(_blog(), idempotency_key="key-1")
        assert created.id.startswith("mock_")
        assert created.status == "draft"
        assert created.simulated is True
        assert created.url.startswith("https://mock.fillip.local/blog/")

        repeated = await client.create_blog(_blog(), idempotency_key="key-1")
        assert repeated.id == created.id

        fetched = await client.get_blog(created.id)
        assert fetched.title == "Hello World"

        page = await client.list_blogs()
        assert page.total == 1
        assert page.items[0].id == created.id

        second = await client.create_blog(_blog())
        assert second.slug == "hello-world-2"

        # Persistence across instances (JSON store on disk)
        reloaded = MockCMSClient(settings)
        assert (await reloaded.get_blog(created.id)).title == "Hello World"

        with pytest.raises(CMSNotFoundError):
            await client.get_blog("missing")

    asyncio.run(scenario())


def test_mock_update_and_publish_rules(tmp_path) -> None:
    async def scenario() -> None:
        client = MockCMSClient(_mock_settings(tmp_path))
        created = await client.create_blog(_blog())

        updated = await client.update_blog(created.id, {"title": "Updated title"})
        assert updated.title == "Updated title"
        assert updated.status == "draft"

        with pytest.raises(CMSRequestError, match="cannot be updated"):
            await client.update_blog(created.id, {"status": "published"})

        published = await client.publish_blog(created.id)
        assert published.status == "published"
        assert published.simulated is True
        assert published.cms_mode == "mock"
        assert published.url == "https://mock.fillip.local/blog/hello-world"
        assert "not a real Fillip" in published.message

        duplicate = await client.publish_blog(created.id)
        assert duplicate.url == published.url
        assert "duplicate" in duplicate.message.lower()

        page = await client.list_blogs(status="published")
        assert page.total == 1
        assert page.items[0].status == "published"

    asyncio.run(scenario())


def test_mock_media_upload_validation(tmp_path) -> None:
    async def scenario() -> None:
        client = MockCMSClient(_mock_settings(tmp_path))
        asset = await client.upload_media(
            filename="image.png",
            content=b"\x89PNG\r\n\x1a\nfake",
            mime_type="image/png",
            alt_text="Alt text",
        )
        assert asset.simulated is True
        assert asset.url.endswith(".png")
        assert asset.alt_text == "Alt text"

        with pytest.raises(CMSRequestError, match="Images only"):
            await client.upload_media(
                filename="file.txt", content=b"x", mime_type="text/plain"
            )
        with pytest.raises(CMSRequestError, match="empty"):
            await client.upload_media(
                filename="image.png", content=b"", mime_type="image/png"
            )

    asyncio.run(scenario())


def test_live_client_requires_configuration() -> None:
    settings = Settings(
        cms_mode="live",
        fillip_cms_base_url="",
        fillip_cms_api_key="",
        _env_file=None,
    )
    with pytest.raises(ConfigurationRequiredError):
        FillipNextjsCMSClient(settings)


def test_live_client_auth_failure_is_explicit() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": "unauthorized"})

        client = FillipNextjsCMSClient(
            _live_settings(), transport=httpx.MockTransport(handler)
        )
        with pytest.raises(CMSAuthError, match="rejected authentication"):
            await client.get_blog("blog-1")
        with pytest.raises(CMSAuthError, match="FILLIP_CMS_API_KEY"):
            await client.get_blog("blog-1")
        await client.aclose()

    asyncio.run(scenario())


def test_live_client_create_sends_auth_payload_and_idempotency() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["authorization"] = request.headers.get("authorization")
            captured["idempotency"] = request.headers.get("idempotency-key")
            payload = json.loads(request.content)
            captured["payload"] = dict(payload)
            payload.update(
                {
                    "id": "blog-1",
                    "status": "draft",
                    "url": "https://cms.example.com/blog/hello-world",
                }
            )
            return httpx.Response(201, json=payload)

        client = FillipNextjsCMSClient(
            _live_settings(), transport=httpx.MockTransport(handler)
        )
        created = await client.create_blog(_blog(), idempotency_key="create-1")
        assert created.id == "blog-1"
        assert created.simulated is False
        assert captured["authorization"] == "Bearer secret"
        assert captured["idempotency"] == "create-1"
        assert captured["payload"]["title"] == "Hello World"
        assert "status" not in captured["payload"]
        await client.aclose()

    asyncio.run(scenario())


def test_live_client_publish_and_server_error() -> None:
    async def scenario() -> None:
        def publish_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "id": "blog-1",
                    "status": "published",
                    "url": "https://fillip.example/blog/hello-world",
                    "published_at": "2026-01-01T00:00:00Z",
                },
            )

        client = FillipNextjsCMSClient(
            _live_settings(), transport=httpx.MockTransport(publish_handler)
        )
        result = await client.publish_blog("blog-1")
        assert result.status == "published"
        assert result.simulated is False
        assert result.cms_mode == "live"
        assert result.url.endswith("/hello-world")
        await client.aclose()

        def error_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="upstream failed")

        failing = FillipNextjsCMSClient(
            _live_settings(), transport=httpx.MockTransport(error_handler)
        )
        with pytest.raises(CMSRequestError, match="HTTP 500"):
            await failing.get_blog("blog-1")
        await failing.aclose()

    asyncio.run(scenario())
