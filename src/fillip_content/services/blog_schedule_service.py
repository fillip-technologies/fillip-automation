"""Persistent scheduling and automatic publishing of CMS blog drafts."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    CMSAuthError,
    CMSConflictError,
    CMSNotFoundError,
    CMSRateLimitError,
    CMSRequestError,
    CMSValidationError,
    ConfigurationRequiredError,
    ContentValidationError,
    FillipError,
)
from fillip_content.integrations.storage.blog_schedules import BlogScheduleStore
from fillip_content.schemas.blog_schedule import (
    BlogSchedule,
    BlogScheduleList,
    BlogScheduleStatus,
    ProcessDueBlogSchedulesResult,
)
from fillip_content.schemas.social import utcnow
from fillip_content.services.blog_service import BlogService
from fillip_content.utils.logging import get_logger

log = get_logger("blog_schedule")

# A schedule stuck in "publishing" longer than this is treated as interrupted
# by a crash/disconnect. Never blindly republish: check CMS status first.
_STALE_PUBLISHING_SECONDS = 900

_PERMANENT_ERRORS = (
    ContentValidationError,
    CMSAuthError,
    CMSValidationError,
    CMSNotFoundError,
    CMSConflictError,
    ConfigurationRequiredError,
    PermissionError,
)


class BlogScheduleService:
    def __init__(
        self,
        settings: Settings,
        store: BlogScheduleStore,
        blog_service: BlogService,
    ) -> None:
        self.settings = settings
        self.store = store
        self.blog_service = blog_service

    # ------------------------------------------------------------- time helpers

    def _resolve_timezone(self, name: str | None) -> tuple[str, ZoneInfo]:
        tz_name = (
            (name or "").strip()
            or (self.settings.scheduler_timezone or "").strip()
            or "Asia/Kolkata"
        )
        try:
            return tz_name, ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ContentValidationError(
                f"Unknown timezone '{tz_name}'. Use an IANA timezone such as "
                "Asia/Kolkata or UTC."
            ) from exc

    @staticmethod
    def _to_utc(value: datetime | str, tz: ZoneInfo) -> datetime:
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str) and value.strip():
            text = value.strip()
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError as exc:
                raise ContentValidationError(
                    f"Invalid scheduled_at value '{value}'. Use an ISO-8601 "
                    "datetime such as 2026-12-20T09:30:00."
                ) from exc
        else:
            raise ContentValidationError(
                "scheduled_at is required (ISO-8601 datetime)."
            )
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=tz)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _as_utc_moment(value: datetime | None) -> datetime:
        if value is None:
            return utcnow()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    # ------------------------------------------------------------------ CRUD

    async def schedule_blog(
        self,
        blog_id: str,
        scheduled_at: datetime | str,
        *,
        timezone_name: str = "",
        idempotency_key: str = "",
    ) -> BlogSchedule:
        blog_id = (blog_id or "").strip()
        if not blog_id:
            raise ContentValidationError("A blog_id is required to schedule a blog.")
        tz_name, tz = self._resolve_timezone(timezone_name)
        scheduled_utc = self._to_utc(scheduled_at, tz)
        blog = await self.blog_service.get_blog(blog_id)
        if blog.status == "published":
            raise ContentValidationError(
                f"Blog '{blog_id}' is already published and cannot be scheduled."
            )
        if blog.status != "draft":
            raise ContentValidationError(
                f"Only draft blogs can be scheduled (blog '{blog_id}' is "
                f"'{blog.status}')."
            )
        now = utcnow()
        schedule = BlogSchedule(
            id=f"bs_{uuid.uuid4().hex[:12]}",
            blog_id=blog.id,
            blog_title=blog.title,
            blog_slug=blog.slug,
            scheduled_at=scheduled_utc,
            timezone=tz_name,
            status="scheduled",
            attempts=0,
            last_error="",
            next_attempt_at=None,
            created_at=now,
            updated_at=now,
            idempotency_key=(idempotency_key or "").strip(),
        )
        saved, created = await self.store.create_schedule(schedule)
        log.info(
            "Scheduled blog %s for %s UTC (schedule %s%s)",
            blog.id,
            scheduled_utc.isoformat(),
            saved.id,
            "" if created else ", idempotent match",
        )
        return saved

    async def create_blog_schedule(
        self,
        blog_id: str,
        scheduled_at: datetime | str,
        *,
        timezone_name: str = "",
        idempotency_key: str = "",
    ) -> BlogSchedule:
        return await self.schedule_blog(
            blog_id,
            scheduled_at,
            timezone_name=timezone_name,
            idempotency_key=idempotency_key,
        )

    async def list_schedules(
        self,
        *,
        status: BlogScheduleStatus | None = None,
        blog_id: str = "",
        limit: int = 100,
    ) -> BlogScheduleList:
        items = await self.store.list_schedules(
            status=status,
            blog_id=blog_id.strip() or None,
            limit=limit,
        )
        return BlogScheduleList(items=items, total=len(items))

    async def reschedule_schedule(
        self,
        schedule_id: str,
        scheduled_at: datetime | str,
        *,
        timezone_name: str = "",
        now: datetime | None = None,
    ) -> BlogSchedule:
        """Change the scheduled time of an active or failed blog schedule."""
        target_id = (schedule_id or "").strip()
        if not target_id:
            raise ContentValidationError("A schedule_id is required to reschedule.")
        schedule = await self.store.get_schedule(target_id)
        if schedule is None:
            raise CMSNotFoundError(f"Blog schedule '{target_id}' was not found.")
        if schedule.status not in ("scheduled", "failed"):
            raise ContentValidationError(
                f"Only scheduled or failed blog schedules can be rescheduled "
                f"(schedule '{target_id}' is '{schedule.status}')."
            )
        tz_name, tz = self._resolve_timezone(timezone_name or schedule.timezone)
        scheduled_utc = self._to_utc(scheduled_at, tz)
        blog = await self.blog_service.get_blog(schedule.blog_id)
        if blog.status == "published":
            raise ContentValidationError(
                f"Blog '{schedule.blog_id}' is already published and cannot be rescheduled."
            )
        moment = self._as_utc_moment(now)
        updated = schedule.model_copy(
            update={
                "blog_title": blog.title or schedule.blog_title,
                "blog_slug": blog.slug or schedule.blog_slug,
                "scheduled_at": scheduled_utc,
                "timezone": tz_name,
                "status": "scheduled",
                "attempts": 0,
                "last_error": "",
                "next_attempt_at": None,
                "updated_at": moment,
            }
        )
        saved = await self.store.save_schedule(updated)
        log.info(
            "Rescheduled blog %s to %s UTC (schedule %s)",
            saved.blog_id,
            scheduled_utc.isoformat(),
            saved.id,
        )
        return saved

    async def retry_schedule(
        self, schedule_id: str, *, run_now: bool = True, now: datetime | None = None
    ) -> BlogSchedule:
        """Reset a failed blog schedule and optionally attempt it immediately."""
        target_id = (schedule_id or "").strip()
        if not target_id:
            raise ContentValidationError("A schedule_id is required to retry.")
        schedule = await self.store.get_schedule(target_id)
        if schedule is None:
            raise CMSNotFoundError(f"Blog schedule '{target_id}' was not found.")
        if schedule.status != "failed":
            raise ContentValidationError(
                f"Only failed blog schedules can be retried "
                f"(schedule '{target_id}' is '{schedule.status}')."
            )
        moment = self._as_utc_moment(now)
        retried = schedule.model_copy(
            update={
                "status": "scheduled",
                "scheduled_at": moment,
                "attempts": 0,
                "last_error": "",
                "next_attempt_at": None,
                "updated_at": moment,
            }
        )
        saved = await self.store.save_schedule(retried)
        if run_now:
            await self.process_due(limit=25, now=moment)
            latest = await self.store.get_schedule(saved.id)
            if latest is not None:
                return latest
        return saved

    async def cancel_schedule(
        self, *, schedule_id: str = "", blog_id: str = ""
    ) -> BlogSchedule:
        target_id = (schedule_id or "").strip()
        if not target_id:
            matched = (blog_id or "").strip()
            if not matched:
                raise ContentValidationError(
                    "Provide schedule_id (or blog_id) to cancel a blog schedule."
                )
            items = await self.store.list_schedules(blog_id=matched)
            active = [
                item
                for item in items
                if item.status in ("scheduled", "publishing")
            ]
            if not active:
                raise ContentValidationError(
                    f"No active schedule was found for blog '{matched}'."
                )
            active.sort(key=lambda item: item.created_at, reverse=True)
            target_id = active[0].id
        cancelled = await self.store.cancel_schedule(target_id, now=utcnow())
        log.info("Cancelled blog schedule %s", cancelled.id)
        return cancelled

    # ------------------------------------------------------------- due processing

    def _retry_delay(self, attempts: int, exc: Exception) -> float:
        max_seconds = max(1, int(self.settings.blog_schedule_retry_max_seconds))
        if isinstance(exc, CMSRateLimitError) and exc.retry_after is not None:
            return float(min(max(0.0, float(exc.retry_after)), max_seconds))
        base = max(0, int(self.settings.blog_schedule_retry_base_seconds))
        delay = base * (2 ** max(0, attempts - 1))
        return float(min(delay, max_seconds))

    async def _recover_stale_publishing(
        self, moment: datetime, result: ProcessDueBlogSchedulesResult
    ) -> None:
        cutoff = moment - timedelta(seconds=_STALE_PUBLISHING_SECONDS)
        stale_items = await self.store.list_schedules(status="publishing")
        for stale in stale_items:
            if stale.updated_at > cutoff:
                continue
            try:
                blog = await self.blog_service.get_blog(stale.blog_id)
            except FillipError as exc:
                failed = stale.model_copy(
                    update={
                        "status": "failed",
                        "last_error": (
                            "Publication was interrupted before completion and the "
                            f"blog could not be checked ({exc}). Verify in the CMS "
                            "before scheduling again."
                        ),
                        "next_attempt_at": None,
                        "updated_at": moment,
                    }
                )
                if not await self.store.replace_if_matches(
                    failed,
                    expected_status="publishing",
                    expected_updated_at=stale.updated_at,
                ):
                    continue
                result.failed += 1
                result.messages.append(
                    f"{stale.id}: failed (interrupted publication; blog check failed)"
                )
                continue
            if blog.status == "published":
                recovered = stale.model_copy(
                    update={
                        "status": "published",
                        "published_at": stale.published_at
                        or blog.published_at
                        or moment,
                        "published_url": blog.url or stale.published_url,
                        "last_error": "",
                        "next_attempt_at": None,
                        "updated_at": moment,
                    }
                )
                if not await self.store.replace_if_matches(
                    recovered,
                    expected_status="publishing",
                    expected_updated_at=stale.updated_at,
                ):
                    continue
                result.messages.append(
                    f"{stale.id}: recovered as published (already published in CMS)"
                )
            else:
                failed = stale.model_copy(
                    update={
                        "status": "failed",
                        "last_error": (
                            "Publication was interrupted before completion. Verify "
                            "the blog in the CMS before scheduling it again to "
                            "avoid a duplicate."
                        ),
                        "next_attempt_at": None,
                        "updated_at": moment,
                    }
                )
                if not await self.store.replace_if_matches(
                    failed,
                    expected_status="publishing",
                    expected_updated_at=stale.updated_at,
                ):
                    continue
                result.failed += 1
                result.messages.append(
                    f"{stale.id}: failed permanently (publishing interrupted; "
                    "verify in CMS before rescheduling)"
                )

    async def process_due(
        self,
        limit: int = 25,
        *,
        now: datetime | None = None,
    ) -> ProcessDueBlogSchedulesResult:
        moment = self._as_utc_moment(now)
        result = ProcessDueBlogSchedulesResult()
        await self._recover_stale_publishing(moment, result)

        scheduled = await self.store.list_schedules(status="scheduled")
        due = [
            item
            for item in scheduled
            if item.scheduled_at <= moment
            and (item.next_attempt_at is None or item.next_attempt_at <= moment)
        ]
        due.sort(key=lambda item: (item.scheduled_at, item.created_at))
        max_attempts = max(1, int(self.settings.automation_max_attempts))
        for item in due[: max(1, int(limit))]:
            claimed = await self.store.claim_due_schedule(item.id, now=moment)
            if claimed is None:
                # Another worker/process claimed or cancelled it first.
                continue
            try:
                published = await self.blog_service.publish_blog(claimed.blog_id)
                if published.status != "published":
                    raise ContentValidationError(
                        published.message
                        or f"CMS publish returned status '{published.status}'."
                    )
                done = claimed.model_copy(
                    update={
                        "status": "published",
                        "published_at": published.published_at or moment,
                        "published_url": published.url,
                        "last_error": "",
                        "next_attempt_at": None,
                        "updated_at": moment,
                    }
                )
                await self.store.save_schedule(done)
                result.published += 1
                result.schedule_ids.append(done.id)
                result.blog_ids.append(done.blog_id)
                result.messages.append(
                    f"{done.id}: published blog {done.blog_id} ({done.published_url})"
                )
            except _PERMANENT_ERRORS as exc:
                failed = claimed.model_copy(
                    update={
                        "status": "failed",
                        "last_error": str(exc),
                        "next_attempt_at": None,
                        "updated_at": moment,
                    }
                )
                await self.store.save_schedule(failed)
                result.failed += 1
                result.messages.append(
                    f"{claimed.id}: failed permanently: {exc}"
                )
            except (
                CMSRateLimitError,
                CMSRequestError,
                OSError,
                TimeoutError,
            ) as exc:
                attempts = claimed.attempts
                if attempts >= max_attempts:
                    failed = claimed.model_copy(
                        update={
                            "status": "failed",
                            "last_error": str(exc),
                            "next_attempt_at": None,
                            "updated_at": moment,
                        }
                    )
                    await self.store.save_schedule(failed)
                    result.failed += 1
                    result.messages.append(
                        f"{claimed.id}: failed after {attempts} attempts: {exc}"
                    )
                else:
                    delay = self._retry_delay(attempts, exc)
                    retry = claimed.model_copy(
                        update={
                            "status": "scheduled",
                            "last_error": str(exc),
                            "next_attempt_at": moment + timedelta(seconds=delay),
                            "updated_at": moment,
                        }
                    )
                    await self.store.save_schedule(retry)
                    result.retried += 1
                    result.messages.append(
                        f"{claimed.id}: retry {attempts} scheduled in {delay:g}s: {exc}"
                    )
            except FillipError as exc:
                failed = claimed.model_copy(
                    update={
                        "status": "failed",
                        "last_error": str(exc),
                        "next_attempt_at": None,
                        "updated_at": moment,
                    }
                )
                await self.store.save_schedule(failed)
                result.failed += 1
                result.messages.append(f"{claimed.id}: failed permanently: {exc}")
            except Exception as exc:  # noqa: BLE001 - bounded retry for unexpected errors
                attempts = claimed.attempts
                if attempts >= max_attempts:
                    failed = claimed.model_copy(
                        update={
                            "status": "failed",
                            "last_error": f"{type(exc).__name__}: {exc}",
                            "next_attempt_at": None,
                            "updated_at": moment,
                        }
                    )
                    await self.store.save_schedule(failed)
                    result.failed += 1
                    result.messages.append(
                        f"{claimed.id}: failed after {attempts} attempts: "
                        f"{type(exc).__name__}: {exc}"
                    )
                else:
                    delay = self._retry_delay(attempts, exc)
                    retry = claimed.model_copy(
                        update={
                            "status": "scheduled",
                            "last_error": f"{type(exc).__name__}: {exc}",
                            "next_attempt_at": moment + timedelta(seconds=delay),
                            "updated_at": moment,
                        }
                    )
                    await self.store.save_schedule(retry)
                    result.retried += 1
                    result.messages.append(
                        f"{claimed.id}: retry {attempts} scheduled in {delay:g}s: "
                        f"{type(exc).__name__}: {exc}"
                    )
        return result
