"""Persistent record of source blog files already imported into the CMS."""

from __future__ import annotations

from datetime import datetime, timezone

from fillip_content.integrations.storage.exclusive_json import ExclusiveJsonStore

_EMPTY = {"version": 1, "imports": {}}


class BlogImportStore(ExclusiveJsonStore):
    def _read_data(self) -> dict:
        data = self.read(empty=_EMPTY)
        data.setdefault("version", 1)
        if not isinstance(data.get("imports"), dict):
            data["imports"] = {}
        return data

    async def get_import(self, key: str) -> dict | None:
        async with self._exclusive():
            data = self._read_data()
            record = data["imports"].get(key)
        return dict(record) if isinstance(record, dict) else None

    async def list_imports(self) -> dict[str, dict]:
        async with self._exclusive():
            data = self._read_data()
            records = data["imports"]
        return {
            key: dict(record)
            for key, record in records.items()
            if isinstance(record, dict)
        }

    async def record_import(
        self,
        key: str,
        *,
        filename: str,
        blog_id: str,
        slug: str,
        content_sha256: str = "",
    ) -> dict:
        record = {
            "filename": filename,
            "blog_id": blog_id,
            "slug": slug,
            "content_sha256": content_sha256,
            "imported_at": datetime.now(timezone.utc).isoformat(),
        }
        async with self._exclusive():
            data = self._read_data()
            data["imports"][key] = record
            self.write(data)
        return record
