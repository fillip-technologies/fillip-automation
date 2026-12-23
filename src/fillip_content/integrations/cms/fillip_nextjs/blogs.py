"""Mapping between internal blog schemas and the Fillip CMS blog contract.

Contract source: `MCP-BLOG-API.md`. The CMS base URL already includes
`/api/integrations/blogs`, stores content as HTML and uses camelCase field
names; this module is the single place where that translation happens.

Nothing here invents fields: internal-only fields with no CMS equivalent are
dropped from outgoing payloads and never overwrite CMS data.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from fillip_content.errors import CMSRequestError
from fillip_content.schemas.blog import Blog, PublishResult
from fillip_content.utils.markdown import markdown_to_html

# Server-owned fields are rejected at the adapter boundary. Internal fields with
# no place in the public CMS contract are dropped silently:
# alt_text, canonical_url, og_*, robots_*, schema_type, sources, content_format.

_SIMPLE_FIELDS = {
    "title": "title",
    "excerpt": "excerpt",
    "featured_image": "featuredImage",
    "author_name": "author",
    "category": "category",
    "tags": "tags",
    "meta_title": "seoTitle",
    "meta_description": "seoDescription",
    "reading_time": "readingTime",
}


def _as_tags(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.replace("\n", ",").split(",")
        return [part.strip() for part in parts if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def _as_keywords(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def _author_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return str(value.get("name") or "").strip()
    return str(value).strip()


def _keywords(blog: Blog) -> str:
    if blog.seo_keywords.strip():
        return blog.seo_keywords.strip()
    values = [blog.focus_keyword, *blog.secondary_keywords]
    seen: list[str] = []
    for value in values:
        cleaned = (value or "").strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return ", ".join(seen)


_HTML_HINT = re.compile(
    r"<\s*(h[1-6]|p|ul|ol|li|table|thead|tbody|tr|td|th|blockquote|img|a|div|"
    r"section|article|figure|figcaption|pre|code)\b",
    re.IGNORECASE,
)


def _looks_like_html(value: str) -> bool:
    return bool(_HTML_HINT.search(value or ""))


def content_html(blog: Blog) -> str:
    """Return CMS-ready HTML. Explicit HTML is preserved byte-for-byte."""
    if (blog.content_format or "").lower() == "html" or _looks_like_html(
        blog.body_markdown
    ):
        return blog.body_markdown
    return markdown_to_html(blog.body_markdown)


def blog_payload(blog: Blog, *, published: bool = False) -> dict[str, Any]:
    """Exact body for `POST` on the Fillip CMS blogs base URL.

    New posts always default to `published: false`; the adapter never creates
    an already-published post. Only documented fields are sent, and optional
    fields are omitted when unset instead of being sent as `null` or empty.
    `publishedAt` and `updatedAt` are server-owned: the CMS assigns them on
    create and rejects explicit nulls (HTTP 422).
    """
    payload: dict[str, Any] = {
        "title": blog.title,
        "slug": blog.slug,
        "content": content_html(blog),
        "published": bool(published),
    }
    optional = {
        "excerpt": blog.excerpt,
        "featuredImage": blog.featured_image,
        "author": blog.author_name,
        "category": blog.category,
        "tags": _as_tags(blog.tags),
        "readingTime": blog.reading_time,
        "seoTitle": blog.meta_title,
        "seoDescription": blog.meta_description,
        "seoKeywords": _keywords(blog),
    }
    for key, value in optional.items():
        if value:
            payload[key] = value
    return payload


def update_payload(fields: dict[str, Any]) -> dict[str, Any]:
    """Translate an internal partial patch into a CMS PATCH body.

    Only explicitly supplied fields are included, so the CMS preserves every
    other field on the post. Slug and publication state are never patchable.
    """
    if "slug" in fields:
        raise CMSRequestError(
            "The Fillip CMS does not allow changing a post slug. Create a new "
            "draft with the desired slug instead."
        )
    if "published" in fields:
        raise CMSRequestError(
            "Publication state cannot be changed with an update. Use "
            "publish_blog to publish or unpublish the post."
        )

    payload: dict[str, Any] = {}
    for internal, external in _SIMPLE_FIELDS.items():
        if internal not in fields:
            continue
        value = fields[internal]
        payload[external] = _as_tags(value) if internal == "tags" else value

    if "body_markdown" in fields:
        body = fields["body_markdown"] or ""
        content_format = str(fields.get("content_format") or "markdown").lower()
        is_html = content_format == "html" or _looks_like_html(body)
        payload["content"] = body if is_html else markdown_to_html(body)

    if "seo_keywords" in fields:
        payload["seoKeywords"] = fields["seo_keywords"] or ""
    elif "focus_keyword" in fields or "secondary_keywords" in fields:
        values = [
            fields.get("focus_keyword") or "",
            *(fields.get("secondary_keywords") or []),
        ]
        seen: list[str] = []
        for value in values:
            cleaned = str(value).strip()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        payload["seoKeywords"] = ", ".join(seen)

    # Server-owned and unmapped fields are intentionally ignored.
    return payload


def _unwrap(
    payload: Any, *, sanitize: Callable[[str], str] | None = None
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CMSRequestError(
            "Fillip CMS returned an unexpected response body (expected a JSON object)."
        )
    if payload.get("ok") is False:
        detail = str(payload.get("error") or payload.get("message") or "").strip()
        if sanitize is not None:
            detail = sanitize(detail)
        raise CMSRequestError(
            "Fillip CMS reported an unsuccessful response"
            + (f": {detail[:300]}" if detail else ".")
        )
    for key in ("post", "blog", "data", "item"):
        value = payload.get(key)
        if isinstance(value, dict):
            return value
    return payload


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def blog_from_response(
    payload: Any, *, sanitize: Callable[[str], str] | None = None
) -> Blog:
    """Parse a CMS post (`{ok, post}` or flat) into the internal `Blog` model.

    List items intentionally omit content/tags/seo/url; missing fields use the
    schema defaults and never fail validation or invent values.
    """
    data = _unwrap(payload, sanitize=sanitize)
    seo = data.get("seo") if isinstance(data.get("seo"), dict) else {}
    slug = str(data.get("slug") or "")
    published = bool(data.get("published", False))
    content = data.get("content")
    if content is None:
        content = ""
    seo_keywords = _as_keywords(seo.get("keywords") or data.get("seoKeywords"))
    keyword_parts = [
        part.strip() for part in seo_keywords.split(",") if part.strip()
    ]

    record = {
        "id": str(data.get("id") or slug),
        "title": str(data.get("title") or ""),
        "slug": slug,
        "excerpt": str(data.get("excerpt") or ""),
        "body_markdown": str(content),
        "content_format": "html",
        "author_name": _author_text(data.get("author")),
        "category": str(data.get("category") or ""),
        "tags": _as_tags(data.get("tags")),
        "featured_image": str(data.get("featuredImage") or ""),
        "meta_title": str(seo.get("title") or data.get("seoTitle") or ""),
        "meta_description": str(seo.get("description") or data.get("seoDescription") or ""),
        "focus_keyword": keyword_parts[0] if keyword_parts else "",
        "secondary_keywords": keyword_parts[1:],
        "seo_keywords": seo_keywords,
        "reading_time": str(data.get("readingTime") or ""),
        "published_at": _parse_datetime(data.get("publishedAt")),
        "updated_at": _parse_datetime(data.get("updatedAt")),
        "created_at": _parse_datetime(data.get("createdAt")),
        "status": "published" if published else "draft",
        "url": str(data.get("url") or ""),
        "simulated": False,
    }
    try:
        return Blog.model_validate(record)
    except ValidationError as exc:
        raise CMSRequestError(
            "Fillip CMS returned a blog payload that does not match the contract: "
            f"{exc.errors()[:2]}"
        ) from exc


def publish_result_from_response(
    payload: Any,
    *,
    blog: Blog,
    published: bool = True,
    sanitize: Callable[[str], str] | None = None,
) -> PublishResult:
    """Parse `POST /{slug}/publish`."""
    data = _unwrap(payload, sanitize=sanitize)
    published_at = _parse_datetime(data.get("publishedAt")) or blog.published_at
    url = str(data.get("url") or blog.url or "")
    if not published:
        return PublishResult(
            blog_id=blog.id or blog.slug,
            status="unpublished",
            url=url,
            simulated=False,
            cms_mode="live",
            published_at=None,
            message=str(data.get("message") or "Unpublished. The post is now hidden."),
        )
    if published_at is None:
        published_at = datetime.now(timezone.utc)
    return PublishResult(
        blog_id=blog.id or blog.slug,
        status="published",
        url=url,
        simulated=False,
        cms_mode="live",
        published_at=published_at,
        message=str(data.get("message") or "Published. The blog post is live."),
    )
