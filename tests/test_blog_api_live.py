"""Live Fillip CMS adapter tests against the MCP-BLOG-API.md contract.

Every HTTP call is mocked with `httpx.MockTransport`. No real publishing,
deletion, upload or network request is ever made.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from conftest import FakeClaude, article_body
from mcp.server.mcpserver.exceptions import ToolError

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import (
    CMSAuthError,
    CMSConflictError,
    CMSNotFoundError,
    CMSRateLimitError,
    CMSRequestError,
    CMSValidationError,
    ContentValidationError,
    FillipError,
)
from fillip_content.integrations.cms.fillip_nextjs.client import FillipNextjsCMSClient
from fillip_content.mcp.server import create_server
from fillip_content.schemas.blog import Blog, BlogInput, BlogPatch
from fillip_content.services.blog_service import BlogService
from fillip_content.services.validation_service import ValidationService

BASE = "https://www.filliptechnologies.com/api/integrations/blogs"
API_PATH = "/api/integrations/blogs"


def _settings(**overrides) -> Settings:
    values = dict(
        cms_mode="live",
        fillip_cms_base_url=BASE,
        fillip_cms_api_key="test-placeholder-key",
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
        "featuredImage": "https://www.filliptechnologies.com/uploads/featured.png",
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
        "url": "https://www.filliptechnologies.com/blog/hello-world",
    }
    post.update(overrides)
    return post


def _blog(**overrides) -> Blog:
    values = dict(
        title="Hello World",
        slug="hello-world",
        body_markdown="# Hello\n\nA body.",
    )
    values.update(overrides)
    return Blog(**values)


def _client(handler, *, settings: Settings | None = None, sleep=None) -> FillipNextjsCMSClient:
    return FillipNextjsCMSClient(
        settings or _settings(),
        transport=httpx.MockTransport(handler),
        sleep=sleep,
    )


def _strict_cms_handler(captures: list[dict]):
    """Mimic the live CMS schema validation and draft/publish workflow in-memory.

    Rejects explicit null values (the production HTTP 422 failure) and stores
    all state in a local dict. No network request leaves httpx.MockTransport.
    """
    posts: dict[str, dict] = {}

    def _post_from_create(slug: str, payload: dict) -> dict:
        post = {
            "slug": slug,
            "title": payload.get("title", ""),
            "excerpt": payload.get("excerpt", ""),
            "content": payload.get("content", ""),
            "featuredImage": payload.get("featuredImage", ""),
            "author": payload.get("author", ""),
            "category": payload.get("category", ""),
            "tags": payload.get("tags", []),
            "readingTime": payload.get("readingTime", ""),
            "seo": {
                "title": payload.get("seoTitle", ""),
                "description": payload.get("seoDescription", ""),
                "keywords": payload.get("seoKeywords", ""),
            },
            "published": bool(payload.get("published", False)),
            "updatedAt": "2026-12-17T10:00:00.000Z",
        }
        if post["published"]:
            post["publishedAt"] = "2026-12-17T10:00:00.000Z"
            post["url"] = f"https://www.filliptechnologies.com/blog/{slug}"
        return post

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content) if request.content else None
        captures.append(
            {"method": request.method, "path": request.url.path, "payload": payload}
        )
        if isinstance(payload, dict):
            for key, value in payload.items():
                if value is None:
                    return httpx.Response(
                        422,
                        json={
                            "error": f"{key}: Invalid input: expected string, "
                            "received null"
                        },
                    )
                if key in ("publishedAt", "updatedAt") and not isinstance(value, str):
                    return httpx.Response(
                        422,
                        json={"error": f"{key}: Invalid input: expected string"},
                    )
        path = request.url.path
        if request.method == "POST" and path == API_PATH:
            slug = str(payload["slug"])
            post = _post_from_create(slug, payload)
            posts[slug] = post
            return httpx.Response(201, json={"ok": True, "post": post})
        if request.method == "GET":
            slug = path.rsplit("/", 1)[-1]
            if slug not in posts:
                return httpx.Response(404, json={"error": "not found"})
            return httpx.Response(200, json={"ok": True, "post": posts[slug]})
        if request.method == "PATCH":
            slug = path.rsplit("/", 1)[-1]
            post = posts[slug]
            field_map = {
                "title": "title",
                "excerpt": "excerpt",
                "content": "content",
                "featuredImage": "featuredImage",
                "author": "author",
                "category": "category",
                "tags": "tags",
                "readingTime": "readingTime",
                "seoTitle": ("seo", "title"),
                "seoDescription": ("seo", "description"),
                "seoKeywords": ("seo", "keywords"),
            }
            for key, value in payload.items():
                target = field_map.get(key)
                if isinstance(target, tuple):
                    post[target[0]][target[1]] = value
                elif target:
                    post[target] = value
            post["updatedAt"] = "2026-12-17T11:00:00.000Z"
            return httpx.Response(200, json={"ok": True, "post": post})
        if request.method == "POST" and path.endswith("/publish"):
            slug = path.split("/")[-2]
            post = posts[slug]
            published = bool(payload.get("published"))
            post["published"] = published
            if published:
                post["publishedAt"] = "2026-12-17T12:00:00.000Z"
                post["updatedAt"] = "2026-12-17T12:00:00.000Z"
                post["url"] = f"https://www.filliptechnologies.com/blog/{slug}"
            else:
                post.pop("publishedAt", None)
                post["url"] = ""
            return httpx.Response(200, json={"ok": True, "post": post})
        raise AssertionError(f"unexpected request {request.method} {path}")

    return handler


def test_base_url_endpoint_construction_and_bearer_auth() -> None:
    async def scenario() -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.method == "GET" and request.url.path == API_PATH:
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "count": 0,
                        "total": 0,
                        "page": 1,
                        "limit": 20,
                        "has_more": False,
                        "posts": [],
                    },
                )
            if request.method == "GET":
                return httpx.Response(200, json={"ok": True, "post": _post()})
            if request.method == "POST" and request.url.path.endswith("/publish"):
                return httpx.Response(200, json={"ok": True, "post": _post(published=True)})
            if request.method == "POST" and request.url.path.endswith("/upload"):
                return httpx.Response(
                    200,
                    json={"ok": True, "url": "https://www.filliptechnologies.com/uploads/a.png"},
                )
            if request.method == "POST":
                return httpx.Response(201, json={"ok": True, "post": _post()})
            if request.method == "PATCH":
                return httpx.Response(200, json={"ok": True, "post": _post()})
            if request.method == "DELETE":
                return httpx.Response(200, json={"ok": True, "slug": "hello-world"})
            raise AssertionError(f"unexpected request {request.method} {request.url}")

        client = _client(handler)
        await client.list_blogs()
        await client.get_blog("hello-world")
        await client.create_blog(_blog())
        await client.update_blog("hello-world", {"title": "Changed"})
        await client.publish_blog("hello-world")
        await client.delete_blog("hello-world")
        await client.upload_media(
            filename="a.png", content=b"png-bytes", mime_type="image/png"
        )
        await client.aclose()

        expected = [
            ("GET", BASE),
            ("GET", f"{BASE}/hello-world"),
            ("POST", BASE),
            ("PATCH", f"{BASE}/hello-world"),
            ("POST", f"{BASE}/hello-world/publish"),
            ("DELETE", f"{BASE}/hello-world"),
            ("POST", f"{BASE}/upload"),
        ]
        assert [
            (r.method, str(r.url).split("?", 1)[0])
            for r in requests
        ] == expected
        assert all(r.url.path.startswith(API_PATH) for r in requests)
        assert all(str(r.url).count("/api/integrations/blogs") == 1 for r in requests)
        assert all(r.url.path != f"{API_PATH}/" for r in requests)
        assert all(
            r.headers["authorization"] == "Bearer test-placeholder-key"
            for r in requests
        )
        # JSON requests declare JSON; multipart upload lets httpx set the boundary.
        for request in requests[2:5]:
            assert request.headers["content-type"] == "application/json"
        assert requests[-1].headers["content-type"].startswith(
            "multipart/form-data; boundary="
        )

    asyncio.run(scenario())


def test_create_blog_payload_uses_exact_fields_and_html_content() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["idempotency"] = request.headers.get("idempotency-key")
            captured["content_type"] = request.headers.get("content-type")
            captured["payload"] = json.loads(request.content)
            return httpx.Response(201, json={"ok": True, "post": _post()})

        client = _client(handler)
        blog = Blog(
            title="Hello World",
            slug="hello-world",
            body_markdown="# Hello\n\nA **bold** paragraph.",
            excerpt="An intro.",
            featured_image="https://www.filliptechnologies.com/uploads/featured.png",
            author_name="Fillip Technologies",
            category="Web Development",
            tags=["nextjs", "seo"],
            reading_time="5 min",
            meta_title="Hello World SEO",
            meta_description="SEO description",
            seo_keywords="nextjs, seo",
            published_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
            updated_at=datetime(2026, 12, 16, 12, 30, tzinfo=timezone.utc),
        )
        created = await client.create_blog(blog, idempotency_key="create-1")

        assert captured["method"] == "POST"
        assert captured["url"] == BASE
        assert captured["idempotency"] == "create-1"
        assert captured["content_type"] == "application/json"
        assert captured["payload"] == {
            "title": "Hello World",
            "slug": "hello-world",
            "content": "<h1>Hello</h1>\n<p>A <strong>bold</strong> paragraph.</p>",
            "excerpt": "An intro.",
            "featuredImage": "https://www.filliptechnologies.com/uploads/featured.png",
            "author": "Fillip Technologies",
            "category": "Web Development",
            "tags": ["nextjs", "seo"],
            "readingTime": "5 min",
            "seoTitle": "Hello World SEO",
            "seoDescription": "SEO description",
            "seoKeywords": "nextjs, seo",
            "published": False,
        }
        # Server-owned timestamps are never sent on create, even when present
        # on the internal model.
        assert "publishedAt" not in captured["payload"]
        assert "updatedAt" not in captured["payload"]
        assert created.slug == "hello-world"
        assert created.simulated is False
        assert created.status == "draft"
        await client.aclose()

    asyncio.run(scenario())


def test_full_post_response_mapping_and_get_by_slug() -> None:
    async def scenario() -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True, "post": _post(published=True)})

        client = _client(handler)
        blog = await client.get_blog("hello-world")

        assert seen == {
            "method": "GET",
            "url": f"{BASE}/hello-world",
        }
        assert blog.id == "hello-world"
        assert blog.title == "Hello World"
        assert blog.slug == "hello-world"
        assert blog.excerpt == "An intro."
        assert blog.body_markdown == "<h2>Intro</h2><p>Body.</p>"
        assert blog.content_format == "html"
        assert blog.featured_image == "https://www.filliptechnologies.com/uploads/featured.png"
        assert blog.author_name == "Fillip Technologies"
        assert blog.category == "Web Development"
        assert blog.tags == ["nextjs", "seo"]
        assert blog.reading_time == "5 min"
        assert blog.meta_title == "Hello World"
        assert blog.meta_description == "An intro."
        assert blog.seo_keywords == "nextjs, seo"
        assert blog.published_at is not None
        assert blog.updated_at is not None
        assert blog.status == "published"
        assert blog.url == "https://www.filliptechnologies.com/blog/hello-world"
        assert blog.simulated is False
        await client.aclose()

    asyncio.run(scenario())


def test_list_response_mapping_handles_missing_optional_fields() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "count": 2,
                    "total": 2,
                    "page": 1,
                    "limit": 20,
                    "has_more": False,
                    "posts": [
                        {
                            "slug": "published-post",
                            "title": "Published Post",
                            "excerpt": "Summary",
                            "featuredImage": "https://www.filliptechnologies.com/uploads/p.png",
                            "author": "Fillip",
                            "category": "AI",
                            "readingTime": "4 min",
                            "published": True,
                            "publishedAt": "2026-12-15T00:00:00.000Z",
                            "updatedAt": "2026-12-16T00:00:00.000Z",
                        },
                        {
                            "slug": "draft-post",
                            "title": "Draft Post",
                            "published": False,
                        },
                    ],
                },
            )

        client = _client(handler)
        page = await client.list_blogs()
        assert page.total == 2
        assert page.limit == 20
        assert page.offset == 0
        assert [item.slug for item in page.items] == ["published-post", "draft-post"]
        first = page.items[0]
        assert first.id == "published-post"
        assert first.status == "published"
        assert first.category == "AI"
        assert first.published_at is not None
        assert first.url == ""
        assert first.simulated is False
        # List response content/tags/seo/url are absent; Blog schema still validates.
        assert page.items[1].status == "draft"
        assert page.items[1].category == ""
        await client.aclose()

    asyncio.run(scenario())


def test_list_pagination_published_filter_and_max_limit() -> None:
    async def scenario() -> None:
        captured: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(dict(request.url.params))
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
        assert captured[-1] == {"page": "2", "limit": "3", "published": "true"}
        assert page.total == 7
        assert page.limit == 3
        assert page.offset == 3
        assert page.items[0].slug == "hello-world"
        assert page.items[0].status == "published"

        await client.list_blogs(published=False, page=2, limit=500)
        assert captured[-1] == {"page": "2", "limit": "200", "published": "false"}
        await client.aclose()

    asyncio.run(scenario())


def test_list_rejects_unrepresentable_legacy_offset_without_request() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no request should be made for an invalid offset")

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="page/limit"):
            await client.list_blogs(limit=3, offset=5)
        with pytest.raises(CMSRequestError, match="Conflicting page"):
            await client.list_blogs(limit=3, offset=3, page=1)
        await client.aclose()

    asyncio.run(scenario())


def test_partial_update_patch_mapping_and_restrictions() -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["payload"] = json.loads(request.content)
            return httpx.Response(
                200, json={"ok": True, "post": _post(title="Untouched")}
            )

        client = _client(handler)
        updated = await client.update_blog(
            "hello-world",
            {
                "body_markdown": "# Updated",
                "tags": ["a", "b"],
                "meta_title": "SEO Title",
            },
        )
        assert captured["method"] == "PATCH"
        assert captured["url"] == f"{BASE}/hello-world"
        assert captured["payload"] == {
            "content": "<h1>Updated</h1>",
            "tags": ["a", "b"],
            "seoTitle": "SEO Title",
        }
        assert "title" not in captured["payload"]
        assert updated.title == "Untouched"
        await client.aclose()

    asyncio.run(scenario())


def test_update_rejects_slug_published_and_server_owned_fields() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no request should be made")

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="cannot be updated"):
            await client.update_blog("hello-world", {"status": "published"})
        with pytest.raises(CMSRequestError, match="cannot be updated"):
            await client.update_blog("hello-world", {"published": True})
        with pytest.raises(CMSRequestError, match="does not allow changing a post slug"):
            await client.update_blog("hello-world", {"slug": "new-slug"})
        await client.aclose()

    asyncio.run(scenario())


def test_publish_and_unpublish() -> None:
    async def scenario() -> None:
        seen: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            seen.append(
                {
                    "method": request.method,
                    "url": str(request.url),
                    "payload": payload,
                }
            )
            published = payload["published"]
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "post": _post(
                        published=published,
                        url=(
                            "https://www.filliptechnologies.com/blog/hello-world"
                            if published
                            else ""
                        ),
                    ),
                },
            )

        client = _client(handler)
        published = await client.publish_blog("hello-world", published=True)
        unpublish = await client.publish_blog("hello-world", published=False)

        assert seen[0] == {
            "method": "POST",
            "url": f"{BASE}/hello-world/publish",
            "payload": {"published": True},
        }
        assert seen[1]["url"] == f"{BASE}/hello-world/publish"
        assert seen[1]["payload"] == {"published": False}
        assert published.status == "published"
        assert published.simulated is False
        assert published.cms_mode == "live"
        assert unpublish.status == "unpublished"
        await client.aclose()

    asyncio.run(scenario())


def test_delete_live_client_uses_delete_slug() -> None:
    async def scenario() -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        client = _client(handler)
        slug = await client.delete_blog("hello-world")
        assert seen == {"method": "DELETE", "url": f"{BASE}/hello-world"}
        assert slug == "hello-world"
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


@pytest.mark.parametrize(
    ("filename", "mime_type", "expected_mime"),
    [
        ("image.png", "image/png", "image/png"),
        ("image.jpg", "image/jpeg", "image/jpeg"),
        ("image.jpeg", "image/jpg", "image/jpeg"),
        ("image.webp", "image/webp", "image/webp"),
        ("image.gif", "image/gif", "image/gif"),
        ("image.avif", "image/avif", "image/avif"),
    ],
)
def test_image_upload_multipart_file_field(
    filename: str, mime_type: str, expected_mime: str
) -> None:
    async def scenario() -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["content_type"] = request.headers.get("content-type", "")
            captured["body"] = request.content
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "url": "https://www.filliptechnologies.com/uploads/image-hosted.png",
                },
            )

        client = _client(handler)
        asset = await client.upload_media(
            filename=filename,
            content=b"image-data",
            mime_type=mime_type,
            alt_text="Alt text",
        )
        assert captured["method"] == "POST"
        assert captured["url"] == f"{BASE}/upload"
        assert captured["content_type"].startswith("multipart/form-data; boundary=")
        body = captured["body"]
        assert b'name="file"' in body
        assert f'filename="{filename}"'.encode() in body
        assert expected_mime.encode() in body
        assert b"image-data" in body
        assert asset.url == "https://www.filliptechnologies.com/uploads/image-hosted.png"
        assert asset.mime_type == expected_mime
        assert asset.file_size_bytes == len(b"image-data")
        assert asset.alt_text == "Alt text"
        assert asset.simulated is False
        await client.aclose()

    asyncio.run(scenario())


def test_image_upload_validates_format_size_and_response() -> None:
    async def scenario() -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(200, json={"ok": True, "url": "https://www.filliptechnologies.com/uploads/x.png"})

        client = _client(handler)
        with pytest.raises(CMSValidationError, match="Unsupported image format"):
            await client.upload_media(
                filename="file.svg", content=b"<svg/>", mime_type="image/svg+xml"
            )
        with pytest.raises(CMSValidationError, match="empty"):
            await client.upload_media(
                filename="image.png", content=b"", mime_type="image/png"
            )
        with pytest.raises(CMSValidationError, match="too large"):
            await client.upload_media(
                filename="big.png",
                content=b"x" * (5 * 1024 * 1024 + 1),
                mime_type="image/png",
            )
        assert calls["count"] == 0

        # Exactly 5 MB is accepted.
        asset = await client.upload_media(
            filename="limit.png",
            content=b"x" * (5 * 1024 * 1024),
            mime_type="image/png",
        )
        assert asset.url.endswith("x.png")
        assert calls["count"] == 1
        await client.aclose()

    asyncio.run(scenario())


def test_image_upload_missing_url_is_an_error() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True})

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="hosted image url"):
            await client.upload_media(
                filename="image.png", content=b"data", mime_type="image/png"
            )
        await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("status", "exception", "message"),
    [
        (400, CMSValidationError, "HTTP 400"),
        (401, CMSAuthError, "rejected authentication"),
        (404, CMSNotFoundError, "HTTP 404"),
        (409, CMSConflictError, "already exists"),
        (413, CMSValidationError, "too large"),
        (415, CMSValidationError, "unsupported image format"),
        (422, CMSValidationError, "validation error"),
        (429, CMSRateLimitError, "HTTP 429"),
        (500, CMSRequestError, "HTTP 500"),
        (503, CMSRequestError, "503"),
    ],
)
def test_error_status_mapping(status: int, exception: type[Exception], message: str) -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                status,
                headers={"Retry-After": "2"} if status == 429 else None,
                json={"error": "already exists" if status == 409 else "detail"},
            )

        client = _client(
            handler,
            settings=_settings(fillip_cms_max_retries=0),
        )
        with pytest.raises(exception, match=message) as exc_info:
            await client.get_blog("hello-world")
        if status == 429:
            assert exc_info.value.retry_after == 2  # type: ignore[attr-defined]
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


def test_minimal_list_response_shape_is_supported() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "count": 1,
                    "total": 1,
                    "page": 1,
                    "limit": 20,
                    "has_more": False,
                    "posts": [{"slug": "only-slug", "title": "Only Slug", "published": False}],
                },
            )

        client = _client(handler)
        page = await client.list_blogs()
        assert page.total == 1
        assert page.items[0].slug == "only-slug"
        assert page.items[0].url == ""
        await client.aclose()

    asyncio.run(scenario())


def test_non_json_response_is_explicit() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>not json</html>")

        client = _client(handler)
        with pytest.raises(CMSRequestError, match="non-JSON"):
            await client.get_blog("hello-world")
        await client.aclose()

    asyncio.run(scenario())


def test_timeout_does_not_automatically_retry_mutating_requests() -> None:
    async def scenario() -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            raise httpx.ReadTimeout("timed out", request=request)

        client = _client(
            handler,
            settings=_settings(fillip_cms_max_retries=3),
        )
        with pytest.raises(CMSRequestError, match="timed out") as exc_info:
            await client.create_blog(_blog())
        assert calls["count"] == 1
        assert "may have been processed" in str(exc_info.value)
        await client.aclose()

    asyncio.run(scenario())


def test_errors_never_expose_the_api_key() -> None:
    async def scenario() -> None:
        secret = "very-secret-placeholder-key"
        settings = _settings(fillip_cms_api_key=secret, fillip_cms_max_retries=0)

        for status in (401, 500, 503):
            def handler(request: httpx.Request, code: int = status) -> httpx.Response:
                # Simulate an upstream that echoes the credential back.
                return httpx.Response(
                    code,
                    json={"error": f"upstream rejected Bearer {secret}"},
                )

            client = _client(handler, settings=settings)
            with pytest.raises(FillipError) as exc_info:
                await client.get_blog("hello-world")
            assert secret not in str(exc_info.value)
            await client.aclose()

        def ok_false_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"ok": False, "error": f"invalid Bearer {secret}"},
            )

        envelope = _client(ok_false_handler, settings=settings)
        with pytest.raises(FillipError) as exc_info:
            await envelope.get_blog("hello-world")
        assert secret not in str(exc_info.value)
        with pytest.raises(FillipError) as exc_info:
            await envelope.upload_media(
                filename="image.png", content=b"data", mime_type="image/png"
            )
        assert secret not in str(exc_info.value)
        await envelope.aclose()

    asyncio.run(scenario())


def test_base_url_trailing_slash_is_not_duplicated() -> None:
    async def scenario() -> None:
        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(str(request.url))
            return httpx.Response(200, json={"ok": True, "post": _post()})

        client = _client(
            handler,
            settings=_settings(fillip_cms_base_url=f"{BASE}/"),
        )
        await client.get_blog("hello-world")
        assert seen == [f"{BASE}/hello-world"]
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


def test_live_cms_scheduled_blog_publish_persists_and_prevents_duplicates(
    tmp_path,
) -> None:
    settings = _settings(
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-token-key",
        blog_schedule_store_path=str(tmp_path / "blog_schedules.json"),
        blog_import_store_path=str(tmp_path / "blog_imports.json"),
        blog_import_dir=str(tmp_path / "blogs"),
        autopilot_store_path=str(tmp_path / "autopilot.json"),
        settings_store_path=str(tmp_path / "settings.json"),
        seo_optimizer_store_path=str(tmp_path / "seo_optimizer.json"),
    )
    captures: list[dict] = []
    client = _client(_strict_cms_handler(captures), settings=settings)
    runtime = Runtime(settings, cms=client, claude_factory=lambda: FakeClaude())

    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(
            BlogInput(
                title="Mocked Live Scheduled Guide",
                excerpt="Practical guide to scheduled publishing.",
                body_markdown=article_body(),
                category="AI Automation",
                tags=["AI", "Automation"],
                focus_keyword="AI automation for small business",
                meta_title="Mocked Live Scheduled Guide",
                meta_description="Practical guide to scheduled publishing.",
            )
        )
        schedule = await runtime.blog_schedule_service.schedule_blog(
            blog.id,
            datetime.now(timezone.utc) - timedelta(seconds=5),
            timezone_name="UTC",
        )
        assert schedule.status == "scheduled"

        result = await runtime.automation_service.process_due()
        assert result.blogs_published == 1
        assert result.blog_ids == [blog.id]
        stored = await runtime.blog_schedule_store.get_schedule(schedule.id)
        assert stored is not None
        assert stored.status == "published"
        assert stored.attempts == 1
        assert stored.published_at is not None
        assert stored.published_url.endswith(f"/blog/{blog.slug}")
        published = await runtime.blog_service.get_blog(blog.id)
        assert published.status == "published"

        publish_calls = [
            call
            for call in captures
            if call["method"] == "POST" and call["path"].endswith("/publish")
        ]
        assert len(publish_calls) == 1
        assert publish_calls[0]["payload"] == {"published": True}

        again = await runtime.automation_service.process_due(
            now=datetime.now(timezone.utc) + timedelta(hours=1)
        )
        assert again.blogs_published == 0
        still = await runtime.blog_schedule_store.get_schedule(schedule.id)
        assert still is not None
        assert still.status == "published"
        assert still.attempts == 1
        assert len(
            [
                call
                for call in captures
                if call["method"] == "POST" and call["path"].endswith("/publish")
            ]
        ) == 1
        await runtime.aclose()

    asyncio.run(scenario())


def test_blog_service_is_constructible_with_live_client() -> None:
    async def scenario() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(201, json={"ok": True, "post": _post()})

        settings = _settings()
        cms = FillipNextjsCMSClient(
            settings, transport=httpx.MockTransport(handler)
        )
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
