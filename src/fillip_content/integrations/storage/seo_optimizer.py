"""Persistent store for SEO Optimizer jobs and optimization history."""

from __future__ import annotations

from collections.abc import Callable

from fillip_content.integrations.storage.exclusive_json import ExclusiveJsonStore
from fillip_content.schemas.seo_optimizer import (
    OptimizationRecordStatus,
    SeoOptimizationRecord,
)

_EMPTY = {"version": 1, "records": {}}


class SeoOptimizerStore(ExclusiveJsonStore):
    def __init__(self, path: str) -> None:
        super().__init__(path)

    def _read_data(self) -> dict:
        data = self.read(empty=_EMPTY)
        data.setdefault("version", 1)
        if not isinstance(data.get("records"), dict):
            data["records"] = {}
        return data

    async def create_record(
        self, record: SeoOptimizationRecord
    ) -> tuple[SeoOptimizationRecord, bool]:
        async with self._exclusive():
            data = self._read_data()
            key = (record.idempotency_key or "").strip()
            if key:
                for stored in data["records"].values():
                    if (
                        isinstance(stored, dict)
                        and stored.get("idempotency_key") == key
                    ):
                        return SeoOptimizationRecord.model_validate(stored), False
            data["records"][record.id] = record.model_dump(mode="json")
            self.write(data)
        return record, True

    async def save_record(
        self, record: SeoOptimizationRecord
    ) -> SeoOptimizationRecord:
        async with self._exclusive():
            data = self._read_data()
            data["records"][record.id] = record.model_dump(mode="json")
            self.write(data)
        return record

    async def get_record(self, record_id: str) -> SeoOptimizationRecord | None:
        async with self._exclusive():
            data = self._read_data()
            stored = data["records"].get(record_id)
        if not isinstance(stored, dict):
            return None
        return SeoOptimizationRecord.model_validate(stored)

    async def list_records(
        self,
        *,
        blog_id: str = "",
        status: OptimizationRecordStatus | None = None,
        limit: int = 100,
    ) -> list[SeoOptimizationRecord]:
        async with self._exclusive():
            data = self._read_data()
            stored = list(data["records"].values())
        items = [
            SeoOptimizationRecord.model_validate(item)
            for item in stored
            if isinstance(item, dict)
        ]
        if blog_id:
            items = [item for item in items if item.blog_id == blog_id]
        if status:
            items = [item for item in items if item.status == status]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[: max(1, int(limit))]

    async def mutate_record(
        self,
        record_id: str,
        mutator: Callable[[SeoOptimizationRecord], None],
    ) -> SeoOptimizationRecord | None:
        async with self._exclusive():
            data = self._read_data()
            stored = data["records"].get(record_id)
            if not isinstance(stored, dict):
                return None
            record = SeoOptimizationRecord.model_validate(stored)
            mutator(record)
            data["records"][record_id] = record.model_dump(mode="json")
            self.write(data)
            return record

    async def claim_next_queued(self) -> SeoOptimizationRecord | None:
        """Atomically move the oldest queued record to running."""
        from fillip_content.schemas.social import utcnow

        async with self._exclusive():
            data = self._read_data()
            queued = [
                SeoOptimizationRecord.model_validate(item)
                for item in data["records"].values()
                if isinstance(item, dict) and item.get("status") == "queued"
            ]
            if not queued:
                return None
            queued.sort(key=lambda item: item.created_at)
            record = queued[0]
            moment = utcnow()
            record.status = "running"
            record.stage = "fetching"
            record.progress = 5
            record.attempts += 1
            record.error = ""
            record.error_code = ""
            record.started_at = moment
            record.finished_at = None
            record.updated_at = moment
            data["records"][record.id] = record.model_dump(mode="json")
            self.write(data)
            return record

    async def claim_record(
        self, record_id: str
    ) -> SeoOptimizationRecord | None:
        """Atomically claim one specific queued record (synchronous runs)."""
        from fillip_content.schemas.social import utcnow

        async with self._exclusive():
            data = self._read_data()
            stored = data["records"].get(record_id)
            if not isinstance(stored, dict) or stored.get("status") != "queued":
                return None
            record = SeoOptimizationRecord.model_validate(stored)
            moment = utcnow()
            record.status = "running"
            record.stage = "fetching"
            record.progress = 5
            record.attempts += 1
            record.error = ""
            record.error_code = ""
            record.started_at = moment
            record.finished_at = None
            record.updated_at = moment
            data["records"][record_id] = record.model_dump(mode="json")
            self.write(data)
            return record
