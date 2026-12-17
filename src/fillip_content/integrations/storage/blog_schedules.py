"""Persistent store for scheduled blog publications."""

from __future__ import annotations

from datetime import datetime

from fillip_content.errors import CMSNotFoundError, ContentValidationError
from fillip_content.integrations.storage.exclusive_json import ExclusiveJsonStore
from fillip_content.schemas.blog_schedule import BlogSchedule, BlogScheduleStatus
from fillip_content.schemas.social import utcnow

_EMPTY = {"version": 1, "schedules": {}}
_ACTIVE_STATUSES = ("scheduled", "publishing")


class BlogScheduleStore(ExclusiveJsonStore):
    def __init__(self, path: str) -> None:
        super().__init__(path)

    def _read_data(self) -> dict:
        data = self.read(empty=_EMPTY)
        data.setdefault("version", 1)
        if not isinstance(data.get("schedules"), dict):
            data["schedules"] = {}
        return data

    @staticmethod
    def _all(data: dict) -> list[BlogSchedule]:
        items: list[BlogSchedule] = []
        for record in data["schedules"].values():
            if isinstance(record, dict):
                items.append(BlogSchedule.model_validate(record))
        return items

    async def get_schedule(self, schedule_id: str) -> BlogSchedule | None:
        async with self._exclusive():
            data = self._read_data()
            record = data["schedules"].get(schedule_id)
        if not isinstance(record, dict):
            return None
        return BlogSchedule.model_validate(record)

    async def list_schedules(
        self,
        *,
        status: BlogScheduleStatus | None = None,
        blog_id: str | None = None,
        limit: int | None = None,
    ) -> list[BlogSchedule]:
        async with self._exclusive():
            data = self._read_data()
        items = self._all(data)
        if status:
            items = [item for item in items if item.status == status]
        if blog_id:
            items = [item for item in items if item.blog_id == blog_id]
        items.sort(key=lambda item: (item.scheduled_at, item.created_at))
        if limit is not None:
            items = items[: max(1, int(limit))]
        return items

    async def create_schedule(
        self, schedule: BlogSchedule
    ) -> tuple[BlogSchedule, bool]:
        """Persist a new schedule, or return an existing idempotent match.

        Rejects a second active schedule for the same blog atomically.
        """
        async with self._exclusive():
            data = self._read_data()
            existing_items = self._all(data)
            if schedule.idempotency_key:
                for existing in existing_items:
                    if existing.idempotency_key == schedule.idempotency_key:
                        return existing, False
            for existing in existing_items:
                if (
                    existing.blog_id == schedule.blog_id
                    and existing.status in _ACTIVE_STATUSES
                ):
                    raise ContentValidationError(
                        f"Blog '{schedule.blog_id}' already has active schedule "
                        f"'{existing.id}' ({existing.status}). Cancel or wait for "
                        "it before creating another schedule."
                    )
            data["schedules"][schedule.id] = schedule.model_dump(mode="json")
            self.write(data)
        return schedule, True

    async def save_schedule(self, schedule: BlogSchedule) -> BlogSchedule:
        async with self._exclusive():
            data = self._read_data()
            data["schedules"][schedule.id] = schedule.model_dump(mode="json")
            self.write(data)
        return schedule

    async def replace_if_matches(
        self,
        schedule: BlogSchedule,
        *,
        expected_status: BlogScheduleStatus,
        expected_updated_at: datetime,
    ) -> bool:
        """Compare-and-swap a schedule record while holding the file lock."""
        async with self._exclusive():
            data = self._read_data()
            record = data["schedules"].get(schedule.id)
            if not isinstance(record, dict):
                return False
            current = BlogSchedule.model_validate(record)
            if (
                current.status != expected_status
                or current.updated_at != expected_updated_at
            ):
                return False
            data["schedules"][schedule.id] = schedule.model_dump(mode="json")
            self.write(data)
        return True

    async def claim_due_schedule(
        self, schedule_id: str, *, now: datetime | None = None
    ) -> BlogSchedule | None:
        """Atomically move one due schedule to ``publishing``.

        The attempts counter is incremented here so a crash after claiming is
        still visible to the next worker/restart.
        """
        moment = now or utcnow()
        async with self._exclusive():
            data = self._read_data()
            record = data["schedules"].get(schedule_id)
            if not isinstance(record, dict):
                return None
            schedule = BlogSchedule.model_validate(record)
            if schedule.status != "scheduled":
                return None
            if schedule.scheduled_at > moment:
                return None
            if schedule.next_attempt_at is not None and schedule.next_attempt_at > moment:
                return None
            claimed = schedule.model_copy(
                update={
                    "status": "publishing",
                    "attempts": schedule.attempts + 1,
                    "next_attempt_at": None,
                    "updated_at": moment,
                }
            )
            data["schedules"][schedule.id] = claimed.model_dump(mode="json")
            self.write(data)
        return claimed

    async def cancel_schedule(
        self, schedule_id: str, *, now: datetime | None = None
    ) -> BlogSchedule:
        moment = now or utcnow()
        async with self._exclusive():
            data = self._read_data()
            record = data["schedules"].get(schedule_id)
            if not isinstance(record, dict):
                raise CMSNotFoundError(f"Blog schedule '{schedule_id}' was not found.")
            schedule = BlogSchedule.model_validate(record)
            if schedule.status == "cancelled":
                return schedule
            if schedule.status == "publishing":
                raise ContentValidationError(
                    f"Blog schedule '{schedule_id}' is already publishing and "
                    "cannot be cancelled."
                )
            if schedule.status == "published":
                raise ContentValidationError(
                    f"Blog schedule '{schedule_id}' is already published and "
                    "cannot be cancelled."
                )
            cancelled = schedule.model_copy(
                update={
                    "status": "cancelled",
                    "next_attempt_at": None,
                    "updated_at": moment,
                }
            )
            data["schedules"][schedule_id] = cancelled.model_dump(mode="json")
            self.write(data)
        return cancelled
