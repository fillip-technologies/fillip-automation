"""HTTPX adapter for the Fillip CMS blog API (`MCP-BLOG-API.md`).

`FILLIP_CMS_BASE_URL` already contains `/api/integrations/blogs` (without a
trailing slash). Endpoints are relative to that base:

| Method | Endpoint          | Operation         |
| ------ | ----------------- | ----------------- |
| GET    | `/` (base URL)    | List blogs        |
| GET    | `/{slug}`         | Get blog          |
| POST   | `/` (base URL)    | Create blog       |
| PATCH  | `/{slug}`         | Update blog       |
| POST   | `/{slug}/publish` | Publish/unpublish |
| DELETE | `/{slug}`         | Delete blog       |
| POST   | `/upload`         | Upload image      |

The REST API is **not yet deployed** by the Next.js website. This adapter is
implemented and tested against the contract with mocked HTTP responses only.
It never falls back to the mock CMS and never reports success unless the CMS
returned a 2xx response.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Literal
from urllib.parse import quote

import httpx

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    CMSAuthError,
    CMSConflictError,
    CMSNotFoundError,
    CMSRateLimitError,
    CMSRequestError,
    CMSValidationError,
    ConfigurationRequiredError,
)
from fillip_content.integrations.cms.base import CMSClient
from fillip_content.integrations.cms.fillip_nextjs.blogs import (
    blog_from_response,
    blog_payload,
    publish_result_from_response,
    update_payload,
)
from fillip_content.schemas.blog import (
    Blog,
    BlogList,
    BlogStatus,
    BlogSummary,
    PublishResult,
)
from fillip_content.schemas.common import MediaAsset

_UPLOAD_MAX_BYTES = 5 * 1024 * 1024
_UPLOAD_MIME_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "image/avif",
}
_MIME_ALIASES = {"image/jpg": "image/jpeg"}
_PROTECTED_FIELDS = {
    "id",
    "status",
    "published",
    "published_at",
    "created_at",
    "updated_at",
    "url",
    "simulated",
}


def _slug_path(slug: str) -> str:
    """URL-encode a slug for a path segment (slugs are the CMS identifiers)."""
    cleaned = (slug or "").strip()
    if not cleaned:
        raise CMSRequestError("A blog slug is required for this CMS operation.")
    return quote(cleaned, safe="")


class FillipNextjsCMSClient(CMSClient):
    """Live CMS client. Requires the full blogs base URL and API key."""

    mode: Literal["live"] = "live"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        base_url = settings.fillip_cms_base_url.strip().rstrip("/")
        api_key = settings.fillip_cms_api_key.get_secret_value().strip()
        if not base_url or not api_key:
            raise ConfigurationRequiredError(
                "The live Fillip CMS adapter requires FILLIP_CMS_BASE_URL and "
                "FILLIP_CMS_API_KEY. Use CMS_MODE=mock until the website REST API "
                "is deployed and credentials are supplied."
            )
        self._base_url = base_url
        self._api_key = api_key
        self._max_retries = max(0, int(settings.fillip_cms_max_retries))
        self._sleep = sleep or asyncio.sleep
        self._client = httpx.AsyncClient(
            timeout=settings.fillip_cms_timeout_seconds,
            transport=transport,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
                "User-Agent": "fillip-content-mcp/0.1",
            },
        )

    # ------------------------------------------------------------------ plumbing

    def _url(self, path: str) -> str:
        """Join an endpoint onto the full blogs base without a trailing slash."""
        if path in ("", "/"):
            return self._base_url
        return f"{self._base_url}/{path.lstrip('/')}"

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        raw = response.headers.get("Retry-After")
        if not raw:
            return None
        raw = raw.strip()
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
        try:
            when = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())

    def _sanitize(self, text: str) -> str:
        """Never echo the configured API key back in a user-facing error."""
        if text and self._api_key:
            return text.replace(self._api_key, "[redacted]")
        return text

    def _error_message(self, response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return self._sanitize(
                response.text[:300].replace("\n", " ").strip()
            )
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                raw = str(error.get("message") or error.get("error") or error)
                return self._sanitize(raw)[:300]
            if isinstance(error, str) and error.strip():
                return self._sanitize(error.strip())[:300]
            message = data.get("message")
            if isinstance(message, str) and message.strip():
                return self._sanitize(message.strip())[:300]
        return self._sanitize(
            response.text[:300].replace("\n", " ").strip()
        )

    def _raise_for_status(self, method: str, path: str, response: httpx.Response) -> None:
        status = response.status_code
        if status < 400:
            return
        detail = self._error_message(response)
        suffix = f": {detail}" if detail else ""
        if status in (401, 403):
            raise CMSAuthError(
                "The Fillip CMS rejected authentication (HTTP "
                f"{status}). Check FILLIP_CMS_API_KEY and permissions."
            )
        if status == 404:
            raise CMSNotFoundError(
                f"Fillip CMS blog not found (HTTP 404) for {method} {path}."
            )
        if status == 409:
            raise CMSConflictError(
                f"Fillip CMS duplicate slug/conflict (HTTP 409) for "
                f"{method} {path}{suffix}"
            )
        if status == 413:
            raise CMSValidationError(
                "Fillip CMS rejected the image as too large (HTTP 413). The "
                f"maximum upload size is 5 MB.{suffix}"
            )
        if status == 415:
            raise CMSValidationError(
                "Fillip CMS rejected an unsupported image format (HTTP 415). "
                f"Supported formats: PNG, JPG, WEBP, GIF, AVIF.{suffix}"
            )
        if status == 400:
            raise CMSValidationError(
                f"Fillip CMS rejected the invalid request (HTTP 400) for "
                f"{method} {path}{suffix}"
            )
        if status == 422:
            raise CMSValidationError(
                f"Fillip CMS validation error (HTTP 422) for {method} {path}{suffix}"
            )
        if status == 429:
            retry_after = self._retry_after(response)
            hint = (
                f" Retry after {retry_after:.0f}s."
                if retry_after is not None
                else " Wait before retrying."
            )
            raise CMSRateLimitError(
                f"Fillip CMS rate limit reached (HTTP 429) for {method} {path}.{hint}",
                retry_after=retry_after,
            )
        if status == 503:
            raise CMSRequestError(
                "Fillip CMS is unavailable (HTTP 503). The website API is not "
                f"configured or has not been deployed yet.{suffix}"
            )
        if status >= 500:
            raise CMSRequestError(
                f"Fillip CMS server error (HTTP {status}) for {method} {path}{suffix}"
            )
        raise CMSRequestError(
            f"Fillip CMS returned HTTP {status} for {method} {path}{suffix}"
        )

    async def _send(
        self,
        method: str,
        path: str,
        *,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if "json" in kwargs and "files" not in kwargs and "data" not in kwargs:
            headers.setdefault("Content-Type", "application/json")

        attempts = 0
        while True:
            try:
                response = await self._client.request(
                    method, self._url(path), headers=headers, **kwargs
                )
            except httpx.TimeoutException as exc:
                outcome = (
                    " The request may have been processed; check the CMS before "
                    "retrying."
                    if method in ("POST", "PATCH", "DELETE")
                    else ""
                )
                raise CMSRequestError(
                    f"Fillip CMS request timed out ({method} {path}). Increase "
                    f"FILLIP_CMS_TIMEOUT_SECONDS or retry.{outcome}"
                ) from exc
            except httpx.HTTPError as exc:
                raise CMSRequestError(
                    f"Fillip CMS request failed ({method} {path}): "
                    f"{type(exc).__name__}."
                ) from exc

            if response.status_code == 429 and attempts < self._max_retries:
                retry_after = self._retry_after(response)
                if retry_after is not None and retry_after <= 60:
                    attempts += 1
                    await self._sleep(retry_after)
                    continue
            self._raise_for_status(method, path, response)
            return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise CMSRequestError(
                f"Fillip CMS returned non-JSON content (HTTP {response.status_code})."
            ) from exc

    # -------------------------------------------------------------------- CRUD

    async def create_blog(
        self, blog: Blog, idempotency_key: str | None = None
    ) -> Blog:
        # Drafts only: create never publishes.
        response = await self._send(
            "POST",
            "/",
            json=blog_payload(blog, published=False),
            idempotency_key=idempotency_key,
        )
        created = blog_from_response(
            self._json(response), sanitize=self._sanitize
        )
        return created.model_copy(update={"simulated": False})

    async def get_blog(self, blog_id: str) -> Blog:
        response = await self._send("GET", f"/{_slug_path(blog_id)}")
        return blog_from_response(self._json(response), sanitize=self._sanitize)

    async def list_blogs(
        self,
        *,
        status: BlogStatus | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
        page: int | None = None,
        published: bool | None = None,
    ) -> BlogList:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        if offset % limit != 0:
            raise CMSRequestError(
                "The Fillip CMS list API uses page/limit pagination, not arbitrary "
                f"offsets. Offset {offset} is not a multiple of limit {limit}; pass "
                "a page-aligned offset or use the page parameter."
            )
        offset_page = (offset // limit) + 1 if offset else 1
        if page is None:
            page_value = offset_page
        else:
            page_value = max(1, int(page))
            if offset and page_value != offset_page:
                raise CMSRequestError(
                    "Conflicting page and legacy offset parameters for the Fillip "
                    "CMS list API. Supply either page or a page-aligned offset."
                )
        effective_offset = (page_value - 1) * limit

        params: dict[str, Any] = {"page": page_value, "limit": limit}
        if published is None and status in ("published", "draft"):
            published = status == "published"
        if published is not None:
            params["published"] = "true" if published else "false"

        response = await self._send("GET", "/", params=params)
        data = self._json(response)
        if isinstance(data, list):
            raw_items = data
            total = len(raw_items)
        elif isinstance(data, dict):
            if data.get("ok") is False:
                detail = self._sanitize(
                    str(data.get("error") or data.get("message") or "").strip()
                )
                raise CMSRequestError(
                    "Fillip CMS reported an unsuccessful list response"
                    + (f": {detail[:300]}" if detail else ".")
                )
            raw_items = data.get("posts")
            if raw_items is None:
                raw_items = data.get("items") or []
            total_value = data.get("total")
            if total_value is None:
                total_value = data.get("count")
            if total_value is None:
                total_value = len(raw_items) if isinstance(raw_items, list) else 0
            try:
                total = int(total_value)
            except (TypeError, ValueError):
                total = len(raw_items) if isinstance(raw_items, list) else 0
        else:
            raise CMSRequestError("Fillip CMS returned an unexpected blog list shape.")
        if not isinstance(raw_items, list):
            raise CMSRequestError("Fillip CMS returned an unexpected blog list shape.")

        items: list[BlogSummary] = []
        for raw in raw_items:
            blog = blog_from_response(raw, sanitize=self._sanitize)
            if category and blog.category.lower() != category.lower():
                continue
            items.append(
                BlogSummary(
                    id=blog.id or blog.slug,
                    title=blog.title,
                    slug=blog.slug,
                    status=blog.status,
                    category=blog.category,
                    published_at=blog.published_at,
                    updated_at=blog.updated_at,
                    created_at=blog.created_at,
                    url=blog.url,
                    simulated=False,
                )
            )
        if category:
            total = len(items)
        return BlogList(
            items=items,
            total=total,
            limit=limit,
            offset=effective_offset,
        )

    async def update_blog(self, blog_id: str, fields: dict) -> Blog:
        rejected = _PROTECTED_FIELDS.intersection(fields)
        if rejected:
            raise CMSRequestError(
                "These fields cannot be updated directly: "
                + ", ".join(sorted(rejected))
                + ". Use publish_blog to change publication status."
            )
        payload = update_payload(fields)
        if not payload:
            raise CMSRequestError(
                "No fields in this update map to the Fillip CMS blog contract."
            )
        response = await self._send(
            "PATCH", f"/{_slug_path(blog_id)}", json=payload
        )
        return blog_from_response(self._json(response), sanitize=self._sanitize)

    async def publish_blog(
        self, blog_id: str, *, published: bool = True
    ) -> PublishResult:
        response = await self._send(
            "POST",
            f"/{_slug_path(blog_id)}/publish",
            json={"published": bool(published)},
        )
        data = self._json(response)
        blog = blog_from_response(data, sanitize=self._sanitize)
        if not blog.id:
            blog = blog.model_copy(update={"id": blog_id})
        if not blog.slug:
            blog = blog.model_copy(update={"slug": blog_id})
        return publish_result_from_response(
            data, blog=blog, published=published, sanitize=self._sanitize
        )

    async def delete_blog(self, blog_id: str) -> str:
        response = await self._send("DELETE", f"/{_slug_path(blog_id)}")
        if not response.content.strip():
            return blog_id
        data = self._json(response)
        if isinstance(data, dict):
            if data.get("ok") is False:
                detail = self._error_message(response)
                raise CMSRequestError(
                    "Fillip CMS blog deletion failed"
                    + (f": {detail}" if detail else ".")
                )
            post = data.get("post") if isinstance(data.get("post"), dict) else {}
            slug = (
                data.get("slug")
                or post.get("slug")
                or data.get("id")
                or post.get("id")
                or blog_id
            )
            return str(slug)
        return blog_id

    async def upload_media(
        self,
        *,
        filename: str,
        content: bytes,
        mime_type: str,
        alt_text: str = "",
    ) -> MediaAsset:
        """Upload an image via multipart `POST /upload` (`file` field)."""
        if not content:
            raise CMSValidationError("Cannot upload an empty image.")
        normalized_mime = (mime_type or "").strip().lower()
        normalized_mime = _MIME_ALIASES.get(normalized_mime, normalized_mime)
        if normalized_mime not in _UPLOAD_MIME_TYPES:
            raise CMSValidationError(
                f"Unsupported image format '{mime_type or 'unknown'}'. Supported "
                "formats: PNG, JPG, WEBP, GIF, AVIF."
            )
        if len(content) > _UPLOAD_MAX_BYTES:
            raise CMSValidationError(
                f"Image is too large ({len(content)} bytes). The Fillip CMS "
                "maximum upload size is 5 MB."
            )
        safe_filename = (filename or "image").strip() or "image"
        response = await self._send(
            "POST",
            "/upload",
            files={"file": (safe_filename, content, normalized_mime)},
        )
        data = self._json(response)
        if not isinstance(data, dict) or data.get("ok") is False:
            detail = self._error_message(response)
            raise CMSRequestError(
                "Fillip CMS image upload failed"
                + (f": {detail}" if detail else ".")
            )
        url = data.get("url")
        if not isinstance(url, str) or not url.strip():
            raise CMSRequestError(
                "Fillip CMS upload response did not include a hosted image url."
            )
        return MediaAsset(
            url=url.strip(),
            mime_type=normalized_mime,
            file_size_bytes=len(content),
            alt_text=alt_text,
            simulated=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()
