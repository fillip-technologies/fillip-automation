"""Local JSON-backed mock CMS.

Works without any website access. Results are stored on disk and every URL is
on the clearly-simulated `MOCK_CMS_BASE_URL` host, never a real Fillip URL.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fillip_content.config.settings import Settings
from fillip_content.errors import CMSNotFoundError, CMSRequestError
from fillip_content.integrations.cms.base import CMSClient
from fillip_content.schemas.blog import (
    Blog,
    BlogList,
    BlogStatus,
    BlogSummary,
    PublishResult,
    slugify,
)
from fillip_content.schemas.common import MediaAsset

_EMPTY_STORE = {"version": 1, "blogs": {}, "media": {}, "idempotency": {}}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MockCMSClient(CMSClient):
    """A small, lock-protected JSON repository implementing the CMS contract."""

    mode = "mock"

    def __init__(self, settings: Settings) -> None:
        self._path = Path(settings.mock_cms_path)
        self._base_url = settings.mock_cms_base_url.rstrip("/")
        self._lock = asyncio.Lock()
        self._store: dict | None = None

    # ------------------------------------------------------------- persistence

    def _read_sync(self) -> dict:
        if not self._path.exists():
            return json.loads(json.dumps(_EMPTY_STORE))
        try:
            raw = self._path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError) as exc:
            raise CMSRequestError(
                f"Mock CMS store at '{self._path}' could not be read ({exc}). "
                "Fix or remove the file, or change MOCK_CMS_PATH."
            ) from exc
        if not isinstance(data, dict) or not isinstance(data.get("blogs"), dict):
            raise CMSRequestError(
                f"Mock CMS store at '{self._path}' has an unexpected shape."
            )
        data.setdefault("media", {})
        data.setdefault("idempotency", {})
        return data

    def _write_sync(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        tmp.replace(self._path)

    async def _data(self) -> dict:
        if self._store is None:
            self._store = await asyncio.to_thread(self._read_sync)
        return self._store

    async def _save(self, data: dict) -> None:
        await asyncio.to_thread(self._write_sync, data)

    # ----------------------------------------------------------------- helpers

    def _preview_url(self, slug: str) -> str:
        return f"{self._base_url}/blog/{slug}?preview=1"

    def _public_url(self, slug: str) -> str:
        return f"{self._base_url}/blog/{slug}"

    @staticmethod
    def _unique_slug(store: dict, slug: str, exclude_id: str | None = None) -> str:
        base = slugify(slug) or f"blog-{uuid.uuid4().hex[:8]}"
        candidate = base
        counter = 2
        while any(
            record.get("slug") == candidate
            for blog_id, record in store["blogs"].items()
            if blog_id != exclude_id
        ):
            candidate = f"{base}-{counter}"
            counter += 1
        return candidate

    def _get_record(self, store: dict, blog_id: str) -> dict:
        record = store["blogs"].get(blog_id)
        if record is None:
            raise CMSNotFoundError(
                f"Blog '{blog_id}' was not found in the mock CMS. Use list_blogs "
                "to see available mock drafts."
            )
        return record

    # -------------------------------------------------------------------- CRUD

    async def create_blog(
        self, blog: Blog, idempotency_key: str | None = None
    ) -> Blog:
        async with self._lock:
            store = await self._data()

            if idempotency_key:
                existing_id = store["idempotency"].get(idempotency_key)
                existing = store["blogs"].get(existing_id) if existing_id else None
                if existing:
                    return Blog.model_validate(existing)
                if existing_id:
                    store["idempotency"].pop(idempotency_key, None)

            now = _now()
            blog_id = f"mock_{uuid.uuid4().hex[:12]}"
            record = blog.model_dump(
                mode="json",
                exclude={
                    "id",
                    "status",
                    "published_at",
                    "created_at",
                    "updated_at",
                    "url",
                    "simulated",
                },
            )
            record.update(
                {
                    "id": blog_id,
                    "slug": self._unique_slug(store, blog.slug or blog.title),
                    "status": "draft",
                    "published_at": None,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                    "url": "",
                    "simulated": True,
                }
            )
            record["url"] = self._preview_url(record["slug"])
            stored = Blog.model_validate(record)
            store["blogs"][blog_id] = stored.model_dump(mode="json")
            if idempotency_key:
                store["idempotency"][idempotency_key] = blog_id
            await self._save(store)
            return stored

    async def get_blog(self, blog_id: str) -> Blog:
        async with self._lock:
            store = await self._data()
            return Blog.model_validate(self._get_record(store, blog_id))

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
        async with self._lock:
            store = await self._data()
            records = list(store["blogs"].values())
        if status:
            records = [r for r in records if r.get("status") == status]
        if category:
            records = [
                r for r in records if (r.get("category") or "").lower() == category.lower()
            ]
        records.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
        window = records[offset : offset + limit]
        items = [
            BlogSummary(
                id=record["id"],
                title=record.get("title", ""),
                slug=record.get("slug", ""),
                status=record.get("status", "draft"),
                category=record.get("category", ""),
                published_at=record.get("published_at"),
                updated_at=record.get("updated_at"),
                created_at=record.get("created_at"),
                url=record.get("url", ""),
                simulated=True,
            )
            for record in window
        ]
        return BlogList(items=items, total=len(records), limit=limit, offset=offset)

    async def update_blog(self, blog_id: str, fields: dict) -> Blog:
        protected = {"id", "status", "published_at", "created_at", "updated_at", "url", "simulated"}
        rejected = protected.intersection(fields)
        if rejected:
            raise CMSRequestError(
                "These fields cannot be updated directly: "
                + ", ".join(sorted(rejected))
                + ". Use publish_blog to change publication status."
            )
        async with self._lock:
            store = await self._data()
            record = dict(self._get_record(store, blog_id))
            if "slug" in fields and fields["slug"]:
                fields = dict(fields)
                fields["slug"] = self._unique_slug(
                    store, fields["slug"], exclude_id=blog_id
                )
            record.update(fields)
            record["updated_at"] = _now().isoformat()
            if record.get("status") == "published":
                record["url"] = self._public_url(record.get("slug", ""))
            updated = Blog.model_validate(record)
            store["blogs"][blog_id] = updated.model_dump(mode="json")
            await self._save(store)
            return updated

    async def publish_blog(
        self, blog_id: str, *, published: bool = True
    ) -> PublishResult:
        async with self._lock:
            store = await self._data()
            record = dict(self._get_record(store, blog_id))
            status = record.get("status")

            if not published:
                record.update(
                    {
                        "status": "draft",
                        "published_at": None,
                        "updated_at": _now().isoformat(),
                        "url": self._preview_url(record.get("slug", "")),
                    }
                )
                store["blogs"][blog_id] = record
                await self._save(store)
                return PublishResult(
                    blog_id=blog_id,
                    status="unpublished",
                    url=record["url"],
                    simulated=True,
                    cms_mode="mock",
                    published_at=None,
                    message=(
                        "Simulated unpublish in the mock CMS. The post is a draft "
                        "again; nothing changed on the real website."
                    ),
                )

            if status == "published":
                return PublishResult(
                    blog_id=blog_id,
                    status="published",
                    url=record.get("url", ""),
                    simulated=True,
                    cms_mode="mock",
                    published_at=record.get("published_at"),
                    message="Already published in the mock CMS; duplicate publish prevented.",
                )
            if status == "publishing":
                raise CMSRequestError(
                    "A publication for this blog is already in progress. "
                    "Check its status before retrying."
                )

            published_at = _now()
            record.update(
                {
                    "status": "published",
                    "published_at": published_at.isoformat(),
                    "updated_at": published_at.isoformat(),
                    "url": self._public_url(record.get("slug", "")),
                }
            )
            store["blogs"][blog_id] = record
            await self._save(store)
            return PublishResult(
                blog_id=blog_id,
                status="published",
                url=record["url"],
                simulated=True,
                cms_mode="mock",
                published_at=published_at,
                message=(
                    "Simulated publication in the mock CMS. This URL is not a real "
                    "Fillip Technologies website URL and nothing was published live."
                ),
            )

    async def delete_blog(self, blog_id: str) -> str:
        async with self._lock:
            store = await self._data()
            record = self._get_record(store, blog_id)
            slug = str(record.get("slug") or blog_id)
            store["blogs"].pop(blog_id, None)
            for key, value in list(store["idempotency"].items()):
                if value == blog_id:
                    store["idempotency"].pop(key, None)
            await self._save(store)
            return slug

    async def upload_media(
        self,
        *,
        filename: str,
        content: bytes,
        mime_type: str,
        alt_text: str = "",
    ) -> MediaAsset:
        if not content:
            raise CMSRequestError("Cannot upload empty media.")
        if not mime_type.startswith("image/"):
            raise CMSRequestError(f"Unsupported media type '{mime_type}'. Images only.")
        extension = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/webp": ".webp",
        }.get(mime_type, ".bin")
        media_id = f"mock_media_{uuid.uuid4().hex[:12]}"
        async with self._lock:
            store = await self._data()
            store["media"][media_id] = {
                "filename": filename,
                "mime_type": mime_type,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "alt_text": alt_text,
                "created_at": _now().isoformat(),
            }
            await self._save(store)
        return MediaAsset(
            url=f"{self._base_url}/media/{media_id}{extension}",
            mime_type=mime_type,
            file_size_bytes=len(content),
            alt_text=alt_text,
            simulated=True,
        )
