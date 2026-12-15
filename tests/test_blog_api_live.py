"""Live Fillip CMS adapter tests against the BLOG_API.md REST contract.

Every HTTP call is mocked with `httpx.MockTransport`. No real publishing,
deletion or network request is ever made.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import (
    CMSAuthError,
    CMSConflictError,
    CMSNotFoundError,
    CMSRateLimitError,
    CMSRequestError,
    ConfigurationRequiredError,
    ContentValidationError,
)
from fillip_content.integrations.cms.fillip_nextjs.client import FillipNextjsCMSClient
from fillip_content.mcp.server import create_server
from fillip_content.schemas.blog import Blog, BlogInput
from fillip_content.services.blog_service import BlogService
from fillip_content.services.validation_service import ValidationService

BASE = "https://cms.fillip.test"
API = "/api/integrations/blogs"


def _settings(**overrides) -> Settings:
    values = dict(
        cms_mode="live",
        fillip_cms_base_url=BASE,
        fillip_cms_api_key="secret-key",
        fillip_cms_timeout_seconds=5,
        _env_file=None,
    )
    values.update(overrides)
    return Settings(**values)


def _post(**overrides) -> dict:
    post = {
        "slug": "hello-world",
        "title": "Hello World",
        "excerpt": "An intro.",
        "content": "<h2>Intro</h2><p>Body.</p>",
        "featuredImage": "",
        "author": "Fillip Technologies",
        "publishedAt": "2026-12-15T00:00:00.000Z",
        "updatedAt": "2026-12-15T00:00:00.000Z",
        "readingTime": "5 min",
        "category": "Web Development",
        "tags": ["nextjs", "seo"],
        "seo": {
            "title": "Hello World",
            "description": "An intro.",
            "keywords": "nextjs, seo",
        },
        "published": False,
        "url": f"https://site.test/blog/hello-world",
    }
    post.update(overrides)
    return post


def _client(handler, *, sleep=None) -> FillipNextjsCMSClient:
    return FillipNextjsCMSClient(
        _settings(),
        transport=httpx.MockTransport(handler),
        sleep=sleep,
    )


def test_create_blog_is_a_draft_with_html_content() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["path"] = request.url.path
            captured["auth"] = request.headers.get("authorization")
            captured["idempotency"] = request.headers.get("idempotency-key")
            captured["payload"] = json.loads(request.content)
            return httpx.Response(201, json={"ok": True, "post": _post()})

        client = _client(handler)
        blog = Blog(
            title="Hello World",
            slug="hello-world",
            body_markdown="# Hello\n\nA **bold** paragraph.",
            content_format="markdown",
        )
        created = await client.create_blog(blog, idempotency_key="create-1")

        assert captured["method"] == "POST"
        assert captured["path"] == API
        assert captured["auth"] == "Bearer secret-key"
        assert captured["idempotency"] == "create-1"
        assert captured["payload"]["published"] is False
        assert captured["payload"]["content"] == (
            "<h1>Hello</h1>\n<p>A <strong>bold</strong> paragraph.</p>"
        )
        assert created.slug == "hello-world"
        assert created.simulated is False
        assert created.status == "draft"
        await client.aclose()

    asyncio.run(scenario())


def test_list_blogs_pagination_and_filters() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["params"] = dict(request.url.params)
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "count": 1,
                    "total": 7,
                    "page": 2,
                    "limit": 3,
                    "has_more": True,
                    "posts": [
                        {
                            "slug": "hello-world",
                            "title": "Hello World",
                            "excerpt": "An intro.",
                            "category": "Web Development",
                            "published": True,
                            "publishedAt": "2026-12-15T00:00:00.000Z",
                            "updatedAt": "2026-12-15T00:00:00.000Z",
                        }
                    ],
                },
            )

        client = _client(handler)
        page = await client.list_blogs(status="published", limit=3, offset=3)
        assert captured["params"] == {"page": "2", "limit": "3", "published": "true"}
        assert page.total == 7
        assert page.limit == 3
        assert page.offset == 3
        assert page.items[0].slug == "hello-world"
        assert page.items[0].status == "published"
        assert page.items[0].simulated is False
        await client.aclose()

    asyncio.run(scenario())


def test_get_blog_by_slug_preserves_html() -> None:
    async def scenario() -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["path"] = request.url.path
            html = "<h2>Intro</h2><ul><li>One</li></ul><blockquote>Quote</blockquote>"
            return httpx.Response(200, json={"ok": True, "post": _post(content=html)})

        client = _client(handler)
        blog = await client.get_blog("hello-world")
        assert seen["path"] == f"{API}/hello-world"
        assert blog.body_markdown == (
            "<h2>Intro</h2><ul><li>One</li></ul><blockquote>Quote</blockquote>"
        )
        assert blog.content_format == "html"
        assert blog.meta_title == "Hello World"
        assert blog.seo_keywords == "nextjs, seo"
        assert blog.reading_time == "5 min"
        await client.aclose()

    asyncio.run(scenario())


def test_partial_update_only_sends_requested_fields() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["payload"] = json.loads(request.content)
            post = _post(content="<h2>Updated</h2><p>New body.</p>", title="Untouched")
            return httpx.Response(200, json={"ok": True, "post": post})

        client = _client(handler)
        updated = await client.update_blog(
            "hello-world",
            {"body_markdown": "<h2>Updated</h2><p>New body.</p>", "tags": ["a", "b"]},
        )
        assert captured["method"] == "PATCH"
        assert captured["payload"] == {
            "content": "<h2>Updated</h2><p>New body.</p>",
            "tags": ["a", "b"],
        }
        assert "title" not in captured["payload"]
        assert updated.title == "Untouched"
        await client.aclose()

    asyncio.run(scenario())


def test_publish_and_unpublish() -> None:
    async def scenario() -> None:
        seen: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(
                {"path": request.url.path, "payload": json.loads(request.content)}
            )
            published = json.loads(request.content)["published"]
            post = _post(published=published)
            return httpx.Response(200, json={"ok": True, "post": post})

        client = _client(handler)
        published = await client.publish_blog("hello-world", published=True)
        unpublish = await client.publish_blog("hello-world", published=False)

        assert seen[0]["path"] == f"{API}/hello-world/publish"
        assert seen[0]["payload"] == {"published": True}
        assert seen[1]["payload"] == {"published": False}
        assert published.status == "published"
        assert published.simulated is False
        assert published.cms_mode == "live"
        assert unpublish.status == "unpublished"
        await client.aclose()

    asyncio.run(scenario())


def test_delete_requires_explicit_confirmation_at_service_layer(runtime: Runtime) -> None:
    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(
            BlogInput(title="Delete me", body_markdown="# Delete me\n\nBody.")
        )
        with pytest.raises(ContentValidationError, match="permanent"):
            await runtime.blog_service.delete_blog(blog.id)
        # The post still exists after an unconfirmed attempt.
        assert (await runtime.blog_service.get_blog(blog.id)).id == blog.id

        result = await runtime.blog_service.delete_blog(blog.id, confirm=True)
        assert result.deleted is True
        assert result.simulated is True
        with pytest.raises(CMSNotFoundError):
            await runtime.blog_service.get_blog(blog.id)

    asyncio.run(scenario())


def test_delete_tool_requires_confirmation(runtime: Runtime) -> None:
    async def scenario() -> None:
        server = create_server(runtime=runtime)
        blog = await runtime.blog_service.save_draft(
            BlogInput(title="Tool delete", body_markdown="# Tool delete\n\nBody.")
        )
        with pytest.raises(ToolError, match="permanent"):
            await server.call_tool("delete_blog", {"blog_id": blog.id})
        result = await server.call_tool(
            "delete_blog", {"blog_id": blog.id, "confirm": True}
        )
        assert result.is_error is False
        assert result.structured_content["deleted"] is True

    asyncio.run(scenario())


def test_duplicate_slug_is_a_conflict() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(409, json={"error": 'A blog with slug "x" already exists.'})

        client = _client(handler)
        with pytest.raises(CMSConflictError, match="already exists"):
            await client.create_blog(Blog(title="X", slug="x"))
        await client.aclose()

    asyncio.run(scenario())


def test_missing_blog_is_not_found() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"error": "Unknown blog"})

        client = _client(handler)
        with pytest.raises(CMSNotFoundError):
            await client.get_blog("missing")
        await client.aclose()

    asyncio.run(scenario())


def test_invalid_api_key_is_an_auth_error() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": "Invalid API key"})

        client = _client(handler)
        with pytest.raises(CMSAuthError, match="FILLIP_CMS_API_KEY"):
            await client.list_blogs()
        await client.aclose()

    asyncio.run(scenario())


def test_rate_limit_respects_retry_after() -> None:
    async def scenario() -> None:
        calls = {"count": 0}
        delays: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            delays.append(seconds)

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(
                    429, headers={"Retry-After": "2"}, json={"error": "slow down"}
                )
            return httpx.Response(200, json={"ok": True, "post": _post()})

        client = _client(handler, sleep=fake_sleep)
        blog = await client.get_blog("hello-world")
        assert delays == [2.0]
        assert calls["count"] == 2
        assert blog.slug == "hello-world"
        await client.aclose()

    asyncio.run(scenario())


def test_rate_limit_without_retries_raises() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                429, headers={"Retry-After": "30"}, json={"error": "rate limited"}
            )

        client = FillipNextjsCMSClient(
            _settings(fillip_cms_max_retries=0),
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(CMSRateLimitError) as excinfo:
            await client.get_blog("hello-world")
        assert excinfo.value.retry_after == 30
        await client.aclose()

    asyncio.run(scenario())


def test_network_timeout_is_explicit() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=request)

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="timed out"):
            await client.get_blog("hello-world")
        await client.aclose()

    asyncio.run(scenario())


def test_invalid_json_response_is_explicit() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>not json</html>")

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="non-JSON"):
            await client.get_blog("hello-world")
        await client.aclose()

    asyncio.run(scenario())


def test_live_mode_never_falls_back_to_mock() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="upstream failed")

        client = _client(handler)
        assert client.mode == "live"
        with pytest.raises(CMSRequestError, match="HTTP 500"):
            await client.get_blog("hello-world")
        await client.aclose()

    asyncio.run(scenario())


def test_live_image_upload_is_reported_as_blocked() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("upload_media must not make a request")

        client = _client(handler)
        with pytest.raises(ConfigurationRequiredError, match="admin_session"):
            await client.upload_media(
                filename="image.png", content=b"data", mime_type="image/png"
            )
        await client.aclose()

    asyncio.run(scenario())


def test_mock_mode_regression_create_publish_unpublish_delete(runtime: Runtime) -> None:
    async def scenario() -> None:
        cms = runtime.cms
        blog = await cms.create_blog(
            Blog(title="Mock regression", slug="mock-regression", body_markdown="# Mock")
        )
        assert blog.simulated is True
        assert blog.status == "draft"

        page = await cms.list_blogs(status="draft", limit=10)
        assert any(item.slug == blog.slug for item in page.items)

        published = await cms.publish_blog(blog.id)
        assert published.status == "published"
        assert published.simulated is True

        unpublished = await cms.publish_blog(blog.id, published=False)
        assert unpublished.status == "unpublished"
        assert (await cms.get_blog(blog.id)).status == "draft"

        slug = await cms.delete_blog(blog.id)
        assert slug == blog.slug
        with pytest.raises(CMSNotFoundError):
            await cms.get_blog(blog.id)

    asyncio.run(scenario())


def test_update_rejects_server_owned_fields() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no request should be made")

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="cannot be updated"):
            await client.update_blog("hello-world", {"status": "published"})
        await client.aclose()

    asyncio.run(scenario())


def test_blog_service_is_constructible_with_live_client() -> None:
    """The service can drive the live client without any mock fallback."""
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(201, json={"ok": True, "post": _post()})

        settings = _settings()
        cms = FillipNextjsCMSClient(
            settings, transport=httpx.MockTransport(handler)
        )
        # A minimal service instance only needs the CMS and validation for create.
        service = BlogService(
            settings,
            cms,
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            ValidationService(settings),
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
        )
        created = await service.create_blog(
            BlogInput(title="Hello World", body_markdown="<p>Body.</p>", content_format="html")
        )
        assert created.slug == "hello-world"
        assert created.simulated is False
        await cms.aclose()

    asyncio.run(scenario())
