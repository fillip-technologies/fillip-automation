"""AI Autopilot orchestration: one-click publishing and content campaigns.

This service deliberately composes the existing building blocks instead of
re-implementing them:

* research, keyword, outline, article and SEO generation come from
  :class:`BlogService` / :class:`ResearchService` / :class:`SeoService`;
* featured images come from :class:`MediaService`;
* publishing readiness comes from :class:`ValidationService`;
* drafts and publication go through the CMS via :class:`BlogService`;
* scheduled publication is delegated to :class:`BlogScheduleService`, so the
  existing scheduler worker remains the only publication loop.

State is persisted per run and per campaign post so an interrupted process can
resume from the last completed stage instead of regenerating everything.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import autopilot as planner_prompt
from fillip_content.config.settings import Settings
from fillip_content.errors import CMSNotFoundError, ContentValidationError, FillipError
from fillip_content.integrations.storage.autopilot import AutopilotStore
from fillip_content.schemas.autopilot import (
    AutopilotArtifacts,
    AutopilotCampaign,
    AutopilotCampaignInput,
    AutopilotCampaignList,
    AutopilotCampaignPost,
    AutopilotCampaignStatus,
    AutopilotCampaignTotals,
    AutopilotCampaignView,
    AutopilotPostStatus,
    AutopilotProcessResult,
    AutopilotRun,
    AutopilotRunList,
    AutopilotStatus,
    AutopilotStep,
    AutopilotTopicPlan,
)
from fillip_content.schemas.blog import Blog, BlogInput, BlogOutline, slugify
from fillip_content.schemas.common import MediaAsset, TopicResearch, ValidationReport
from fillip_content.schemas.seo import KeywordResearch, SeoMetadata
from fillip_content.schemas.social import utcnow
from fillip_content.services.blog_schedule_service import BlogScheduleService
from fillip_content.services.blog_service import BlogService
from fillip_content.utils.logging import get_logger

log = get_logger("autopilot")

# A generation claim older than this is assumed to belong to a crashed worker.
_STALE_GENERATING_SECONDS = 900
# Cap watcher sleeps so a reschedule made from another screen/process is picked
# up promptly even when global background polling is disabled.
_SCHEDULE_WATCH_MAX_SLEEP_SECONDS = 30.0
_STALE_BLOG_PUBLISHING_SECONDS = 900
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_STEP_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("research", "Researching"),
    ("select_topic", "Selecting Topic"),
    ("writing", "Writing"),
    ("seo", "SEO"),
    ("creating_image", "Image"),
    ("publishing", "Publishing"),
    ("completed", "Completed"),
)
_ACTION_STEPS = ("research", "select_topic", "writing", "seo", "creating_image", "publishing")


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return utcnow()
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


_TOPIC_STOPWORDS = frozenset(
    {"a", "an", "and", "for", "how", "in", "of", "on", "the", "to", "what", "why", "with", "your"}
)


def _normalize_topic(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _stem_token(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("sses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _topic_tokens(value: str) -> set[str]:
    return {
        _stem_token(token)
        for token in _normalize_topic(value).split()
        if token not in _TOPIC_STOPWORDS
    }


def _topics_match(left: str, right: str) -> bool:
    """Return True when two topics are effectively the same subject."""
    a = _normalize_topic(left)
    b = _normalize_topic(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 20 and len(b) >= 20 and (a in b or b in a):
        return True
    if SequenceMatcher(None, a, b).ratio() >= 0.9:
        return True
    a_tokens = _topic_tokens(left)
    b_tokens = _topic_tokens(right)
    if not a_tokens or not b_tokens:
        return False
    overlap = len(a_tokens & b_tokens)
    union = len(a_tokens | b_tokens)
    return union > 0 and (overlap / union) >= 0.75


def _normalize_destination(value: str | None) -> str:
    destination = (value or "website").strip().lower()
    if destination != "website":
        raise ContentValidationError(
            f"Unsupported destination '{value}'. Autopilot currently publishes "
            "to the configured website (CMS). Use Automations for social sharing."
        )
    return destination


def _resolve_timezone(name: str | None, fallback: str = "UTC") -> tuple[str, ZoneInfo]:
    tz_name = (name or "").strip() or (fallback or "").strip() or "UTC"
    try:
        return tz_name, ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ContentValidationError(
            f"Unknown timezone '{tz_name}'. Use an IANA timezone such as "
            "Asia/Kolkata or UTC."
        ) from exc


def compute_campaign_slots(
    *,
    start_date: str,
    preferred_time: str,
    frequency: str,
    custom_interval_days: int,
    timezone_name: str,
    count: int,
    fallback_timezone: str = "UTC",
) -> list[datetime]:
    """Calculate the UTC publication slots for a campaign.

    Local wall-clock time is preserved (for example, 09:00 in Asia/Kolkata stays
    09:00 across daylight-saving changes in other zones).
    """
    if count < 1:
        raise ContentValidationError("A campaign needs at least one post.")
    try:
        first_day = date.fromisoformat((start_date or "").strip())
    except ValueError as exc:
        raise ContentValidationError(
            "start_date must be a calendar date such as 2026-12-20."
        ) from exc
    match = _TIME_RE.match((preferred_time or "").strip())
    if not match:
        raise ContentValidationError(
            "preferred_time must use 24-hour HH:MM, for example 09:30."
        )
    hour, minute = int(match.group(1)), int(match.group(2))
    step = {
        "daily": 1,
        "alternate_days": 2,
        "weekly": 7,
        "custom": max(1, int(custom_interval_days or 0)),
    }.get(frequency)
    if step is None:
        raise ContentValidationError(
            "frequency must be daily, alternate_days, weekly or custom."
        )
    if frequency == "custom" and custom_interval_days < 1:
        raise ContentValidationError(
            "custom_interval_days must be at least 1 for a custom frequency."
        )
    _, tz = _resolve_timezone(timezone_name, fallback=fallback_timezone)
    slots: list[datetime] = []
    for index in range(count):
        local_day = first_day + timedelta(days=step * index)
        local_moment = datetime(
            local_day.year,
            local_day.month,
            local_day.day,
            hour,
            minute,
            tzinfo=tz,
        )
        slots.append(local_moment.astimezone(timezone.utc))
    return slots


class AutopilotService:
    def __init__(
        self,
        settings: Settings,
        store: AutopilotStore,
        blog_service: BlogService,
        blog_schedules: BlogScheduleService,
        ai_factory: Callable[[], AIProvider],
    ) -> None:
        self.settings = settings
        self.store = store
        self.blog_service = blog_service
        self.blog_schedules = blog_schedules
        self._ai_factory = ai_factory
        self._run_tasks: dict[str, asyncio.Task] = {}
        self._active_runs: set[str] = set()
        self._drain_task: asyncio.Task | None = None
        self._drain_requested = False
        self._schedule_watcher: asyncio.Task | None = None
        self._schedule_wake = asyncio.Event()
        self._closed = False

    # ------------------------------------------------------------------ status

    def status(self) -> AutopilotStatus:
        cms_mode = self.blog_service.cms.mode
        return AutopilotStatus(
            cms_mode=cms_mode,
            simulated_publishing=cms_mode == "mock",
            image_generation_configured=self.blog_service.media.provider is not None,
            timezone=self.settings.scheduler_timezone or "UTC",
            batch_size=max(1, int(self.settings.autopilot_batch_size)),
            enabled=bool(self.settings.autopilot_enabled),
            default_mode=self.settings.autopilot_default_mode,
            default_frequency=self.settings.autopilot_default_frequency,
            default_time=self.settings.autopilot_default_time,
            max_campaign_posts=max(
                1, int(self.settings.autopilot_max_campaign_posts)
            ),
        )

    def _ensure_enabled(self) -> None:
        if not self.settings.autopilot_enabled:
            raise ContentValidationError(
                "AI Autopilot is disabled in Settings. Enable it before starting "
                "a run or campaign."
            )

    # -------------------------------------------------------------- one-click

    async def start_one_click(
        self,
        *,
        idempotency_key: str = "",
        background: bool = True,
    ) -> AutopilotRun:
        """Create (or idempotently reuse) a one-click autonomous run."""
        self._ensure_enabled()
        key = (idempotency_key or "").strip()
        if key:
            existing = await self.store.find_run_by_idempotency(key)
            if existing is not None:
                if existing.status == "running" and background:
                    self._kick_run(existing.id)
                return existing
        moment = utcnow()
        run = AutopilotRun(
            id=f"ap_{uuid.uuid4().hex[:12]}",
            idempotency_key=key,
            status="running",
            stage="research",
            steps=[
                AutopilotStep(key=step_key, label=label)
                for step_key, label in _STEP_DEFINITIONS
            ],
            created_at=moment,
            updated_at=moment,
            started_at=moment,
        )
        saved, created = await self.store.create_run(run)
        if not created:
            return saved
        if background:
            self._kick_run(saved.id)
        return saved

    async def run_one_click(self, *, idempotency_key: str = "") -> AutopilotRun:
        """Run the complete one-click workflow inline (used by tests/tools)."""
        self._ensure_enabled()
        run = await self.start_one_click(
            idempotency_key=idempotency_key, background=False
        )
        return await self.execute_run(run.id)

    async def retry_run(
        self, run_id: str, *, background: bool = True
    ) -> AutopilotRun:
        run = await self.store.get_run(run_id)
        if run is None:
            raise CMSNotFoundError(f"Autopilot run '{run_id}' was not found.")
        if run.status != "failed":
            raise ContentValidationError(
                "Only failed runs can be retried. This run is "
                f"'{run.status}'."
            )
        failed_step = next(
            (step for step in run.steps if step.status == "failed"), None
        )
        if failed_step is not None:
            failed_step.status = "pending"
            failed_step.message = ""
            failed_step.started_at = None
            failed_step.finished_at = None
        run.status = "running"
        run.attempt += 1
        run.error = ""
        run.error_code = ""
        run.finished_at = None
        run.updated_at = utcnow()
        run.stage = failed_step.key if failed_step is not None else "research"
        await self.store.save_run(run)
        if background:
            self._kick_run(run.id)
        return run

    async def execute_run(self, run_id: str) -> AutopilotRun:
        """Execute or resume a persisted run from its first unfinished stage."""
        if run_id in self._active_runs:
            existing = await self.store.get_run(run_id)
            if existing is not None:
                return existing
        self._active_runs.add(run_id)
        try:
            return await self._execute_run(run_id)
        finally:
            self._active_runs.discard(run_id)

    async def wait_for_run(
        self, run_id: str, *, timeout: float = 120.0
    ) -> AutopilotRun:
        """Wait for a background run, or execute it inline when needed."""
        task = self._run_tasks.get(run_id)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
            except asyncio.TimeoutError:
                pass
        run = await self.store.get_run(run_id)
        if run is None:
            raise CMSNotFoundError(f"Autopilot run '{run_id}' was not found.")
        if run.status == "running" and (task is None or task.done()):
            run = await self.execute_run(run_id)
        return run

    async def list_runs(self, *, limit: int = 20) -> AutopilotRunList:
        items = await self.store.list_runs(limit=limit)
        return AutopilotRunList(items=items, total=len(items))

    async def get_run(self, run_id: str) -> AutopilotRun:
        run = await self.store.get_run(run_id)
        if run is None:
            raise CMSNotFoundError(f"Autopilot run '{run_id}' was not found.")
        return run

    # ------------------------------------------------------------ run internals

    async def _execute_run(self, run_id: str) -> AutopilotRun:
        run = await self.store.get_run(run_id)
        if run is None:
            raise CMSNotFoundError(f"Autopilot run '{run_id}' was not found.")
        if run.status in ("completed", "failed"):
            return run

        run.status = "running"
        run.error = ""
        run.error_code = ""
        run.finished_at = None
        run.updated_at = utcnow()
        await self._migrate_steps(run)
        await self.store.save_run(run)

        current_key = "research"
        try:
            for step_key in _ACTION_STEPS:
                step = next(
                    (item for item in run.steps if item.key == step_key), None
                )
                if step is None or step.status in ("completed", "skipped"):
                    continue
                current_key = step_key
                await self._set_step(run, step_key, "running")
                if step_key == "research":
                    await self._run_research(run)
                elif step_key == "select_topic":
                    await self._run_select_topic(run)
                elif step_key == "writing":
                    await self._run_writing(run)
                elif step_key == "seo":
                    await self._run_seo(run)
                elif step_key == "creating_image":
                    skipped = await self._run_image(run)
                    if skipped:
                        await self._set_step(
                            run,
                            "creating_image",
                            "skipped",
                            "No image service is configured, so the article was "
                            "prepared without a new featured image.",
                        )
                        run.stage = "publishing"
                        run.updated_at = utcnow()
                        await self.store.save_run(run)
                        continue
                elif step_key == "publishing":
                    await self._run_publishing(run)
                await self._set_step(run, step_key, "completed")
                next_step = _ACTION_STEPS[
                    _ACTION_STEPS.index(step_key) + 1
                ] if step_key != _ACTION_STEPS[-1] else "completed"
                run.stage = next_step
                run.updated_at = utcnow()
                await self.store.save_run(run)

            completed = next(
                (item for item in run.steps if item.key == "completed"), None
            )
            if completed is not None:
                completed.status = "completed"
                completed.finished_at = utcnow()
            run.status = "completed"
            run.stage = "completed"
            run.finished_at = utcnow()
            run.updated_at = run.finished_at
            await self.store.save_run(run)
            log.info("Autopilot run %s completed (%s)", run.id, run.published_url)
            return run
        except Exception as exc:  # noqa: BLE001 - persist a user-facing failure
            message = self._error_message(exc)
            if isinstance(exc, (ContentValidationError, FillipError)):
                log.warning("Autopilot run %s failed: %s", run.id, message)
            else:
                log.exception("Autopilot run %s failed unexpectedly", run.id)
            run.status = "failed"
            run.stage = current_key
            run.error = message
            run.error_code = type(exc).__name__
            run.finished_at = utcnow()
            run.updated_at = run.finished_at
            for step in run.steps:
                if step.key == current_key and step.status == "running":
                    step.status = "failed"
                    step.message = message
                    step.finished_at = run.finished_at
            await self.store.save_run(run)
            return run

    async def _migrate_steps(self, run: AutopilotRun) -> None:
        """Add newly introduced steps (such as SEO) to older persisted runs."""
        order = {key: index for index, (key, _) in enumerate(_STEP_DEFINITIONS)}
        existing = {step.key for step in run.steps}
        changed = False
        for key, label in _STEP_DEFINITIONS:
            if key not in existing:
                run.steps.append(AutopilotStep(key=key, label=label))
                changed = True
        if changed:
            run.steps.sort(key=lambda step: order.get(step.key, len(order)))

    async def _set_step(
        self,
        run: AutopilotRun,
        key: str,
        status: str,
        message: str = "",
    ) -> None:
        moment = utcnow()
        for step in run.steps:
            if step.key != key:
                continue
            step.status = status  # type: ignore[assignment]
            if message:
                step.message = message
            if status == "running" and step.started_at is None:
                step.started_at = moment
            if status in ("completed", "skipped", "failed"):
                step.finished_at = moment
        if status == "running":
            run.stage = key
        run.updated_at = moment
        await self.store.save_run(run)

    @staticmethod
    def _add_warning(container: object, message: str) -> None:
        warnings = getattr(container, "warnings", None)
        if isinstance(warnings, list) and message not in warnings:
            warnings.append(message)

    def _default_category(self) -> str:
        return self.settings.category_list[0] if self.settings.category_list else ""

    def _default_language(self) -> str:
        return self.settings.default_language or "en"

    def _research_seed(self) -> str:
        return (
            ", ".join(self.settings.category_list)
            or self.settings.company_name
            or "business technology"
        )

    async def _discover_research(self, language: str) -> TopicResearch:
        return await self.blog_service.research.research_topic(
            self._research_seed(), language=language
        )

    async def _run_research(self, run: AutopilotRun) -> None:
        run.discovery_research = await self._discover_research(
            self._default_language()
        )
        run.updated_at = utcnow()
        await self.store.save_run(run)

    async def _run_select_topic(self, run: AutopilotRun) -> None:
        avoid = await self._collect_avoid_topics()
        topics = await self._plan_topics(
            count=5,
            min_count=1,
            avoid=avoid,
            discovery=run.discovery_research,
            language=self._default_language(),
        )
        run.topic_plan = AutopilotTopicPlan(topics=topics)
        run.topic = topics[0]
        run.updated_at = utcnow()
        await self.store.save_run(run)

    async def _run_writing(self, run: AutopilotRun) -> None:
        topic = (run.topic or "").strip()
        if not topic:
            raise ContentValidationError(
                "No topic was selected. Retry the run to choose a fresh topic."
            )
        category = self._default_category()
        language = self._default_language()
        artifacts = run.artifacts

        research = artifacts.research
        if research is None:
            research = await self.blog_service.research.research_topic(
                topic, language=language
            )
            artifacts.research = research
            run.updated_at = utcnow()
            await self.store.save_run(run)

        keywords = artifacts.keywords
        if keywords is None:
            keywords = await self.blog_service.seo.research_keywords(
                topic, research=research, language=language
            )
            artifacts.keywords = keywords
            run.updated_at = utcnow()
            await self.store.save_run(run)

        outline = artifacts.outline
        if outline is None:
            outline = await self.blog_service.generate_outline(
                topic=topic,
                keywords=keywords,
                category=category,
                target_word_count=1200,
                research_summary=research.summary,
                key_points=research.key_points,
                language=language,
            )
            artifacts.outline = outline
            run.updated_at = utcnow()
            await self.store.save_run(run)

        article = artifacts.article
        if article is None:
            article = await self.blog_service.generate_article(
                topic=topic,
                outline=outline,
                keywords=keywords,
                category=category,
                target_word_count=1200,
                language=language,
            )
            artifacts.article = article
            run.updated_at = utcnow()
            await self.store.save_run(run)

    async def _run_seo(self, run: AutopilotRun) -> None:
        artifacts = run.artifacts
        if artifacts.metadata is not None:
            return
        article = artifacts.article
        keywords = artifacts.keywords
        if article is None or keywords is None:
            raise ContentValidationError(
                "The article is incomplete, so SEO metadata cannot be generated."
            )
        category = self._default_category()
        language = self._default_language()
        artifacts.metadata = await self.blog_service.seo.generate_metadata(
            title=article.title,
            body_markdown=article.body_markdown,
            keywords=keywords,
            category=category or article.category,
            excerpt=article.excerpt,
            language=language,
        )
        run.updated_at = utcnow()
        await self.store.save_run(run)

    async def _run_image(self, run: AutopilotRun) -> bool:
        artifacts = run.artifacts
        if artifacts.image is not None:
            return False
        if self.blog_service.media.provider is None:
            artifacts.image_skipped = True
            self._add_warning(
                run,
                "Featured image omitted: no image service is configured.",
            )
            run.updated_at = utcnow()
            await self.store.save_run(run)
            return True
        article = artifacts.article
        keywords = artifacts.keywords
        if article is None or keywords is None:
            raise ContentValidationError(
                "The article is incomplete, so a featured image cannot be created."
            )
        image = await self.blog_service.media.generate_and_upload(
            title=article.title,
            category=self._default_category() or article.category,
            focus_keyword=keywords.primary_keyword,
        )
        if image is None:
            raise ContentValidationError(
                "The image service did not return a usable featured image."
            )
        artifacts.image = image
        run.updated_at = utcnow()
        await self.store.save_run(run)
        return False

    async def _run_publishing(self, run: AutopilotRun) -> None:
        if run.blog_id:
            blog = await self.blog_service.get_blog(run.blog_id)
        else:
            blog_input = self._blog_input_from_artifacts(
                run.artifacts,
                category=self._default_category(),
                language=self._default_language(),
            )
            blog = await self.blog_service.save_draft(
                blog_input,
                idempotency_key=f"autopilot-run:{run.id}:draft",
            )
            run.blog_id = blog.id
            run.title = blog.title
            run.slug = blog.slug
            run.excerpt = blog.excerpt
            run.blog_url = blog.url
            run.updated_at = utcnow()
            await self.store.save_run(run)

        run.title = run.title or blog.title
        run.slug = run.slug or blog.slug
        run.excerpt = run.excerpt or blog.excerpt
        run.blog_url = run.blog_url or blog.url
        run.updated_at = utcnow()
        await self.store.save_run(run)

        prepared = BlogInput.model_validate(blog.model_dump())
        report = self.blog_service.validation.validate(prepared, strict=True)
        for warning in report.warnings:
            self._add_warning(run, warning)
        if not report.valid:
            run.updated_at = utcnow()
            await self.store.save_run(run)
            raise ContentValidationError(
                "Publishing blocked by validation: " + " ".join(report.errors)
            )

        result = await self.blog_service.publish_blog(run.blog_id)
        if result.status != "published":
            raise ContentValidationError(
                result.message
                or f"The website reported status '{result.status}' instead of published."
            )
        run.title = run.title or blog.title
        run.slug = run.slug or blog.slug
        run.excerpt = run.excerpt or blog.excerpt
        run.blog_url = result.url or run.blog_url
        run.published_url = result.url
        run.published_at = result.published_at or utcnow()
        run.simulated = bool(result.simulated)
        run.updated_at = utcnow()
        await self.store.save_run(run)

    # --------------------------------------------------------------- campaigns

    async def create_campaign(
        self,
        payload: AutopilotCampaignInput,
        *,
        background: bool = True,
        now: datetime | None = None,
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        self._ensure_enabled()
        name = (payload.name or "").strip()
        if not name:
            raise ContentValidationError("A campaign name is required.")
        max_posts = max(1, int(self.settings.autopilot_max_campaign_posts))
        if payload.posts_count > max_posts:
            raise ContentValidationError(
                f"Campaign posts_count ({payload.posts_count}) exceeds the "
                f"configured maximum of {max_posts} posts. Adjust the campaign "
                "size or raise the maximum in Settings."
            )
        fields_set = getattr(payload, "model_fields_set", set())
        mode = (
            payload.mode
            if "mode" in fields_set
            else self.settings.autopilot_default_mode
        )
        frequency = (
            payload.frequency
            if "frequency" in fields_set
            else self.settings.autopilot_default_frequency
        )
        preferred_time = (
            payload.preferred_time
            if "preferred_time" in fields_set
            else self.settings.autopilot_default_time
        )
        key = (payload.idempotency_key or "").strip()
        if key:
            existing = await self.store.find_campaign_by_idempotency(key)
            if existing is not None:
                return await self.get_campaign_view(existing.id, now=moment)
        destination = _normalize_destination(payload.destination)
        tz_name, _ = _resolve_timezone(
            payload.timezone or self.settings.scheduler_timezone,
            fallback=self.settings.scheduler_timezone or "UTC",
        )
        slots = compute_campaign_slots(
            start_date=payload.start_date,
            preferred_time=preferred_time,
            frequency=frequency,
            custom_interval_days=payload.custom_interval_days,
            timezone_name=tz_name,
            count=payload.posts_count,
            fallback_timezone=self.settings.scheduler_timezone or "UTC",
        )
        language = payload.language or self._default_language()
        avoid = await self._collect_avoid_topics()
        discovery = await self._discover_research(language)
        topics = await self._plan_topics(
            count=payload.posts_count,
            avoid=avoid,
            discovery=discovery,
            language=language,
        )
        interval_days = {
            "daily": 1,
            "alternate_days": 2,
            "weekly": 7,
            "custom": max(1, int(payload.custom_interval_days or 0)),
        }[frequency]
        campaign = AutopilotCampaign(
            id=f"apc_{uuid.uuid4().hex[:12]}",
            name=name,
            mode=mode,
            status="active",
            posts_count=payload.posts_count,
            start_date=payload.start_date,
            frequency=frequency,
            interval_days=interval_days,
            preferred_time=preferred_time,
            timezone=tz_name,
            destination=destination,
            category=payload.category,
            language=payload.language,
            target_word_count=payload.target_word_count,
            idempotency_key=key,
            posts=[
                AutopilotCampaignPost(
                    id=f"apcp_{uuid.uuid4().hex[:10]}",
                    order=index + 1,
                    topic=topic,
                    scheduled_at=slots[index],
                    status="pending",
                    created_at=moment,
                    updated_at=moment,
                )
                for index, topic in enumerate(topics)
            ],
            created_at=moment,
            updated_at=moment,
        )
        saved, created = await self.store.create_campaign(campaign)
        if created and background:
            self.kick()
        return await self.get_campaign_view(saved.id, now=moment)

    async def list_campaigns(
        self,
        *,
        status: AutopilotCampaignStatus | None = None,
        limit: int = 100,
        now: datetime | None = None,
    ) -> AutopilotCampaignList:
        moment = _as_utc(now)
        await self.sync_campaigns(now=moment)
        campaigns = await self.store.list_campaigns(status=status, limit=limit)
        views = [self._campaign_view(item, moment) for item in campaigns]
        return AutopilotCampaignList(items=views, total=len(views))

    async def get_campaign_view(
        self,
        campaign_id: str,
        *,
        now: datetime | None = None,
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        await self.sync_campaigns(now=moment, campaign_id=campaign_id)
        campaign = await self.store.get_campaign(campaign_id)
        if campaign is None:
            raise CMSNotFoundError(f"Campaign '{campaign_id}' was not found.")
        return self._campaign_view(campaign, moment)

    async def _get_campaign(self, campaign_id: str) -> AutopilotCampaign:
        campaign = await self.store.get_campaign(campaign_id)
        if campaign is None:
            raise CMSNotFoundError(f"Campaign '{campaign_id}' was not found.")
        return campaign

    async def pause_campaign(
        self, campaign_id: str, *, now: datetime | None = None
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        await self.sync_campaigns(now=moment, campaign_id=campaign_id)
        campaign = await self._get_campaign(campaign_id)
        if campaign.status != "active":
            raise ContentValidationError(
                "Only active campaigns can be paused "
                f"(this campaign is '{campaign.status}')."
            )
        schedule_ids = [
            post.schedule_id
            for post in campaign.posts
            if post.status == "scheduled" and post.schedule_id
        ]

        def _pause(item: AutopilotCampaign) -> None:
            item.status = "paused"
            item.paused_at = moment
            item.updated_at = moment
            for post in item.posts:
                if post.status == "scheduled":
                    post.status = "paused"
                    post.updated_at = moment

        await self.store.mutate_campaign(campaign_id, _pause)
        for schedule_id in schedule_ids:
            try:
                await self.blog_schedules.cancel_schedule(schedule_id=schedule_id)
            except FillipError as exc:
                # Already publishing/published schedules cannot be cancelled.
                # Sync below reflects the real outcome without deleting content.
                log.warning(
                    "Campaign %s could not cancel schedule %s: %s",
                    campaign_id,
                    schedule_id,
                    exc,
                )
        await self.sync_campaigns(now=moment, campaign_id=campaign_id)
        return await self.get_campaign_view(campaign_id, now=moment)

    async def resume_campaign(
        self,
        campaign_id: str,
        *,
        background: bool = True,
        now: datetime | None = None,
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        campaign = await self._get_campaign(campaign_id)
        if campaign.status != "paused":
            raise ContentValidationError(
                "Only paused campaigns can be resumed "
                f"(this campaign is '{campaign.status}')."
            )

        def _resume(item: AutopilotCampaign) -> None:
            item.status = "active"
            item.paused_at = None
            item.updated_at = moment
            for post in item.posts:
                if post.status == "paused":
                    post.status = "pending"
                    post.updated_at = moment
                elif (
                    item.mode == "auto_publish"
                    and post.status == "draft"
                    and post.blog_id
                ):
                    post.status = "pending"
                    post.updated_at = moment
                elif post.status == "draft" and post.approved_at is not None:
                    post.status = "pending"
                    post.updated_at = moment

        await self.store.mutate_campaign(campaign_id, _resume)
        if background:
            self.kick()
        return await self.get_campaign_view(campaign_id, now=moment)

    async def cancel_campaign(
        self, campaign_id: str, *, now: datetime | None = None
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        await self.sync_campaigns(now=moment, campaign_id=campaign_id)
        campaign = await self._get_campaign(campaign_id)
        if campaign.status == "cancelled":
            return await self.get_campaign_view(campaign_id, now=moment)
        if campaign.status == "completed":
            raise ContentValidationError(
                "A completed campaign cannot be cancelled."
            )
        schedule_ids = [
            post.schedule_id
            for post in campaign.posts
            if post.schedule_id and post.status in ("scheduled", "paused")
        ]

        def _cancel(item: AutopilotCampaign) -> None:
            item.status = "cancelled"
            item.cancelled_at = moment
            item.updated_at = moment
            for post in item.posts:
                if post.status in (
                    "pending",
                    "generating",
                    "draft",
                    "scheduled",
                    "paused",
                ):
                    # Content and published URLs are deliberately preserved.
                    post.status = "cancelled"
                    post.updated_at = moment

        await self.store.mutate_campaign(campaign_id, _cancel)
        for schedule_id in schedule_ids:
            try:
                await self.blog_schedules.cancel_schedule(schedule_id=schedule_id)
            except FillipError as exc:
                log.warning(
                    "Campaign %s could not cancel schedule %s: %s",
                    campaign_id,
                    schedule_id,
                    exc,
                )
        return await self.get_campaign_view(campaign_id, now=moment)

    async def retry_failed_posts(
        self,
        campaign_id: str,
        *,
        background: bool = True,
        now: datetime | None = None,
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        campaign = await self._get_campaign(campaign_id)
        if campaign.status != "active":
            raise ContentValidationError(
                "Resume the campaign before retrying failed posts "
                f"(it is '{campaign.status}')."
            )
        failed_posts = [post for post in campaign.posts if post.status == "failed"]
        if not failed_posts:
            raise ContentValidationError("This campaign has no failed posts.")
        for post in failed_posts:
            post.status = "pending"
            post.error = ""
            post.updated_at = moment
            await self.store.update_campaign_post(campaign_id, post)
        if background:
            self.kick()
        return await self.get_campaign_view(campaign_id, now=moment)

    async def retry_failed_post(
        self,
        campaign_id: str,
        post_id: str,
        *,
        background: bool = True,
        now: datetime | None = None,
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        campaign = await self._get_campaign(campaign_id)
        if campaign.status != "active":
            raise ContentValidationError(
                "Resume the campaign before retrying a failed post "
                f"(it is '{campaign.status}')."
            )
        post = next((item for item in campaign.posts if item.id == post_id), None)
        if post is None:
            raise CMSNotFoundError(
                f"Post '{post_id}' was not found in campaign '{campaign_id}'."
            )
        if post.status != "failed":
            raise ContentValidationError(
                f"Only failed posts can be retried (this post is '{post.status}')."
            )
        post.status = "pending"
        post.error = ""
        post.updated_at = moment
        await self.store.update_campaign_post(campaign_id, post)
        if background:
            self.kick()
        return await self.get_campaign_view(campaign_id, now=moment)

    async def approve_campaign_post(
        self,
        campaign_id: str,
        post_id: str,
        *,
        now: datetime | None = None,
    ) -> AutopilotCampaignView:
        moment = _as_utc(now)
        campaign = await self._get_campaign(campaign_id)
        if campaign.status != "active":
            raise ContentValidationError(
                "Resume the campaign before approving posts "
                f"(it is '{campaign.status}')."
            )
        post = next((item for item in campaign.posts if item.id == post_id), None)
        if post is None:
            raise CMSNotFoundError(
                f"Post '{post_id}' was not found in campaign '{campaign_id}'."
            )
        if post.status != "draft":
            raise ContentValidationError(
                "Only generated drafts can be approved "
                f"(this post is '{post.status}')."
            )
        if not post.blog_id:
            raise ContentValidationError(
                "This post has no saved article to approve yet."
            )
        blog = await self.blog_service.get_blog(post.blog_id)
        prepared = BlogInput.model_validate(blog.model_dump())
        report = self.blog_service.validation.validate(prepared, strict=True)
        if not report.valid:
            raise ContentValidationError(
                "This draft is not ready to publish yet: " + " ".join(report.errors)
            )
        post.approved_at = moment
        post.updated_at = moment
        await self.store.update_campaign_post(campaign_id, post)
        campaign = await self._get_campaign(campaign_id)
        post = next(item for item in campaign.posts if item.id == post_id)
        await self._schedule_campaign_post(campaign, post, blog, now=moment)
        target = _as_utc(post.scheduled_at or moment)
        if target <= moment:
            await self.blog_schedules.process_due(limit=5, now=moment)
        await self.sync_campaigns(now=moment, campaign_id=campaign_id)
        self._signal_schedule_wake()
        return await self.get_campaign_view(campaign_id, now=moment)

    # ------------------------------------------------------------- due workers

    async def process_due(
        self, limit: int | None = None, *, now: datetime | None = None
    ) -> AutopilotProcessResult:
        moment = _as_utc(now)
        result = AutopilotProcessResult()
        if not self.settings.autopilot_enabled:
            result.messages.append(
                "AI Autopilot is disabled in Settings; no new Autopilot content "
                "was generated."
            )
            return result
        await self.sync_campaigns(now=moment)
        await self._recover_stale_generating(moment, result)
        budget = self._batch_budget(limit)
        campaigns = await self.store.list_campaigns(status="active", limit=200)
        for campaign in campaigns:
            if budget <= 0:
                break
            pending = sorted(
                (post for post in campaign.posts if post.status == "pending"),
                key=lambda item: (item.order, item.created_at),
            )
            for post in pending:
                if budget <= 0:
                    break
                claimed = await self.store.claim_campaign_post(
                    campaign.id,
                    post.id,
                    allowed_statuses=("pending",),
                    now=moment,
                )
                if claimed is None:
                    continue
                budget -= 1
                claimed_post = next(
                    item for item in claimed.posts if item.id == post.id
                )
                try:
                    await self._generate_campaign_post(
                        claimed, claimed_post, now=moment
                    )
                    latest = await self.store.get_campaign(campaign.id)
                    latest_post = (
                        next(
                            (
                                item
                                for item in (latest.posts if latest else [])
                                if item.id == post.id
                            ),
                            None,
                        )
                        if latest
                        else None
                    )
                    result.campaign_posts_processed += 1
                    if latest_post is not None:
                        if latest_post.blog_id:
                            result.posts_generated += 1
                        if latest_post.status == "scheduled":
                            result.posts_scheduled += 1
                        elif latest_post.status == "failed":
                            result.posts_failed += 1
                except Exception as exc:  # noqa: BLE001 - continue other posts
                    result.campaign_posts_processed += 1
                    result.posts_failed += 1
                    message = self._error_message(exc)
                    await self._mark_post_failed(
                        campaign.id, post.id, message, moment
                    )
                    result.messages.append(
                        f"{campaign.name}: '{post.topic}' failed: {message}"
                    )
                    if isinstance(exc, FillipError):
                        log.warning(
                            "Autopilot campaign %s post %s failed: %s",
                            campaign.id,
                            post.id,
                            message,
                        )
                    else:
                        log.exception(
                            "Autopilot campaign %s post %s failed unexpectedly",
                            campaign.id,
                            post.id,
                        )
        await self.sync_campaigns(now=moment)
        return result

    def kick(self) -> None:
        """Start one bounded background drain if it is not already running."""
        if self._closed:
            return
        self._drain_requested = True
        if self._drain_task is not None and not self._drain_task.done():
            # An active drain will observe the request and make another pass.
            return
        try:
            self._drain_task = asyncio.create_task(self._drain())
            self.start_schedule_watcher()
        except RuntimeError:
            # No running event loop (for example a synchronous script import).
            self._drain_task = None
            self._drain_requested = False

    def start_schedule_watcher(self) -> None:
        """Ensure a background wake-up exists for future campaign publication.

        The dedicated scheduler worker remains the primary poller. This watcher
        is a lightweight fallback so a campaign created/approved while global
        polling is disabled still publishes at its scheduled time instead of
        waiting for a manual "process due" call.
        """
        if self._closed:
            return
        if self._schedule_watcher is not None and not self._schedule_watcher.done():
            return
        try:
            self._schedule_watcher = asyncio.create_task(self._watch_schedules())
        except RuntimeError:
            self._schedule_watcher = None

    async def stop_schedule_watcher(self) -> None:
        task = self._schedule_watcher
        self._schedule_watcher = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    def _signal_schedule_wake(self) -> None:
        if (
            self._schedule_watcher is not None
            and not self._schedule_watcher.done()
        ):
            self._schedule_wake.set()

    async def mark_due_publishing(self, *, now: datetime | None = None) -> int:
        """Persistently mark campaign posts whose publication is starting.

        Called immediately before the blog scheduler claims due schedules so
        readers see Scheduled -> Publishing before the CMS request. A later
        sync reconciles any claimed job that could not be attempted (for
        example when a batch limit or another worker won the claim).
        """
        moment = _as_utc(now)
        updated = 0
        campaigns = await self.store.list_campaigns(status="active", limit=500)
        for campaign in campaigns:
            for post in campaign.posts:
                if post.status != "scheduled" or not post.schedule_id:
                    continue
                schedule = await self.blog_schedules.store.get_schedule(
                    post.schedule_id
                )
                if (
                    schedule is None
                    or schedule.status != "scheduled"
                    or _as_utc(schedule.scheduled_at) > moment
                    or (
                        schedule.next_attempt_at is not None
                        and _as_utc(schedule.next_attempt_at) > moment
                    )
                ):
                    continue
                post.status = "publishing"
                post.updated_at = moment
                await self.store.update_campaign_post(campaign.id, post)
                updated += 1
        return updated

    async def _next_schedule_wake(self, moment: datetime) -> datetime | None:
        """Return when the watcher next needs to run, or None if idle."""
        candidates: list[datetime] = []
        enabled = bool(self.settings.autopilot_enabled)
        campaigns = await self.store.list_campaigns(status="active", limit=500)
        for campaign in campaigns:
            for post in campaign.posts:
                if post.status in ("pending", "generating"):
                    if enabled:
                        candidates.append(moment)
                    continue
                if post.status == "draft":
                    if enabled and (
                        campaign.mode == "auto_publish"
                        or post.approved_at is not None
                    ):
                        candidates.append(moment)
                    continue
                if post.status not in ("scheduled", "publishing"):
                    continue
                if not post.schedule_id:
                    continue
                schedule = await self.blog_schedules.store.get_schedule(
                    post.schedule_id
                )
                if schedule is None:
                    continue
                if schedule.status == "scheduled":
                    due = _as_utc(schedule.scheduled_at)
                    if schedule.next_attempt_at is not None:
                        retry_at = _as_utc(schedule.next_attempt_at)
                        if retry_at > due:
                            due = retry_at
                    candidates.append(due)
                elif schedule.status == "publishing":
                    # Wake after the stale-claim threshold so interrupted
                    # publications are reconciled from CMS state.
                    candidates.append(
                        _as_utc(schedule.updated_at)
                        + timedelta(seconds=_STALE_BLOG_PUBLISHING_SECONDS + 1)
                    )
        return min(candidates) if candidates else None

    async def _watch_schedules(self) -> None:
        batch = max(1, int(self.settings.autopilot_batch_size))
        try:
            while not self._closed:
                self._schedule_wake.clear()
                if self._drain_task is not None and not self._drain_task.done():
                    await self._schedule_wake.wait()
                    continue
                moment = utcnow()
                try:
                    await self.sync_campaigns(now=moment)
                except Exception:  # noqa: BLE001 - retry on next wake
                    log.exception("Autopilot watcher could not sync campaigns")
                    await asyncio.sleep(1.0)
                    continue
                next_at = await self._next_schedule_wake(moment)
                if next_at is None:
                    # Idle: wait for an in-process signal, but re-scan
                    # periodically so campaigns created or rescheduled by
                    # another process are still picked up.
                    try:
                        await asyncio.wait_for(
                            self._schedule_wake.wait(),
                            timeout=_SCHEDULE_WATCH_MAX_SLEEP_SECONDS,
                        )
                    except asyncio.TimeoutError:
                        pass
                    continue
                delay = max(0.0, (next_at - moment).total_seconds())
                if delay > 0:
                    try:
                        await asyncio.wait_for(
                            self._schedule_wake.wait(),
                            timeout=min(
                                delay, _SCHEDULE_WATCH_MAX_SLEEP_SECONDS
                            ),
                        )
                    except asyncio.TimeoutError:
                        pass
                    continue
                processed = 0
                try:
                    if self.settings.autopilot_enabled:
                        result = await self.process_due(limit=batch, now=moment)
                        processed = result.campaign_posts_processed
                    await self.mark_due_publishing(now=moment)
                    await self.blog_schedules.process_due(limit=batch, now=moment)
                    await self.sync_campaigns(now=moment)
                except Exception:  # noqa: BLE001 - background work stays alive
                    log.exception("Autopilot schedule watcher pass failed")
                    await asyncio.sleep(1.0)
                    continue
                if processed <= 0:
                    # Avoid a tight loop if a due schedule could not be claimed
                    # or a persistent failure needs a manual retry.
                    await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - never crash the host process
            log.exception("Autopilot schedule watcher stopped unexpectedly")
        finally:
            self._schedule_watcher = None

    async def _drain(self) -> None:
        batch = max(1, int(self.settings.autopilot_batch_size))
        try:
            while True:
                self._drain_requested = False
                result = await self.process_due(limit=batch)
                try:
                    await self.blog_schedules.process_due(limit=batch)
                except FillipError as exc:
                    log.warning("Autopilot scheduler pass failed: %s", exc)
                await self.sync_campaigns()
                if result.campaign_posts_processed <= 0 and not self._drain_requested:
                    break
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - background work must not crash the app
            log.exception("Autopilot background processing stopped unexpectedly")
        finally:
            self._drain_task = None
            self._drain_requested = False
            self._signal_schedule_wake()

    async def sync_campaigns(
        self,
        *,
        now: datetime | None = None,
        campaign_id: str = "",
    ) -> int:
        """Copy schedule outcomes (published/failed/cancelled) back to posts."""
        moment = _as_utc(now)
        if campaign_id:
            campaign = await self.store.get_campaign(campaign_id)
            campaigns = [campaign] if campaign is not None else []
        else:
            campaigns = await self.store.list_campaigns(limit=500)
        updated = 0
        for campaign in campaigns:
            if campaign.status == "cancelled":
                continue
            for post in campaign.posts:
                if post.status == "published" or not post.schedule_id:
                    continue
                schedule = await self.blog_schedules.store.get_schedule(
                    post.schedule_id
                )
                if schedule is None:
                    continue
                changed = False
                if schedule.status == "published":
                    # Applies even when paused or failed: the CMS already
                    # published it, so reflect the real outcome and clear stale
                    # errors without publishing again.
                    self._apply_published(post, schedule, moment)
                    changed = True
                elif schedule.status == "publishing":
                    if post.status in ("scheduled", "publishing", "failed"):
                        post.status = "publishing"
                        post.error = schedule.last_error or ""
                        post.updated_at = moment
                        changed = True
                elif schedule.status == "scheduled":
                    desired_error = schedule.last_error or ""
                    if post.status in ("publishing", "failed") or (
                        post.status == "scheduled"
                        and post.error != desired_error
                    ):
                        post.status = "scheduled"
                        post.error = desired_error
                        post.updated_at = moment
                        changed = True
                elif schedule.status == "failed":
                    if post.status in ("scheduled", "publishing"):
                        post.status = "failed"
                        post.error = schedule.last_error or "Publication failed."
                        post.updated_at = moment
                        changed = True
                    elif (
                        post.status == "failed"
                        and post.error != (schedule.last_error or "Publication failed.")
                    ):
                        post.error = schedule.last_error or "Publication failed."
                        post.updated_at = moment
                        changed = True
                elif schedule.status == "cancelled":
                    if post.status in ("scheduled", "publishing"):
                        post.schedule_id = ""
                        if campaign.mode == "auto_publish":
                            post.status = "failed"
                            post.error = (
                                "The scheduled publication was cancelled. Retry "
                                "this post to schedule it again."
                            )
                        else:
                            post.status = "draft"
                            post.error = ""
                        post.updated_at = moment
                        changed = True
                if (
                    schedule.status in ("scheduled", "publishing", "failed")
                    and post.schedule_id
                    and post.scheduled_at is not None
                    and _as_utc(post.scheduled_at) != _as_utc(schedule.scheduled_at)
                ):
                    post.scheduled_at = schedule.scheduled_at
                    post.updated_at = moment
                    changed = True
                if changed:
                    await self.store.update_campaign_post(campaign.id, post)
                    updated += 1
            if campaign.status == "active":
                latest = await self.store.get_campaign(campaign.id)
                if latest is not None and latest.posts and all(
                    post.status == "published" for post in latest.posts
                ):
                    await self.store.mutate_campaign(
                        campaign.id, self._mark_completed(moment)
                    )
        return updated

    @staticmethod
    def _mark_completed(moment: datetime) -> Callable[[AutopilotCampaign], None]:
        def _complete(item: AutopilotCampaign) -> None:
            item.status = "completed"
            item.completed_at = moment
            item.updated_at = moment

        return _complete

    async def _recover_stale_generating(
        self, moment: datetime, result: AutopilotProcessResult
    ) -> None:
        cutoff = moment - timedelta(seconds=_STALE_GENERATING_SECONDS)
        campaigns = await self.store.list_campaigns(status="active", limit=200)
        for campaign in campaigns:
            for post in campaign.posts:
                if post.status != "generating" or post.updated_at > cutoff:
                    continue
                post.status = "pending"
                post.error = ""
                post.updated_at = moment
                await self.store.update_campaign_post(campaign.id, post)
                result.posts_recovered += 1
                result.messages.append(
                    f"{campaign.name}: '{post.topic}' was interrupted and will be "
                    "retried safely."
                )

    # ------------------------------------------------------- campaign generation

    async def _generate_campaign_post(
        self,
        campaign: AutopilotCampaign,
        post: AutopilotCampaignPost,
        *,
        now: datetime,
    ) -> None:
        blog, report = await self._ensure_campaign_draft(campaign, post, now=now)
        campaign = await self._get_campaign(campaign.id)
        latest = next(item for item in campaign.posts if item.id == post.id)

        if campaign.status != "active":
            if campaign.status == "cancelled":
                latest.status = "cancelled"
            elif campaign.mode == "review_first" and latest.approved_at is None:
                latest.status = "draft"
            else:
                latest.status = "paused"
            latest.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, latest)
            return

        for warning in report.warnings:
            self._add_warning(latest, warning)
        latest.updated_at = now

        # The CMS may already contain the published result when a failed post
        # is retried (for example a publish succeeded but the response/state was
        # lost). Never validate it again as a draft or republish it.
        if blog.status == "published":
            await self._schedule_campaign_post(campaign, latest, blog, now=now)
            return

        should_publish = (
            campaign.mode == "auto_publish" or latest.approved_at is not None
        )
        if not should_publish:
            latest.status = "draft"
            latest.error = ""
            await self.store.update_campaign_post(campaign.id, latest)
            return

        if not report.valid:
            latest.status = "failed"
            latest.error = "Content validation failed: " + " ".join(report.errors)
            await self.store.update_campaign_post(campaign.id, latest)
            raise ContentValidationError(latest.error)

        await self._schedule_campaign_post(campaign, latest, blog, now=now)

    async def _ensure_campaign_draft(
        self,
        campaign: AutopilotCampaign,
        post: AutopilotCampaignPost,
        *,
        now: datetime,
    ) -> tuple[Blog, ValidationReport]:
        if post.blog_id:
            try:
                blog = await self.blog_service.get_blog(post.blog_id)
            except CMSNotFoundError:
                # The saved draft was removed from the CMS after generation.
                # Rebuild it from the persisted artifacts without rerunning AI
                # so retries can recover instead of failing forever.
                if post.artifacts.article is None or post.artifacts.metadata is None:
                    raise
                blog = await self._write_campaign_article(
                    campaign,
                    post,
                    now=now,
                    draft_idempotency_key=(
                        f"autopilot:{campaign.id}:{post.id}:"
                        f"draft:recreate:{post.attempts}"
                    ),
                )
        else:
            blog = await self._write_campaign_article(campaign, post, now=now)
        prepared = BlogInput.model_validate(blog.model_dump())
        report = self.blog_service.validation.validate(prepared, strict=True)
        post.title = post.title or blog.title
        post.slug = post.slug or blog.slug
        post.excerpt = post.excerpt or blog.excerpt
        post.blog_url = blog.url or post.blog_url
        post.generated_at = post.generated_at or now
        post.updated_at = now
        await self.store.update_campaign_post(campaign.id, post)
        return blog, report

    async def _write_campaign_article(
        self,
        campaign: AutopilotCampaign,
        post: AutopilotCampaignPost,
        *,
        now: datetime,
        draft_idempotency_key: str = "",
    ) -> Blog:
        language = campaign.language or self._default_language()
        category = campaign.category or self._default_category()
        artifacts = post.artifacts
        if artifacts.research is None:
            artifacts.research = await self.blog_service.research.research_topic(
                post.topic, language=language
            )
            post.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, post)
        research = artifacts.research
        if artifacts.keywords is None:
            artifacts.keywords = await self.blog_service.seo.research_keywords(
                post.topic, research=research, language=language
            )
            post.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, post)
        keywords = artifacts.keywords
        if artifacts.outline is None:
            artifacts.outline = await self.blog_service.generate_outline(
                topic=post.topic,
                keywords=keywords,
                category=category,
                target_word_count=campaign.target_word_count,
                research_summary=research.summary if research else "",
                key_points=research.key_points if research else [],
                language=language,
            )
            post.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, post)
        outline = artifacts.outline
        if artifacts.article is None:
            artifacts.article = await self.blog_service.generate_article(
                topic=post.topic,
                outline=outline,
                keywords=keywords,
                category=category,
                target_word_count=campaign.target_word_count,
                language=language,
            )
            post.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, post)
        article = artifacts.article
        if artifacts.metadata is None:
            artifacts.metadata = await self.blog_service.seo.generate_metadata(
                title=article.title,
                body_markdown=article.body_markdown,
                keywords=keywords,
                category=category or article.category,
                excerpt=article.excerpt,
                language=language,
            )
            post.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, post)
        metadata = artifacts.metadata
        if artifacts.image is None and not artifacts.image_skipped:
            if self.blog_service.media.provider is None:
                artifacts.image_skipped = True
                self._add_warning(
                    post,
                    "Featured image omitted: no image service is configured.",
                )
            else:
                artifacts.image = await self.blog_service.media.generate_and_upload(
                    title=article.title,
                    category=category or article.category,
                    focus_keyword=keywords.primary_keyword,
                )
            post.updated_at = utcnow()
            await self.store.update_campaign_post(campaign.id, post)

        blog_input = self._blog_input_from_artifacts(
            artifacts, category=category, language=language
        )
        blog = await self.blog_service.save_draft(
            blog_input,
            idempotency_key=(
                draft_idempotency_key
                or f"autopilot:{campaign.id}:{post.id}:draft"
            ),
        )
        post.blog_id = blog.id
        post.title = blog.title
        post.slug = blog.slug
        post.excerpt = blog.excerpt
        post.blog_url = blog.url
        post.generated_at = now
        post.updated_at = now
        await self.store.update_campaign_post(campaign.id, post)
        return blog

    async def _schedule_campaign_post(
        self,
        campaign: AutopilotCampaign,
        post: AutopilotCampaignPost,
        blog: Blog,
        *,
        now: datetime,
    ) -> None:
        if blog.status == "published":
            post.status = "published"
            post.published_url = blog.url or post.published_url
            post.published_at = blog.published_at or now
            post.simulated = bool(blog.simulated)
            post.error = ""
            post.updated_at = now
            await self.store.update_campaign_post(campaign.id, post)
            return
        if blog.status != "draft":
            raise ContentValidationError(
                f"Article '{blog.id}' is '{blog.status}', so it cannot be "
                "scheduled for publication."
            )
        moment = _as_utc(now)
        target = _as_utc(post.scheduled_at or moment)
        if target < moment:
            target = moment
        schedule = None
        if post.schedule_id:
            schedule = await self.blog_schedules.store.get_schedule(
                post.schedule_id
            )
        if schedule is None:
            existing = await self.blog_schedules.store.list_schedules(
                blog_id=post.blog_id, limit=10
            )
            schedule = next(
                (
                    item
                    for item in existing
                    if item.status in ("scheduled", "publishing")
                ),
                None,
            )
        if schedule is not None and schedule.blog_id != post.blog_id:
            # The draft was recreated with a new CMS identifier; the old
            # schedule can never publish it, so retire it and create a fresh
            # schedule for the recovered draft.
            try:
                await self.blog_schedules.cancel_schedule(
                    schedule_id=schedule.id
                )
            except FillipError:
                log.warning(
                    "Could not retire stale schedule %s for recreated blog %s",
                    schedule.id,
                    post.blog_id,
                )
            schedule = None
        if schedule is not None and schedule.status == "published":
            self._apply_published(post, schedule, moment)
            await self.store.update_campaign_post(campaign.id, post)
            return
        if schedule is not None and schedule.status == "failed":
            schedule = await self.blog_schedules.reschedule_schedule(
                schedule.id,
                target,
                timezone_name=campaign.timezone,
                now=moment,
            )
        elif schedule is not None and schedule.status == "scheduled":
            pass
        elif schedule is not None and schedule.status == "publishing":
            pass
        else:
            key = (
                f"autopilot:{campaign.id}:{post.id}:"
                f"schedule:{post.attempts}"
            )
            schedule = await self.blog_schedules.schedule_blog(
                post.blog_id,
                target,
                timezone_name=campaign.timezone,
                idempotency_key=key,
            )
            if schedule.status == "published":
                self._apply_published(post, schedule, moment)
                await self.store.update_campaign_post(campaign.id, post)
                return
            if schedule.status == "failed":
                schedule = await self.blog_schedules.reschedule_schedule(
                    schedule.id,
                    target,
                    timezone_name=campaign.timezone,
                    now=moment,
                )
            elif schedule.status == "cancelled":
                schedule = await self.blog_schedules.schedule_blog(
                    post.blog_id,
                    target,
                    timezone_name=campaign.timezone,
                    idempotency_key=f"{key}:{uuid.uuid4().hex[:8]}",
                )
                if schedule.status == "published":
                    self._apply_published(post, schedule, moment)
                    await self.store.update_campaign_post(campaign.id, post)
                    return
        post.status = "publishing" if schedule.status == "publishing" else "scheduled"
        post.schedule_id = schedule.id
        post.scheduled_at = schedule.scheduled_at
        post.error = schedule.last_error or ""
        post.updated_at = moment
        await self.store.update_campaign_post(campaign.id, post)

    async def _mark_post_failed(
        self,
        campaign_id: str,
        post_id: str,
        message: str,
        moment: datetime,
    ) -> None:
        campaign = await self.store.get_campaign(campaign_id)
        if campaign is None:
            return
        post = next((item for item in campaign.posts if item.id == post_id), None)
        if post is None:
            return
        post.status = "failed"
        post.error = message
        post.updated_at = moment
        await self.store.update_campaign_post(campaign_id, post)

    def _apply_published(self, post: AutopilotCampaignPost, schedule: object, moment: datetime) -> None:
        post.status = "published"
        post.published_url = getattr(schedule, "published_url", "") or post.published_url
        post.published_at = getattr(schedule, "published_at", None) or moment
        post.simulated = self.blog_service.cms.mode == "mock"
        post.error = ""
        post.updated_at = moment

    # ------------------------------------------------------------- planning bits

    async def _collect_avoid_topics(self) -> list[str]:
        topics: list[str] = []
        try:
            offset = 0
            # Cover all existing articles in bounded pages so older published
            # topics are still excluded from new campaigns.
            while offset < 1000:
                listing = await asyncio.wait_for(
                    self.blog_service.list_blogs(limit=100, offset=offset),
                    timeout=15.0,
                )
                for item in listing.items:
                    topics.extend([item.title, item.slug.replace("-", " ")])
                offset += len(listing.items)
                if not listing.items or offset >= listing.total:
                    break
        except Exception as exc:  # noqa: BLE001 - duplicate safety depends on it
            if self.blog_service.cms.mode != "mock":
                raise ContentValidationError(
                    "Existing articles could not be checked for duplicate topics. "
                    "Try again once the website connection is available."
                ) from exc
            log.warning(
                "Existing blog topics could not be loaded for duplicate checking: %s",
                exc,
            )
        runs = await self.store.list_runs(limit=100)
        for run in runs:
            topics.extend([run.topic, run.title])
        campaigns = await self.store.list_campaigns(limit=100)
        for campaign in campaigns:
            for post in campaign.posts:
                topics.extend([post.topic, post.title])
        cleaned: list[str] = []
        seen: list[str] = []
        for topic in topics:
            text = (topic or "").strip()
            if not text:
                continue
            if any(_topics_match(text, existing) for existing in seen):
                continue
            seen.append(text)
            cleaned.append(text)
        return cleaned

    async def _plan_topics(
        self,
        *,
        count: int,
        avoid: list[str],
        min_count: int | None = None,
        discovery: TopicResearch | None = None,
        language: str = "en",
    ) -> list[str]:
        requested = max(1, int(count))
        minimum = max(1, min(int(min_count or requested), requested))
        seen = list(avoid)
        picked: list[str] = []
        last_error: Exception | None = None
        for _ in range(3):
            remaining = requested - len(picked)
            if remaining <= 0:
                break
            try:
                claude = self._ai_factory()
                plan = await claude.generate_json(
                    prompt=planner_prompt.build_prompt(
                        company_name=self.settings.company_name,
                        company_description=self.settings.company_description,
                        categories=self.settings.category_list,
                        count=remaining,
                        avoid_topics=seen,
                        research_summary=discovery.summary if discovery else "",
                        key_points=discovery.key_points if discovery else [],
                        related_questions=(
                            discovery.related_questions if discovery else []
                        ),
                        language=language,
                    ),
                    system=planner_prompt.SYSTEM,
                    schema=AutopilotTopicPlan,
                    max_tokens=min(self.settings.anthropic_max_tokens, 1500),
                )
            except Exception as exc:  # noqa: BLE001 - surfaced with context below
                last_error = exc
                break
            for raw in plan.topics:
                topic = (raw or "").strip().strip('"').strip("'")
                if not topic:
                    continue
                if len(topic) > 300:
                    topic = topic[:300].strip()
                if any(_topics_match(topic, existing) for existing in seen):
                    continue
                picked.append(topic)
                seen.append(topic)
                if len(picked) >= requested:
                    break
            if len(picked) >= minimum:
                break
        if len(picked) < minimum:
            detail = f" ({self._error_message(last_error)})" if last_error else ""
            raise ContentValidationError(
                "The AI could not propose enough fresh topics without repeating "
                f"existing content{detail}. Try again, or create a campaign with "
                "fewer posts."
            )
        return picked[:requested]

    def _blog_input_from_artifacts(
        self,
        artifacts: AutopilotArtifacts,
        *,
        category: str,
        language: str,
    ) -> BlogInput:
        article = artifacts.article
        keywords = artifacts.keywords
        metadata = artifacts.metadata
        research = artifacts.research
        if article is None or keywords is None or metadata is None:
            raise ContentValidationError(
                "The article content is incomplete. Retry to regenerate it."
            )
        image: MediaAsset | None = artifacts.image
        chosen_category = category or article.category
        return BlogInput(
            title=article.title,
            slug=metadata.slug or slugify(article.title),
            excerpt=metadata.excerpt or article.excerpt,
            body_markdown=article.body_markdown,
            content_format="markdown",
            author_name=self.settings.company_author_name,
            category=chosen_category,
            tags=metadata.tags or article.tags,
            featured_image=image.url if image else "",
            alt_text=image.alt_text if image else "",
            meta_title=metadata.meta_title,
            meta_description=metadata.meta_description,
            focus_keyword=metadata.focus_keyword or keywords.primary_keyword,
            secondary_keywords=(
                metadata.secondary_keywords or keywords.secondary_keywords
            ),
            og_title=metadata.og_title,
            og_description=metadata.og_description,
            og_image=image.url if image else "",
            schema_type=metadata.schema_type or "BlogPosting",
            sources=research.sources if research else [],
        )

    # --------------------------------------------------------------- view bits

    def _campaign_view(
        self, campaign: AutopilotCampaign, moment: datetime
    ) -> AutopilotCampaignView:
        totals = AutopilotCampaignTotals(total=len(campaign.posts))
        for post in campaign.posts:
            if post.blog_id or post.status in (
                "draft",
                "scheduled",
                "publishing",
                "published",
            ):
                totals.generated += 1
            if post.status in ("scheduled", "publishing"):
                totals.scheduled += 1
            elif post.status == "published":
                totals.published += 1
            elif post.status == "failed":
                totals.failed += 1
            elif post.status == "draft":
                totals.draft += 1
            elif post.status in ("pending", "generating"):
                totals.pending += 1
            elif post.status == "cancelled":
                totals.cancelled += 1
        upcoming = [
            post.scheduled_at
            for post in campaign.posts
            if post.scheduled_at is not None
            and (
                post.status in ("pending", "scheduled", "publishing")
                or (
                    post.status == "draft"
                    and (
                        campaign.mode == "auto_publish"
                        or post.approved_at is not None
                    )
                )
            )
            and _as_utc(post.scheduled_at) >= moment
        ]
        next_publish_at = min(upcoming) if upcoming else None
        return AutopilotCampaignView(
            campaign=campaign,
            totals=totals,
            next_publish_at=next_publish_at,
        )

    # ------------------------------------------------------------------- helpers

    def _batch_budget(self, limit: int | None) -> int:
        configured = max(1, int(self.settings.autopilot_batch_size))
        if limit is None:
            return configured
        return max(1, min(int(limit), configured))

    def _error_message(self, exc: Exception | None) -> str:
        if exc is None:
            return ""
        message = str(exc).strip()
        if not message:
            message = f"{type(exc).__name__} failed."
        for field_name in self.settings.__class__.model_fields:
            field = getattr(self.settings, field_name, None)
            getter = getattr(field, "get_secret_value", None)
            if not callable(getter):
                continue
            secret = str(getter() or "").strip()
            if len(secret) >= 6 and secret in message:
                message = message.replace(secret, "[redacted]")
        return message

    def _kick_run(self, run_id: str) -> None:
        if self._closed:
            return
        existing = self._run_tasks.get(run_id)
        if existing is not None and not existing.done():
            return
        try:
            task = asyncio.create_task(self.execute_run(run_id))
        except RuntimeError:
            return
        self._run_tasks[run_id] = task

        def _cleanup(_: asyncio.Task) -> None:
            if self._run_tasks.get(run_id) is task:
                self._run_tasks.pop(run_id, None)

        task.add_done_callback(_cleanup)

    async def aclose(self) -> None:
        self._closed = True
        tasks = list(self._run_tasks.values())
        if self._drain_task is not None:
            tasks.append(self._drain_task)
        if self._schedule_watcher is not None:
            tasks.append(self._schedule_watcher)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._run_tasks.clear()
        self._drain_task = None
        self._schedule_watcher = None
