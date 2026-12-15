"""HTTPX adapter for the Fillip CMS blog REST contract.

Implements `BLOG_API.md` (base path `/api/integrations/blogs`):

| Method | Endpoint                                | Operation         |
| ------ | --------------------------------------- | ----------------- |
| GET    | `/api/integrations/blogs`               | List blogs        |
| GET    | `/api/integrations/blogs/:slug`         | Get blog          |
| POST   | `/api/integrations/blogs`               | Create blog       |
| PATCH  | `/api/integrations/blogs/:slug`         | Update blog       |
| POST   | `/api/integrations/blogs/:slug/publish` | Publish/unpublish |
| DELETE | `/api/integrations/blogs/:slug`         | Delete blog       |

The REST API is **proposed and not yet deployed** by the Next.js CMS. This
adapter is therefore implemented and tested against the contract with mocked
HTTP responses only. It never falls back to the mock CMS and never reports a
successful operation unless the CMS returned a 2xx response.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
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

_API = "/api/integrations/blogs"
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
    """Live CMS client. Requires a base URL, API key and deployed REST endpoints."""

    mode: Literal["live"] = "live"

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        base_url = settings.fillip_cms_base_url.rstrip("/")
        api_key = settings.fillip_cms_api_key.get_secret_value().strip()
        if not base_url or not api_key:
            raise ConfigurationRequiredError(
                "The live Fillip CMS adapter requires FILLIP_CMS_BASE_URL and "
                "FILLIP_CMS_API_KEY. Use CMS_MODE=mock until the website REST API "
                "is deployed and credentials are supplied."
            )
        self._base_url = base_url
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
        return f"{self._base_url}{path}"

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

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return response.text[:300].replace("\n", " ").strip()
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                return str(error.get("message") or error.get("error") or error)[:300]
            if isinstance(error, str) and error.strip():
                return error.strip()[:300]
            message = data.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()[:300]
        return response.text[:300].replace("\n", " ").strip()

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
                f"Fillip CMS resource not found (HTTP 404) for {method} {path}."
            )
        if status == 409:
            raise CMSConflictError(
                f"Fillip CMS conflict (HTTP 409) for {method} {path}{suffix}"
            )
        if status in (400, 422):
            raise CMSValidationError(
                f"Fillip CMS rejected the payload (HTTP {status}) for "
                f"{method} {path}{suffix}"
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
                "Fillip CMS is unavailable (HTTP 503). The server may not have "
                f"BLOG_API_KEY configured.{suffix}"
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

        attempts = 0
        while True:
            try:
                response = await self._client.request(
                    method, self._url(path), headers=headers, **kwargs
                )
            except httpx.TimeoutException as exc:
                raise CMSRequestError(
                    f"Fillip CMS request timed out ({method} {path}). Increase "
                    "FILLIP_CMS_TIMEOUT_SECONDS or retry."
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
            _API,
            json=blog_payload(blog, published=False),
            idempotency_key=idempotency_key,
        )
        created = blog_from_response(self._json(response))
        return created.model_copy(update={"simulated": False})

    async def get_blog(self, blog_id: str) -> Blog:
        response = await self._send("GET", f"{_API}/{_slug_path(blog_id)}")
        return blog_from_response(self._json(response))

    async def list_blogs(
        self,
        *,
        status: BlogStatus | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> BlogList:
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        page = (offset // limit) + 1

        params: dict[str, Any] = {"page": page, "limit": limit}
        if status in ("published", "draft"):
            params["published"] = status == "published"

        response = await self._send("GET", _API, params=params)
        data = self._json(response)
        if isinstance(data, list):
            raw_items = data
            total = len(raw_items)
        elif isinstance(data, dict):
            raw_items = data.get("posts") or data.get("items") or data.get("data") or []
            total = int(data.get("total") or data.get("count") or len(raw_items))
        else:
            raise CMSRequestError("Fillip CMS returned an unexpected blog list shape.")
        if not isinstance(raw_items, list):
            raise CMSRequestError("Fillip CMS returned an unexpected blog list shape.")

        items: list[BlogSummary] = []
        for raw in raw_items:
            blog = blog_from_response(raw)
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
                    url=blog.url,
                    simulated=False,
                )
            )
        if category:
            total = len(items)
        return BlogList(items=items, total=total, limit=limit, offset=offset)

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
            "PATCH", f"{_API}/{_slug_path(blog_id)}", json=payload
        )
        return blog_from_response(self._json(response))

    async def publish_blog(
        self, blog_id: str, *, published: bool = True
    ) -> PublishResult:
        response = await self._send(
            "POST",
            f"{_API}/{_slug_path(blog_id)}/publish",
            json={"published": bool(published)},
        )
        data = self._json(response)
        blog = blog_from_response(data)
        return publish_result_from_response(data, blog=blog, published=published)

    async def delete_blog(self, blog_id: str) -> str:
        response = await self._send("DELETE", f"{_API}/{_slug_path(blog_id)}")
        data = self._json(response)
        if isinstance(data, dict):
            slug = data.get("slug") or data.get("id") or blog_id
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
        """Image upload is intentionally not wired to the blog API key.

        `BLOG_API.md` documents `POST /api/admin/upload` as authenticated by the
        `admin_session` cookie, not the Bearer blog key. Using an admin cookie in
        an automated agent would be insecure, so this is reported as blocked
        rather than worked around. Attach an already-hosted URL as
        `featuredImage` instead.
        """
        raise ConfigurationRequiredError(
            "Live CMS image upload is not available: POST /api/admin/upload requires "
            "an admin_session cookie, not the Bearer blog API key. Use a hosted image "
            "URL as featuredImage until the CMS provides a Bearer-authenticated upload "
            "endpoint."
        )

    async def aclose(self) -> None:
        await self._client.aclose()
