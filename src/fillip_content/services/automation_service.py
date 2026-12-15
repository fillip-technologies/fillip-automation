"""Automation: scheduled posts, blog-to-social distribution and recurring rules.

Scheduling is backed by the same encrypted JSON store as accounts/posts — no
extra services. Due work runs when `process_due` is called (MCP tool) or from
the optional poll loop (`AUTOMATION_POLL_SECONDS`, off by default). Automatic
publishing only happens for rules the user created and enabled; there is no
per-post approval step. Duplicate prevention uses deterministic idempotency
keys per (automation, blog, platform, account).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    ContentValidationError,
    FillipError,
    SocialAuthError,
    SocialPermissionError,
    SocialRateLimitError,
    SocialRequestError,
)
from fillip_content.integrations.cms.base import CMSClient
from fillip_content.integrations.social.store import SocialStore
from fillip_content.schemas.automation import (
    Automation,
    AutomationTarget,
    AutomationTargetResult,
    AutomationRun,
    DistributeResult,
    ProcessDueResult,
)
from fillip_content.schemas.social import SocialPostDraft, utcnow
from fillip_content.services.social_service import SocialService
from fillip_content.utils.logging import get_logger

log = get_logger("automation_service")


def _next_run(now: datetime, interval_seconds: int, tz_name: str) -> datetime | None:
    if interval_seconds <= 0:
        return None
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc
    local = now.astimezone(tz)
    return (local + timedelta(seconds=interval_seconds)).astimezone(timezone.utc)


class AutomationService:
    def __init__(
        self,
        settings: Settings,
        store: SocialStore,
        social: SocialService,
        cms: CMSClient,
    ) -> None:
        self.settings = settings
        self.store = store
        self.social = social
        self.cms = cms
        self._poll_task: asyncio.Task | None = None

    # ------------------------------------------------------------------- rules

    async def create_automation(self, automation: Automation) -> Automation:
        if not automation.name.strip():
            raise ContentValidationError("An automation name is required.")
        if not automation.targets:
            raise ContentValidationError(
                "An automation needs at least one target account."
            )
        for target in automation.targets:
            account, _ = await self.store.get_account(target.account_id)
            if account.platform != target.platform:
                raise ContentValidationError(
                    f"Target account {account.id} belongs to {account.platform}, "
                    f"not {target.platform}."
                )
        now = utcnow()
        automation.id = automation.id.strip() or f"au_{uuid.uuid4().hex[:12]}"
        automation.created_at = now
        automation.updated_at = now
        automation.last_run_at = None
        automation.last_status = ""
        automation.next_run_at = (
            _next_run(now, automation.interval_seconds, automation.timezone)
            if automation.enabled and automation.mode == "automatic"
            else None
        )
        await self.store.save_automation(automation)
        log.info("Created automation %s (%s)", automation.id, automation.name)
        return automation

    async def list_automations(
        self, *, enabled: bool | None = None
    ) -> list[Automation]:
        return await self.store.list_automations(enabled=enabled)

    async def get_automation(self, automation_id: str) -> Automation:
        return await self.store.get_automation(automation_id)

    async def set_enabled(self, automation_id: str, enabled: bool) -> Automation:
        automation = await self.store.get_automation(automation_id)
        now = utcnow()
        automation.enabled = enabled
        automation.updated_at = now
        if not enabled:
            automation.next_run_at = None
        elif automation.mode == "automatic" and automation.interval_seconds > 0:
            automation.next_run_at = _next_run(
                now, automation.interval_seconds, automation.timezone
            )
        await self.store.save_automation(automation)
        return automation

    async def delete_automation(self, automation_id: str) -> Automation:
        deleted = await self.store.delete_automation(automation_id)
        if deleted is None:
            raise ContentValidationError(
                f"Automation '{automation_id}' was not found."
            )
        return deleted

    async def list_runs(
        self, automation_id: str | None = None, limit: int = 20
    ) -> list[AutomationRun]:
        return await self.store.list_runs(automation_id, limit)

    # --------------------------------------------------------------- execution

    async def _resolve_blog_id(self, automation: Automation) -> str:
        if automation.blog_id.strip():
            return automation.blog_id.strip()
        blogs = await self.cms.list_blogs(status="published", limit=1)
        if blogs.items:
            return blogs.items[0].id
        raise ContentValidationError(
            "No published blog found and the automation has no blog_id. "
            "Publish a blog first or set blog_id on the automation."
        )

    async def _distribute(
        self,
        *,
        blog_id: str,
        targets: list[AutomationTarget],
        idempotency_prefix: str,
        scheduled_at: datetime | None = None,
    ) -> list[AutomationTargetResult]:
        results: list[AutomationTargetResult] = []
        for target in targets:
            result = AutomationTargetResult(
                platform=target.platform, account_id=target.account_id
            )
            try:
                draft: SocialPostDraft = await self.social.generate_post(
                    platform=target.platform,
                    topic="",
                    account_id=target.account_id,
                    source_blog_id=blog_id,
                )
                if scheduled_at is not None:
                    draft.scheduled_at = scheduled_at
                published = await self.social.publish(
                    draft,
                    idempotency_key=(
                        f"{idempotency_prefix}:{blog_id}:"
                        f"{target.platform}:{target.account_id}"
                    ),
                )
                result.post_id = published.post.id
                result.status = (
                    "duplicate" if published.duplicate else published.post.status
                )
            except FillipError as exc:
                result.status = "failed"
                result.error = str(exc)
                log.warning(
                    "Distribution to %s failed: %s", target.platform, exc
                )
            results.append(result)
        return results

    async def distribute_blog(
        self,
        blog_id: str,
        targets: list[AutomationTarget],
        *,
        scheduled_at: datetime | None = None,
    ) -> DistributeResult:
        await self.cms.get_blog(blog_id)
        results = await self._distribute(
            blog_id=blog_id,
            targets=targets,
            idempotency_prefix="distribute",
            scheduled_at=scheduled_at,
        )
        return DistributeResult(blog_id=blog_id, results=results)

    async def run_automation(self, automation_id: str) -> AutomationRun:
        automation = await self.store.get_automation(automation_id)
        run = AutomationRun(
            id=f"run_{uuid.uuid4().hex[:12]}",
            automation_id=automation.id,
            status="running",
        )
        await self.store.save_run(run)
        try:
            blog_id = await self._resolve_blog_id(automation)
            run.blog_id = blog_id
            run.results = await self._distribute(
                blog_id=blog_id,
                targets=automation.targets,
                idempotency_prefix=f"automation:{automation.id}",
            )
            failed = [r for r in run.results if r.status == "failed"]
            run.status = "failed" if failed and len(failed) == len(run.results) else "completed"
            if failed:
                run.error = "; ".join(f"{r.platform}: {r.error}" for r in failed)
        except FillipError as exc:
            run.status = "failed"
            run.error = str(exc)
        finally:
            run.finished_at = utcnow()
            automation.last_run_at = run.finished_at
            automation.last_status = run.status
            automation.updated_at = run.finished_at
            if automation.mode == "automatic" and automation.interval_seconds > 0:
                automation.next_run_at = _next_run(
                    run.finished_at,
                    automation.interval_seconds,
                    automation.timezone,
                )
            await self.store.save_automation(automation)
            await self.store.save_run(run)
        log.info("Automation %s run %s: %s", automation.id, run.id, run.status)
        return run

    # ------------------------------------------------------------- due posting

    async def process_due_posts(self, limit: int = 25) -> ProcessDueResult:
        result = ProcessDueResult()
        now = utcnow()
        scheduled = await self.store.list_posts(status="scheduled", limit=200)
        due = [
            post
            for post in scheduled
            if post.scheduled_at is not None
            and post.scheduled_at <= now
            and (post.next_attempt_at is None or post.next_attempt_at <= now)
        ]
        due.sort(key=lambda item: item.scheduled_at or now)
        for post in due[: max(1, int(limit))]:
            # A disconnected account can never publish this record (a reconnect
            # creates a new account id), so fail permanently instead of retrying.
            try:
                await self.store.get_account(post.account_id)
            except FillipError as exc:
                failed = post.model_copy(
                    update={
                        "status": "failed",
                        "error": str(exc),
                        "attempts": post.attempts + 1,
                        "next_attempt_at": None,
                        "updated_at": utcnow(),
                    }
                )
                await self.store.save_post(failed)
                result.failed += 1
                result.messages.append(f"{post.id}: failed permanently: {exc}")
                continue
            try:
                published = await self.social.publish_scheduled_post(post.id)
                result.published += 1
                result.post_ids.append(published.id)
            except (SocialAuthError, SocialPermissionError) as exc:
                failed = post.model_copy(
                    update={
                        "status": "failed",
                        "error": str(exc),
                        "attempts": post.attempts + 1,
                        "next_attempt_at": None,
                        "updated_at": utcnow(),
                    }
                )
                await self.store.save_post(failed)
                result.failed += 1
                result.messages.append(f"{post.id}: failed permanently: {exc}")
            except (SocialRateLimitError, SocialRequestError) as exc:
                attempts = post.attempts + 1
                if attempts >= self.settings.automation_max_attempts:
                    failed = post.model_copy(
                        update={
                            "status": "failed",
                            "error": str(exc),
                            "attempts": attempts,
                            "next_attempt_at": None,
                            "updated_at": utcnow(),
                        }
                    )
                    await self.store.save_post(failed)
                    result.failed += 1
                    result.messages.append(
                        f"{post.id}: failed after {attempts} attempts: {exc}"
                    )
                else:
                    if isinstance(exc, SocialRateLimitError) and exc.retry_after:
                        delay = exc.retry_after
                    else:
                        delay = min(60 * (2 ** (attempts - 1)), 3600)
                    retry = post.model_copy(
                        update={
                            "error": str(exc),
                            "attempts": attempts,
                            "next_attempt_at": utcnow() + timedelta(seconds=delay),
                            "updated_at": utcnow(),
                        }
                    )
                    await self.store.save_post(retry)
                    result.retried += 1
                    result.messages.append(
                        f"{post.id}: retry {attempts} scheduled in {delay}s: {exc}"
                    )
            except FillipError as exc:
                # Unexpected validation-style failure: fail permanently rather
                # than retrying a post that can never succeed as-is.
                failed = post.model_copy(
                    update={
                        "status": "failed",
                        "error": str(exc),
                        "attempts": post.attempts + 1,
                        "next_attempt_at": None,
                        "updated_at": utcnow(),
                    }
                )
                await self.store.save_post(failed)
                result.failed += 1
                result.messages.append(f"{post.id}: failed: {exc}")
        return result

    async def process_due_automations(self) -> int:
        now = utcnow()
        due = [
            item
            for item in await self.store.list_automations(enabled=True)
            if item.mode == "automatic"
            and item.next_run_at is not None
            and item.next_run_at <= now
        ]
        for automation in due:
            await self.run_automation(automation.id)
        return len(due)

    async def process_due(self, limit: int = 25) -> ProcessDueResult:
        result = await self.process_due_posts(limit=limit)
        result.automations_run = await self.process_due_automations()
        return result

    # ---------------------------------------------------------------- poll loop

    def start_polling(self) -> None:
        interval = self.settings.automation_poll_seconds
        if interval <= 0 or (self._poll_task and not self._poll_task.done()):
            return

        async def loop() -> None:
            while True:
                try:
                    await self.process_due()
                except Exception as exc:  # never kill the MCP server on a job error
                    log.warning("Automation poll cycle failed: %s", exc)
                await asyncio.sleep(interval)

        self._poll_task = asyncio.create_task(loop())
        log.info("Automation poll loop started every %ss", interval)

    async def stop_polling(self) -> None:
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        self._poll_task = None
