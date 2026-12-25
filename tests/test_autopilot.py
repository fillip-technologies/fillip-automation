"""AI Autopilot tests: one-click publishing, campaigns, scheduling and recovery.

All tests run in mock mode (mock CMS, mock social, fake AI) with no network.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import FakeClaude, default_responses
from dashboard.backend.api.server import create_app
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import CMSRequestError, ContentValidationError
from fillip_content.integrations.images.provider import GeneratedImage, ImageProvider
from fillip_content.schemas.autopilot import (
    AutopilotCampaignInput,
    AutopilotTopicPlan,
)
from fillip_content.schemas.blog import Blog, BlogInput
from fillip_content.services.autopilot_service import compute_campaign_slots

SECRET_KEY = "test-ai-key-not-real"


class FakeImageProvider(ImageProvider):
    name = "fake-image"

    async def generate(self, prompt: str, *, width: int = 1200, height: int = 630):
        return GeneratedImage(
            content=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
            mime_type="image/png",
            prompt=prompt,
            provider=self.name,
        )


def _settings(tmp_path, **overrides: Any) -> Settings:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    values: dict[str, Any] = dict(
        ai_provider="claude",
        anthropic_api_key=SECRET_KEY,
        anthropic_model="claude-test",
        cms_mode="mock",
        social_mode="mock",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-social-token-key",
        blog_import_store_path=str(tmp_path / "imports.json"),
        blog_schedule_store_path=str(tmp_path / "schedules.json"),
        autopilot_store_path=str(tmp_path / "autopilot.json"),
        blog_import_dir=str(tmp_path / "blogs"),
        scheduler_timezone="UTC",
        automation_poll_seconds=0,
        autopilot_batch_size=2,
        log_level="WARNING",
        _env_file=None,
    )
    values.update(overrides)
    return Settings(**values)


def _responses(topics: Any) -> dict[type, Any]:
    responses = default_responses()
    if callable(topics) or isinstance(topics, AutopilotTopicPlan):
        responses[AutopilotTopicPlan] = topics
    else:
        responses[AutopilotTopicPlan] = {"topics": list(topics)}
    return responses


def _make_runtime(
    tmp_path,
    *,
    topics: Any,
    image_provider: ImageProvider | None = None,
    **overrides: Any,
) -> tuple[Runtime, FakeClaude]:
    fake = FakeClaude(_responses(topics))
    runtime = Runtime(
        _settings(tmp_path, **overrides),
        claude_factory=lambda: fake,
        image_provider=image_provider,
    )
    return runtime, fake


def _campaign_input(**overrides: Any) -> AutopilotCampaignInput:
    values: dict[str, Any] = dict(
        name="Evergreen AI Campaign",
        posts_count=2,
        start_date="2031-05-02",
        frequency="daily",
        preferred_time="09:00",
        timezone="UTC",
        mode="auto_publish",
        category="AI Automation",
    )
    values.update(overrides)
    return AutopilotCampaignInput(**values)


# --------------------------------------------------------------------- slots


def test_compute_campaign_slots_frequencies_and_timezones() -> None:
    daily = compute_campaign_slots(
        start_date="2026-12-20",
        preferred_time="09:00",
        frequency="daily",
        custom_interval_days=0,
        timezone_name="Asia/Kolkata",
        count=3,
    )
    assert [m.isoformat() for m in daily] == [
        "2026-12-20T03:30:00+00:00",
        "2026-12-21T03:30:00+00:00",
        "2026-12-22T03:30:00+00:00",
    ]

    alternate = compute_campaign_slots(
        start_date="2026-12-20",
        preferred_time="09:00",
        frequency="alternate_days",
        custom_interval_days=0,
        timezone_name="UTC",
        count=3,
    )
    assert [m.day for m in alternate] == [20, 22, 24]

    weekly = compute_campaign_slots(
        start_date="2026-12-20",
        preferred_time="18:15",
        frequency="weekly",
        custom_interval_days=0,
        timezone_name="UTC",
        count=2,
    )
    assert [m.isoformat() for m in weekly] == [
        "2026-12-20T18:15:00+00:00",
        "2026-12-27T18:15:00+00:00",
    ]

    custom = compute_campaign_slots(
        start_date="2026-12-20",
        preferred_time="07:00",
        frequency="custom",
        custom_interval_days=3,
        timezone_name="UTC",
        count=3,
    )
    assert [m.day for m in custom] == [20, 23, 26]

    # Local wall-clock time is preserved across daylight-saving changes.
    dst = compute_campaign_slots(
        start_date="2026-03-07",
        preferred_time="09:00",
        frequency="daily",
        custom_interval_days=0,
        timezone_name="America/New_York",
        count=2,
    )
    assert [m.isoformat() for m in dst] == [
        "2026-03-07T14:00:00+00:00",
        "2026-03-08T13:00:00+00:00",
    ]

    for kwargs in (
        {"start_date": "not-a-date", "preferred_time": "09:00", "frequency": "daily"},
        {"start_date": "2026-12-20", "preferred_time": "25:00", "frequency": "daily"},
        {
            "start_date": "2026-12-20",
            "preferred_time": "09:00",
            "frequency": "custom",
            "custom_interval_days": 0,
        },
        {
            "start_date": "2026-12-20",
            "preferred_time": "09:00",
            "frequency": "daily",
            "timezone_name": "Mars/Olympus",
        },
    ):
        args = {
            "start_date": "",
            "preferred_time": "",
            "frequency": "",
            "custom_interval_days": 0,
            "timezone_name": "UTC",
            "count": 1,
        }
        args.update(kwargs)
        with pytest.raises(ContentValidationError):
            compute_campaign_slots(**args)


# ----------------------------------------------------------------- one-click


def test_one_click_publishes_confirmed_result_with_image_and_idempotency(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams", "AI Vendor Reviews"],
            image_provider=FakeImageProvider(),
        )
        try:
            svc = runtime.autopilot_service
            run = await svc.run_one_click(idempotency_key="click-1")
            assert run.status == "completed", run.error
            assert run.idempotency_key == "click-1"
            assert run.topic == "AI Reporting for Lean Teams"
            steps = {step.key: step.status for step in run.steps}
            assert steps == {
                "research": "completed",
                "select_topic": "completed",
                "writing": "completed",
                "seo": "completed",
                "creating_image": "completed",
                "publishing": "completed",
                "completed": "completed",
            }
            assert run.artifacts.research is not None
            assert run.artifacts.keywords is not None
            assert run.artifacts.outline is not None
            assert run.artifacts.article is not None
            assert run.artifacts.metadata is not None
            assert run.artifacts.image is not None
            assert run.artifacts.image.url
            assert run.published_url.startswith("https://mock.fillip.local/blog/")
            assert run.published_at is not None
            assert run.simulated is True
            assert run.blog_id

            blog = await runtime.blog_service.get_blog(run.blog_id)
            assert blog.status == "published"
            assert blog.url == run.published_url
            assert blog.featured_image
            assert SECRET_KEY not in run.model_dump_json()

            calls_before = len(fake.calls)
            again = await svc.run_one_click(idempotency_key="click-1")
            assert again.id == run.id
            assert again.status == "completed"
            assert len(fake.calls) == calls_before
            listing = await runtime.blog_service.list_blogs(limit=100)
            assert len(listing.items) == 1
            runs = await svc.list_runs(limit=10)
            assert runs.total == 1
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_autopilot_uses_configured_company_profile_not_hardcoded_brand(tmp_path) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["Warehouse Robotics Safety Checklist"],
            company_name="Acme Robotics",
            company_description="Industrial robots for warehouse teams.",
            company_categories="Robotics, Warehouse Automation",
            company_author_name="Acme Robotics",
        )
        try:
            svc = runtime.autopilot_service
            run = await svc.run_one_click()
            assert run.status == "completed", run.error
            blog = await runtime.blog_service.get_blog(run.blog_id)
            assert blog.author_name == "Acme Robotics"
            assert blog.category == "Robotics"

            planner_calls = [
                call["prompt"]
                for call in fake.calls
                if call["schema"] is AutopilotTopicPlan
            ]
            assert planner_calls
            prompt = planner_calls[0]
            assert "Acme Robotics" in prompt
            assert "Industrial robots for warehouse teams." in prompt
            assert "Warehouse Automation" in prompt
            assert "fillip" not in prompt.lower()
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_one_click_without_image_provider_skips_image_with_warning(tmp_path) -> None:
    async def scenario() -> None:
        runtime, _ = _make_runtime(tmp_path, topics=["AI Onboarding Guides"])
        try:
            run = await runtime.autopilot_service.run_one_click()
            assert run.status == "completed", run.error
            steps = {step.key: step.status for step in run.steps}
            assert steps["creating_image"] == "skipped"
            assert run.simulated is True
            assert any("image" in warning.lower() for warning in run.warnings)
            assert run.published_url
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_topic_planning_avoids_existing_and_duplicate_topics(tmp_path) -> None:
    async def scenario() -> None:
        candidates = [
            "AI Invoice Automation for Small Teams",
            "AI Invoice Automation for Small Teams Guide",
            "AI Reporting Dashboards for Lean Teams",
            "AI Workflow Audits for Lean Teams",
            "AI Vendor Evaluation Checklist for Teams",
            "AI Knowledge Base Maintenance for Teams",
        ]
        prompts: list[str] = []

        def planner(prompt: str) -> dict:
            prompts.append(prompt)
            return {"topics": candidates}

        runtime, _ = _make_runtime(tmp_path, topics=planner)
        try:
            svc = runtime.autopilot_service
            existing = await runtime.blog_service.save_draft(
                BlogInput(
                    title="AI Invoice Automation for Small Teams",
                    body_markdown="# Existing\n\nAlready published content.",
                    category="AI Automation",
                    excerpt="Existing article.",
                )
            )
            assert existing.id

            first = await svc.create_campaign(
                _campaign_input(posts_count=2, mode="review_first"),
                background=False,
            )
            first_topics = [post.topic for post in first.campaign.posts]
            assert first_topics == [
                "AI Reporting Dashboards for Lean Teams",
                "AI Workflow Audits for Lean Teams",
            ]
            assert prompts and "AI Invoice Automation for Small Teams" in prompts[0]

            second = await svc.create_campaign(
                _campaign_input(
                    name="Second Campaign", posts_count=1, mode="review_first"
                ),
                background=False,
            )
            assert second.campaign.posts[0].topic == (
                "AI Vendor Evaluation Checklist for Teams"
            )
            avoid_prompt = prompts[-1]
            assert "AI Reporting Dashboards for Lean Teams" in avoid_prompt
            assert "AI Workflow Audits for Lean Teams" in avoid_prompt
            all_topics = first_topics + [p.topic for p in second.campaign.posts]
            assert len(all_topics) == len(set(all_topics))

            # Planner keeps only repeating existing topics -> fails with guidance.
            rigged, _ = _make_runtime(
                tmp_path / "rigged",
                topics=[
                    "AI Invoice Automation for Small Teams",
                    "AI Invoice Automation for Small Teams Guide",
                ],
            )
            try:
                rigged_svc = rigged.autopilot_service
                await rigged.blog_service.save_draft(
                    BlogInput(
                        title="AI Invoice Automation for Small Teams",
                        body_markdown="# Existing\n\nAlready published content.",
                        category="AI Automation",
                        excerpt="Existing article.",
                    )
                )
                with pytest.raises(ContentValidationError, match="fresh topics"):
                    await rigged_svc.create_campaign(
                        _campaign_input(posts_count=1), background=False
                    )
                assert (await rigged_svc.list_campaigns()).total == 0
            finally:
                await rigged.aclose()
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


# ----------------------------------------------------------------- campaigns


def test_auto_publish_campaign_generates_schedules_and_publishes_when_due(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, _ = _make_runtime(
            tmp_path,
            topics=[
                "AI Reporting for Lean Teams",
                "AI Workflow Audits for Lean Teams",
                "AI Knowledge Base Maintenance",
            ],
            autopilot_batch_size=2,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            view = await svc.create_campaign(
                _campaign_input(posts_count=3, start_date="2031-05-02"),
                background=False,
                now=now,
            )
            campaign = view.campaign
            assert campaign.status == "active"
            assert [post.topic for post in campaign.posts] == [
                "AI Reporting for Lean Teams",
                "AI Workflow Audits for Lean Teams",
                "AI Knowledge Base Maintenance",
            ]
            assert [post.scheduled_at.isoformat() for post in campaign.posts] == [
                "2031-05-02T09:00:00+00:00",
                "2031-05-03T09:00:00+00:00",
                "2031-05-04T09:00:00+00:00",
            ]
            assert view.totals.total == 3
            assert view.totals.pending == 3
            assert view.totals.generated == 0
            assert view.next_publish_at == datetime(
                2031, 5, 2, 9, 0, tzinfo=timezone.utc
            )

            # Bounded work: limit=1 only processes one post.
            first = await svc.process_due(limit=1, now=now)
            assert first.campaign_posts_processed == 1
            assert first.posts_generated == 1
            assert first.posts_scheduled == 1
            partial = await svc.get_campaign_view(campaign.id, now=now)
            assert partial.totals.scheduled == 1
            assert partial.totals.pending == 2

            # Batch size caps a larger limit at 2.
            second = await svc.process_due(limit=25, now=now)
            assert second.campaign_posts_processed == 2
            third = await svc.process_due(limit=25, now=now)
            assert third.campaign_posts_processed == 0
            ready = await svc.get_campaign_view(campaign.id, now=now)
            assert ready.totals.scheduled == 3
            assert ready.totals.generated == 3
            assert ready.totals.pending == 0
            assert ready.next_publish_at == datetime(
                2031, 5, 2, 9, 0, tzinfo=timezone.utc
            )

            schedules = await runtime.blog_schedule_service.list_schedules(limit=10)
            assert schedules.total == 3
            blogs_before = await runtime.blog_service.list_blogs(limit=100)
            assert blogs_before.total == 3
            assert all(item.status == "draft" for item in blogs_before.items)

            # Not due yet: nothing publishes.
            early = await runtime.automation_service.process_due(
                limit=25, now=datetime(2031, 5, 2, 8, 0, tzinfo=timezone.utc)
            )
            assert early.blog_ids == []
            still = await svc.get_campaign_view(
                campaign.id, now=datetime(2031, 5, 2, 8, 0, tzinfo=timezone.utc)
            )
            assert still.totals.scheduled == 3

            due_now = datetime(2031, 5, 4, 10, 0, tzinfo=timezone.utc)
            published = await runtime.automation_service.process_due(
                limit=25, now=due_now
            )
            assert len(published.blog_ids) == 3
            done = await svc.get_campaign_view(campaign.id, now=due_now)
            assert done.campaign.status == "completed"
            assert done.totals.published == 3
            assert done.totals.failed == 0
            for post in done.campaign.posts:
                assert post.status == "published"
                assert post.published_url.startswith(
                    "https://mock.fillip.local/blog/"
                )
                assert post.simulated is True
                assert post.published_at is not None
                blog = await runtime.blog_service.get_blog(post.blog_id)
                assert blog.status == "published"
                assert blog.published_at is not None

            # Idempotent: running the scheduler again never duplicates work.
            repeat = await runtime.automation_service.process_due(
                limit=25, now=due_now + timedelta(hours=1)
            )
            assert repeat.blog_ids == []
            blogs_after = await runtime.blog_service.list_blogs(limit=100)
            assert blogs_after.total == 3
            assert all(item.status == "published" for item in blogs_after.items)
            assert (
                await runtime.blog_schedule_service.list_schedules(limit=10)
            ).total == 3
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_review_first_generates_drafts_and_approval_publishes(tmp_path) -> None:
    async def scenario() -> None:
        runtime, _ = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams", "AI Workflow Audits for Lean Teams"],
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            view = await svc.create_campaign(
                _campaign_input(posts_count=2, mode="review_first"),
                background=False,
                now=now,
            )
            campaign_id = view.campaign.id
            result = await svc.process_due(limit=10, now=now)
            assert result.campaign_posts_processed == 2
            assert result.posts_generated == 2
            assert result.posts_scheduled == 0

            drafts = await svc.get_campaign_view(campaign_id, now=now)
            assert drafts.totals.draft == 2
            assert drafts.totals.scheduled == 0
            assert drafts.next_publish_at is None
            assert drafts.campaign.status == "active"
            schedules = await runtime.blog_schedule_service.list_schedules(limit=10)
            assert schedules.total == 0
            for post in drafts.campaign.posts:
                assert post.status == "draft"
                assert post.blog_id
                blog = await runtime.blog_service.get_blog(post.blog_id)
                assert blog.status == "draft"

            first_post = drafts.campaign.posts[0]
            # Review-first requires approval before scheduling/publishing.
            after_early_approve = await svc.approve_campaign_post(
                campaign_id, first_post.id, now=now
            )
            assert after_early_approve.campaign.posts[0].status == "scheduled"
            assert after_early_approve.totals.draft == 1
            assert after_early_approve.totals.scheduled == 1
            assert after_early_approve.campaign.posts[1].status == "draft"
            assert after_early_approve.next_publish_at == datetime(
                2031, 5, 2, 9, 0, tzinfo=timezone.utc
            )

            with pytest.raises(ContentValidationError):
                await svc.approve_campaign_post(
                    campaign_id, first_post.id, now=now)

            # Unapproved draft never publishes when due.
            due_one = await runtime.automation_service.process_due(
                limit=25, now=datetime(2031, 5, 2, 10, 0, tzinfo=timezone.utc)
            )
            assert len(due_one.blog_ids) == 1
            mid = await svc.get_campaign_view(
                campaign_id, now=datetime(2031, 5, 2, 10, 0, tzinfo=timezone.utc)
            )
            assert mid.campaign.posts[0].status == "published"
            assert mid.campaign.posts[1].status == "draft"
            assert mid.totals.published == 1
            assert mid.campaign.status == "active"

            # Approving the second post after its scheduled slot publishes it.
            late = datetime(2031, 5, 4, 10, 0, tzinfo=timezone.utc)
            final = await svc.approve_campaign_post(
                campaign_id, mid.campaign.posts[1].id, now=late
            )
            assert final.campaign.posts[1].status == "published"
            assert final.campaign.status == "completed"
            assert final.totals.published == 2
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_pause_resume_cancel_preserve_content(tmp_path) -> None:
    async def scenario() -> None:
        runtime, _ = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams", "AI Workflow Audits for Lean Teams"],
            autopilot_batch_size=1,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=2, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=1, now=now)
            first = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            assert first.status == "scheduled"
            first_schedule_id = first.schedule_id
            first_blog_id = first.blog_id
            schedule = await runtime.blog_schedule_service.store.get_schedule(
                first_schedule_id
            )
            assert schedule is not None and schedule.status == "scheduled"

            paused = await svc.pause_campaign(campaign_id, now=now)
            assert paused.campaign.status == "paused"
            assert paused.campaign.paused_at is not None
            assert paused.campaign.posts[0].status == "paused"
            assert paused.campaign.posts[1].status == "pending"
            paused_schedule = await runtime.blog_schedule_service.store.get_schedule(
                first_schedule_id
            )
            assert paused_schedule is not None
            assert paused_schedule.status == "cancelled"
            # Generated draft is preserved, not deleted.
            preserved = await runtime.blog_service.get_blog(first_blog_id)
            assert preserved.status == "draft"

            while_paused = await svc.process_due(limit=5, now=now)
            assert while_paused.campaign_posts_processed == 0

            resumed = await svc.resume_campaign(
                campaign_id, background=False, now=now
            )
            assert resumed.campaign.status == "active"
            assert resumed.campaign.posts[0].status in ("draft", "pending")
            processed = await svc.process_due(limit=5, now=now)
            assert processed.campaign_posts_processed >= 1
            # Finish any remaining bounded work.
            if (await svc.get_campaign_view(campaign_id, now=now)).totals.pending:
                await svc.process_due(limit=5, now=now)
            after_resume = await svc.get_campaign_view(campaign_id, now=now)
            assert after_resume.totals.scheduled == 2
            first_again = after_resume.campaign.posts[0]
            assert first_again.blog_id == first_blog_id

            cancelled = await svc.cancel_campaign(campaign_id, now=now)
            assert cancelled.campaign.status == "cancelled"
            assert cancelled.campaign.cancelled_at is not None
            for post in cancelled.campaign.posts:
                assert post.status == "cancelled"
                blog = await runtime.blog_service.get_blog(post.blog_id)
                assert blog.status == "draft"
            for item in (
                await runtime.blog_schedule_service.list_schedules(limit=10)
            ).items:
                assert item.status == "cancelled"

            idle = await svc.process_due(limit=5, now=now)
            assert idle.campaign_posts_processed == 0
            blogs = await runtime.blog_service.list_blogs(limit=100)
            assert blogs.total == 2
            assert all(item.status == "draft" for item in blogs.items)

            with pytest.raises(ContentValidationError):
                await svc.pause_campaign(campaign_id, now=now)
            with pytest.raises(ContentValidationError):
                await svc.resume_campaign(campaign_id, background=False, now=now)
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_interrupted_generation_is_recovered_on_next_scheduler_pass(tmp_path) -> None:
    async def scenario() -> None:
        runtime, _ = _make_runtime(
            tmp_path,
            topics=["Recovered Topic One", "Recovered Topic Two"],
            autopilot_batch_size=2,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=2, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            interrupted_id = created.campaign.posts[0].id

            def interrupt(campaign) -> None:
                for post in campaign.posts:
                    if post.id == interrupted_id:
                        post.status = "generating"
                        post.attempts = 1
                        post.updated_at = now - timedelta(seconds=1200)

            await svc.store.mutate_campaign(campaign_id, interrupt)

            result = await svc.process_due(limit=2, now=now)
            assert result.posts_recovered == 1
            assert result.posts_failed == 0
            assert result.posts_scheduled == 2
            view = await svc.get_campaign_view(campaign_id, now=now)
            assert view.totals.scheduled == 2
            assert all(post.status == "scheduled" for post in view.campaign.posts)
            recovered = next(
                post for post in view.campaign.posts if post.id == interrupted_id
            )
            assert recovered.attempts == 2
            assert recovered.blog_id
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_failed_post_retry_recovers_without_duplicates_or_secret_leaks(
    tmp_path,
) -> None:
    async def scenario() -> None:
        responses = default_responses()
        failed_once = {"done": False}
        from fillip_content.schemas.blog import ArticleDraft

        healthy_payload = responses[ArticleDraft]

        def article_responder(prompt: str):
            if not failed_once["done"]:
                failed_once["done"] = True
                raise RuntimeError(
                    f"simulated model outage while using {SECRET_KEY} for auth"
                )
            return healthy_payload

        responses[ArticleDraft] = article_responder
        responses[AutopilotTopicPlan] = {
            "topics": [
                "First Topic Fails Once",
                "Second Topic Succeeds",
            ]
        }
        fake = FakeClaude(responses)
        runtime = Runtime(
            _settings(tmp_path, autopilot_batch_size=2),
            claude_factory=lambda: fake,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=2, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            first_run = await svc.process_due(limit=2, now=now)
            assert first_run.posts_failed == 1
            assert first_run.posts_scheduled == 1
            assert first_run.posts_generated == 1

            mid = await svc.get_campaign_view(campaign_id, now=now)
            failed_post = mid.campaign.posts[0]
            healthy_post = mid.campaign.posts[1]
            assert failed_post.status == "failed"
            assert "simulated model outage" in failed_post.error
            assert SECRET_KEY not in failed_post.error
            assert "[redacted]" in failed_post.error
            assert failed_post.attempts == 1
            assert failed_post.artifacts.outline is not None
            assert failed_post.artifacts.article is None
            assert healthy_post.status == "scheduled"
            assert healthy_post.attempts == 1
            healthy_blog_id = healthy_post.blog_id

            with pytest.raises(ContentValidationError):
                await svc.retry_failed_post(
                    campaign_id, healthy_post.id, background=False, now=now
                )

            retried = await svc.retry_failed_post(
                campaign_id, failed_post.id, background=False, now=now
            )
            assert retried.campaign.posts[0].status == "pending"
            assert retried.campaign.posts[0].error == ""

            second_run = await svc.process_due(limit=2, now=now)
            assert second_run.campaign_posts_processed == 1
            assert second_run.posts_failed == 0
            after_retry = await svc.get_campaign_view(campaign_id, now=now)
            recovered = after_retry.campaign.posts[0]
            assert recovered.status == "scheduled"
            assert recovered.attempts == 2
            assert recovered.blog_id
            assert after_retry.campaign.posts[1].blog_id == healthy_blog_id
            blogs = await runtime.blog_service.list_blogs(limit=100)
            assert blogs.total == 2

            due_now = datetime(2031, 5, 4, 10, 0, tzinfo=timezone.utc)
            await runtime.automation_service.process_due(limit=25, now=due_now)
            done = await svc.get_campaign_view(campaign_id, now=due_now)
            assert done.campaign.status == "completed"
            assert done.totals.published == 2
            assert all(post.status == "published" for post in done.campaign.posts)

            # Retrying a post of a completed campaign is refused safely.
            with pytest.raises(ContentValidationError):
                await svc.retry_failed_post(
                    campaign_id, failed_post.id, background=False, now=due_now
                )
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_near_future_campaign_publishes_at_due_after_restart_without_duplicates(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            scheduled = (await svc.get_campaign_view(campaign_id, now=now)).campaign
            post = scheduled.posts[0]
            assert post.status == "scheduled"
            blog_id = post.blog_id
            schedule_id = post.schedule_id
            slot = post.scheduled_at
            assert slot == datetime(2031, 5, 2, 9, 0, tzinfo=timezone.utc)
            ai_calls_after_generation = len(fake.calls)
        finally:
            await runtime.aclose()

        restarted = Runtime(runtime.settings, claude_factory=lambda: fake)
        try:
            publish_calls: list[str] = []
            original_publish = restarted.cms.publish_blog

            async def counting_publish(blog_id: str, *, published: bool = True):
                publish_calls.append(blog_id)
                return await original_publish(blog_id, published=published)

            restarted.cms.publish_blog = counting_publish  # type: ignore[method-assign]

            early = await restarted.automation_service.process_due(
                limit=25, now=slot - timedelta(seconds=1)
            )
            assert early.blogs_published == 0
            assert publish_calls == []
            still = await restarted.autopilot_service.get_campaign_view(
                campaign_id, now=slot - timedelta(seconds=1)
            )
            assert still.campaign.posts[0].status == "scheduled"
            assert still.totals.scheduled == 1
            assert still.campaign.status == "active"

            due = await restarted.automation_service.process_due(
                limit=25, now=slot
            )
            assert due.blogs_published == 1
            assert publish_calls == [blog_id]
            done = await restarted.autopilot_service.get_campaign_view(
                campaign_id, now=slot
            )
            published_post = done.campaign.posts[0]
            assert done.campaign.status == "completed"
            assert published_post.status == "published"
            assert published_post.blog_id == blog_id
            assert published_post.schedule_id == schedule_id
            assert published_post.published_url.startswith(
                "https://mock.fillip.local/blog/"
            )
            assert published_post.published_at is not None
            assert published_post.error == ""
            assert len(fake.calls) == ai_calls_after_generation

            stored_schedule = await restarted.blog_schedule_store.get_schedule(
                schedule_id
            )
            assert stored_schedule is not None
            assert stored_schedule.status == "published"
            assert stored_schedule.attempts == 1
            assert stored_schedule.published_url == published_post.published_url
            assert stored_schedule.last_error == ""
            stored_blog = await restarted.blog_service.get_blog(blog_id)
            assert stored_blog.status == "published"

            # A later scheduler pass and a fresh runtime never publish twice or
            # regenerate the already published content.
            repeat = await restarted.automation_service.process_due(
                limit=25, now=slot + timedelta(hours=1)
            )
            assert repeat.blogs_published == 0
            assert publish_calls == [blog_id]
            restarted_again = Runtime(
                restarted.settings, claude_factory=lambda: fake
            )
            try:
                again = await restarted_again.automation_service.process_due(
                    limit=25, now=slot + timedelta(hours=2)
                )
                assert again.blogs_published == 0
                final = await restarted_again.autopilot_service.get_campaign_view(
                    campaign_id, now=slot + timedelta(hours=2)
                )
                assert final.campaign.status == "completed"
                assert final.campaign.posts[0].status == "published"
                assert (
                    await restarted_again.blog_schedule_service.list_schedules(
                        limit=10
                    )
                ).total == 1
                assert (
                    await restarted_again.blog_service.list_blogs(limit=100)
                ).total == 1
                assert len(fake.calls) == ai_calls_after_generation
            finally:
                await restarted_again.aclose()
        finally:
            await restarted.aclose()

    asyncio.run(scenario())


def test_publish_failure_retry_syncs_publishing_and_completes_without_duplicate(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
            automation_max_attempts=1,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            post = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            schedule_id = post.schedule_id
            blog_id = post.blog_id
            slot = post.scheduled_at
            ai_calls_after_generation = len(fake.calls)

            async def failing_publish(blog_id_arg: str, *, published: bool = True):
                raise CMSRequestError("temporary CMS outage")

            runtime.cms.publish_blog = failing_publish  # type: ignore[method-assign]
            failed = await runtime.automation_service.process_due(
                limit=25, now=slot
            )
            assert failed.blogs_failed == 1
            assert failed.blogs_retried == 0
            view = await svc.get_campaign_view(campaign_id, now=slot)
            failed_post = view.campaign.posts[0]
            assert view.campaign.status == "active"
            assert failed_post.status == "failed"
            assert "temporary CMS outage" in failed_post.error
            assert failed_post.schedule_id == schedule_id
            assert failed_post.blog_id == blog_id
            assert view.totals.failed == 1
            stored_failed = await runtime.blog_schedule_store.get_schedule(
                schedule_id
            )
            assert stored_failed is not None
            assert stored_failed.status == "failed"
            assert stored_failed.attempts == 1
            assert "temporary CMS outage" in stored_failed.last_error

            retry_at = slot + timedelta(seconds=10)
            await runtime.blog_schedule_service.retry_schedule(
                schedule_id, run_now=False, now=retry_at
            )
            retried_view = await svc.get_campaign_view(
                campaign_id, now=retry_at
            )
            retried_post = retried_view.campaign.posts[0]
            assert retried_post.status == "scheduled"
            assert retried_post.error == ""
            assert retried_post.schedule_id == schedule_id
            assert retried_post.scheduled_at == retry_at

            publish_calls: list[str] = []
            mid_publish_status: dict[str, Any] = {}
            original_publish = _mock_publish(runtime)

            async def observing_publish(
                blog_id_arg: str, *, published: bool = True
            ):
                publish_now = retry_at + timedelta(seconds=5)
                stored = await runtime.autopilot_store.get_campaign(campaign_id)
                mid_publish_status["stored_post"] = stored.posts[0].status
                mid = await svc.get_campaign_view(
                    campaign_id, now=publish_now
                )
                mid_publish_status["post"] = mid.campaign.posts[0].status
                mid_publish_status["scheduled_total"] = mid.totals.scheduled
                publish_calls.append(blog_id_arg)
                return await original_publish(blog_id_arg, published=published)

            runtime.cms.publish_blog = observing_publish  # type: ignore[method-assign]
            publish_now = retry_at + timedelta(seconds=5)
            published = await runtime.automation_service.process_due(
                limit=25, now=publish_now
            )
            assert published.blogs_published == 1
            assert mid_publish_status == {
                "stored_post": "publishing",
                "post": "publishing",
                "scheduled_total": 1,
            }
            assert publish_calls == [blog_id]
            final = await svc.get_campaign_view(
                campaign_id, now=publish_now + timedelta(seconds=1)
            )
            final_post = final.campaign.posts[0]
            assert final.campaign.status == "completed"
            assert final_post.status == "published"
            assert final_post.error == ""
            assert final_post.published_url.startswith(
                "https://mock.fillip.local/blog/"
            )
            assert final_post.published_at is not None
            assert final_post.schedule_id == schedule_id
            assert len(fake.calls) == ai_calls_after_generation
            assert (
                await runtime.blog_schedule_service.list_schedules(limit=10)
            ).total == 1
            assert (
                await runtime.blog_service.list_blogs(limit=100)
            ).total == 1

            repeat = await runtime.automation_service.process_due(
                limit=25, now=publish_now + timedelta(hours=1)
            )
            assert repeat.blogs_published == 0
            assert publish_calls == [blog_id]
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_retry_failed_post_publishes_after_failure_without_regenerating_ai(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
            automation_max_attempts=1,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            post = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            schedule_id = post.schedule_id
            blog_id = post.blog_id
            slot = post.scheduled_at
            ai_calls_after_generation = len(fake.calls)

            async def failing_publish(blog_id_arg: str, *, published: bool = True):
                raise CMSRequestError("CMS temporarily unreachable")

            runtime.cms.publish_blog = failing_publish  # type: ignore[method-assign]
            await runtime.automation_service.process_due(limit=25, now=slot)
            failed_view = await svc.get_campaign_view(campaign_id, now=slot)
            failed_post = failed_view.campaign.posts[0]
            assert failed_post.status == "failed"
            assert "CMS temporarily unreachable" in failed_post.error

            publish_calls: list[str] = []
            original_publish = runtime.cms.publish_blog

            async def counting_publish(blog_id_arg: str, *, published: bool = True):
                publish_calls.append(blog_id_arg)
                return await original_publish(blog_id_arg, published=published)

            # Restore the real mock CMS publisher for the retry path.
            runtime.cms.publish_blog = _mock_publish(runtime)  # type: ignore[method-assign]
            original_publish = runtime.cms.publish_blog

            async def counted_publish(blog_id_arg: str, *, published: bool = True):
                publish_calls.append(blog_id_arg)
                return await original_publish(blog_id_arg, published=published)

            runtime.cms.publish_blog = counted_publish  # type: ignore[method-assign]

            retry_at = slot + timedelta(minutes=1)
            retried = await svc.retry_failed_post(
                campaign_id, failed_post.id, background=False, now=retry_at
            )
            assert retried.campaign.posts[0].status == "pending"
            assert retried.campaign.posts[0].error == ""

            processed = await svc.process_due(limit=5, now=retry_at)
            assert processed.posts_failed == 0
            assert processed.posts_scheduled == 1
            rescheduled = await svc.get_campaign_view(campaign_id, now=retry_at)
            rescheduled_post = rescheduled.campaign.posts[0]
            assert rescheduled_post.status == "scheduled"
            assert rescheduled_post.schedule_id == schedule_id
            assert rescheduled_post.blog_id == blog_id
            assert len(fake.calls) == ai_calls_after_generation
            assert (
                await runtime.blog_service.list_blogs(limit=100)
            ).total == 1

            published = await runtime.automation_service.process_due(
                limit=25, now=retry_at + timedelta(seconds=5)
            )
            assert published.blogs_published == 1
            assert publish_calls == [blog_id]
            done = await svc.get_campaign_view(
                campaign_id, now=retry_at + timedelta(seconds=6)
            )
            assert done.campaign.status == "completed"
            assert done.campaign.posts[0].status == "published"
            assert done.campaign.posts[0].error == ""
            assert len(fake.calls) == ai_calls_after_generation

            repeat = await runtime.automation_service.process_due(
                limit=25, now=retry_at + timedelta(hours=1)
            )
            assert repeat.blogs_published == 0
            assert publish_calls == [blog_id]
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_autopilot_watcher_publishes_near_future_job_without_global_polling(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
            automation_poll_seconds=0,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=True,
                now=now,
            )
            campaign_id = created.campaign.id
            post = created.campaign.posts[0]
            for _ in range(100):
                view = await svc.get_campaign_view(campaign_id, now=now)
                post = view.campaign.posts[0]
                if post.status == "scheduled":
                    break
                await asyncio.sleep(0.05)
            assert post.status == "scheduled"
            schedule_id = post.schedule_id
            schedule = await runtime.blog_schedule_store.get_schedule(schedule_id)
            assert schedule is not None
            ai_calls = len(fake.calls)

            due = datetime.now(timezone.utc) + timedelta(seconds=1.2)
            await runtime.blog_schedule_store.save_schedule(
                schedule.model_copy(
                    update={"scheduled_at": due, "updated_at": now}
                )
            )
            await svc.store.update_campaign_post(
                campaign_id,
                post.model_copy(update={"scheduled_at": due, "updated_at": now}),
            )
            svc._signal_schedule_wake()

            for _ in range(100):
                await asyncio.sleep(0.1)
                view = await svc.get_campaign_view(campaign_id)
                if view.campaign.posts[0].status == "published":
                    break
            assert view.campaign.status == "completed"
            final_post = view.campaign.posts[0]
            assert final_post.status == "published"
            assert final_post.published_url.startswith(
                "https://mock.fillip.local/blog/"
            )
            assert len(fake.calls) == ai_calls
            stored = await runtime.blog_schedule_store.get_schedule(schedule_id)
            assert stored is not None and stored.status == "published"
            blogs = await runtime.blog_service.list_blogs(limit=100)
            assert blogs.total == 1
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_start_polling_watcher_recovers_persisted_campaign_and_stops(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
            automation_poll_seconds=0,
        )
        now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
        try:
            svc = runtime.autopilot_service
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            post = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            assert post.status == "scheduled"
            schedule_id = post.schedule_id
            assert svc._schedule_watcher is None
            ai_calls = len(fake.calls)

            due = datetime.now(timezone.utc) + timedelta(seconds=1.2)
            schedule = await runtime.blog_schedule_store.get_schedule(schedule_id)
            assert schedule is not None
            await runtime.blog_schedule_store.save_schedule(
                schedule.model_copy(
                    update={"scheduled_at": due, "updated_at": now}
                )
            )
            await svc.store.update_campaign_post(
                campaign_id,
                post.model_copy(update={"scheduled_at": due, "updated_at": now}),
            )
        finally:
            await runtime.aclose()

        restarted = Runtime(runtime.settings, claude_factory=lambda: fake)
        try:
            restarted.automation_service.start_polling()
            watcher = restarted.autopilot_service._schedule_watcher
            assert watcher is not None and not watcher.done()

            view = await restarted.autopilot_service.get_campaign_view(campaign_id)
            for _ in range(150):
                view = await restarted.autopilot_service.get_campaign_view(
                    campaign_id
                )
                if view.campaign.posts[0].status == "published":
                    break
                await asyncio.sleep(0.1)
            assert view.campaign.status == "completed"
            final_post = view.campaign.posts[0]
            assert final_post.status == "published"
            assert final_post.published_url.startswith(
                "https://mock.fillip.local/blog/"
            )
            assert len(fake.calls) == ai_calls

            await restarted.automation_service.stop_polling()
            assert restarted.autopilot_service._schedule_watcher is None
            assert watcher.done()
        finally:
            await restarted.aclose()

    asyncio.run(scenario())


def test_externally_cancelled_campaign_schedule_becomes_retryable_failure(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            post = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            old_schedule_id = post.schedule_id
            planned_slot = post.scheduled_at
            ai_calls = len(fake.calls)

            await runtime.blog_schedule_service.cancel_schedule(
                schedule_id=old_schedule_id
            )
            cancelled = await svc.get_campaign_view(campaign_id, now=now)
            cancelled_post = cancelled.campaign.posts[0]
            assert cancelled_post.status == "failed"
            assert "cancelled" in cancelled_post.error.lower()

            retry_at = now + timedelta(minutes=1)
            await svc.retry_failed_post(
                campaign_id, cancelled_post.id, background=False, now=retry_at
            )
            processed = await svc.process_due(limit=5, now=retry_at)
            assert processed.posts_scheduled == 1
            rescheduled = await svc.get_campaign_view(campaign_id, now=retry_at)
            rescheduled_post = rescheduled.campaign.posts[0]
            assert rescheduled_post.status == "scheduled"
            assert rescheduled_post.schedule_id != old_schedule_id
            assert rescheduled_post.scheduled_at == planned_slot
            assert len(fake.calls) == ai_calls

            published = await runtime.automation_service.process_due(
                limit=25, now=planned_slot
            )
            assert published.blogs_published == 1
            done = await svc.get_campaign_view(
                campaign_id, now=planned_slot + timedelta(seconds=1)
            )
            assert done.campaign.status == "completed"
            assert done.campaign.posts[0].status == "published"
            assert len(fake.calls) == ai_calls
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def _mock_publish(runtime: Runtime):
    """Return the mock CMS publish implementation even after monkeypatching."""

    async def publish(blog_id: str, *, published: bool = True):
        from fillip_content.integrations.cms.mock.client import MockCMSClient

        return await MockCMSClient.publish_blog(
            runtime.cms, blog_id, published=published
        )

    return publish


def test_rescheduled_campaign_schedule_updates_post_and_publishes_at_new_time(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, _ = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            post = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            old_slot = post.scheduled_at
            schedule_id = post.schedule_id

            new_slot = datetime(2031, 5, 3, 12, 0, tzinfo=timezone.utc)
            await runtime.blog_schedule_service.reschedule_schedule(
                schedule_id,
                new_slot,
                timezone_name="UTC",
                now=now,
            )
            resynced = await svc.get_campaign_view(campaign_id, now=now)
            assert resynced.campaign.posts[0].scheduled_at == new_slot
            assert resynced.next_publish_at == new_slot

            publish_calls: list[str] = []
            original_publish = runtime.cms.publish_blog

            async def counting_publish(blog_id: str, *, published: bool = True):
                publish_calls.append(blog_id)
                return await original_publish(blog_id, published=published)

            runtime.cms.publish_blog = counting_publish  # type: ignore[method-assign]

            early = await runtime.automation_service.process_due(
                limit=25, now=old_slot + timedelta(hours=1)
            )
            assert early.blogs_published == 0
            assert publish_calls == []
            due = await runtime.automation_service.process_due(
                limit=25, now=new_slot
            )
            assert due.blogs_published == 1
            assert publish_calls == [post.blog_id]
            done = await svc.get_campaign_view(campaign_id, now=new_slot)
            assert done.campaign.status == "completed"
            assert done.campaign.posts[0].status == "published"
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_retry_recreates_missing_cms_draft_from_artifacts_without_ai_calls(
    tmp_path,
) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=["AI Reporting for Lean Teams"],
            autopilot_batch_size=2,
        )
        try:
            svc = runtime.autopilot_service
            now = datetime(2031, 5, 1, 0, 0, tzinfo=timezone.utc)
            created = await svc.create_campaign(
                _campaign_input(posts_count=1, mode="auto_publish"),
                background=False,
                now=now,
            )
            campaign_id = created.campaign.id
            await svc.process_due(limit=5, now=now)
            post = (await svc.get_campaign_view(campaign_id, now=now)).campaign.posts[0]
            old_blog_id = post.blog_id
            old_schedule_id = post.schedule_id
            slot = post.scheduled_at
            ai_calls_after_generation = len(fake.calls)

            await runtime.cms.delete_blog(old_blog_id)
            missing = await runtime.automation_service.process_due(
                limit=25, now=slot
            )
            assert missing.blogs_failed == 1
            failed_view = await svc.get_campaign_view(campaign_id, now=slot)
            failed_post = failed_view.campaign.posts[0]
            assert failed_post.status == "failed"
            assert "not found" in failed_post.error.lower()
            stored_schedule = await runtime.blog_schedule_store.get_schedule(
                old_schedule_id
            )
            assert stored_schedule is not None
            assert stored_schedule.status == "failed"

            retry_at = slot + timedelta(minutes=1)
            await svc.retry_failed_post(
                campaign_id, failed_post.id, background=False, now=retry_at
            )
            processed = await svc.process_due(limit=5, now=retry_at)
            assert processed.posts_failed == 0
            recovered = await svc.get_campaign_view(campaign_id, now=retry_at)
            recovered_post = recovered.campaign.posts[0]
            assert recovered_post.status == "scheduled"
            assert recovered_post.blog_id
            assert recovered_post.blog_id != old_blog_id
            assert recovered_post.schedule_id
            assert recovered_post.schedule_id != old_schedule_id
            assert len(fake.calls) == ai_calls_after_generation
            blogs = await runtime.blog_service.list_blogs(limit=100)
            assert blogs.total == 1
            assert blogs.items[0].status == "draft"

            published = await runtime.automation_service.process_due(
                limit=25, now=retry_at + timedelta(seconds=5)
            )
            assert published.blogs_published == 1
            done = await svc.get_campaign_view(
                campaign_id, now=retry_at + timedelta(seconds=6)
            )
            assert done.campaign.status == "completed"
            assert done.campaign.posts[0].status == "published"
            assert len(fake.calls) == ai_calls_after_generation
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_run_failure_can_be_retried_from_saved_stage(tmp_path) -> None:
    async def scenario() -> None:
        responses = default_responses()
        from fillip_content.schemas.blog import ArticleDraft

        payload = responses[ArticleDraft]
        attempts = {"count": 0}

        def flaky_article(prompt: str):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("temporary model outage")
            return payload

        responses[ArticleDraft] = flaky_article
        responses[AutopilotTopicPlan] = {
            "topics": ["Recoverable Topic About AI Reporting"]
        }
        fake = FakeClaude(responses)
        runtime = Runtime(
            _settings(tmp_path), claude_factory=lambda: fake
        )
        try:
            svc = runtime.autopilot_service
            run = await svc.run_one_click(idempotency_key="retryable")
            assert run.status == "failed"
            steps = {step.key: step.status for step in run.steps}
            assert steps["research"] == "completed"
            assert steps["select_topic"] == "completed"
            assert steps["writing"] == "failed"
            assert run.artifacts.research is not None
            assert run.artifacts.keywords is not None
            assert run.artifacts.outline is not None
            assert run.artifacts.article is None
            assert "temporary model outage" in run.error
            assert run.blog_id == ""

            # Retry resumes writing without repeating topic selection.
            planner_before_retry = len(
                [
                    call
                    for call in fake.calls
                    if call["schema"] is AutopilotTopicPlan
                ]
            )
            retry = await svc.retry_run(run.id, background=False)
            assert retry.status == "running"
            resumed = await svc.execute_run(run.id)
            assert resumed.status == "completed", resumed.error
            assert resumed.artifacts.article is not None
            assert resumed.published_url.startswith("https://mock.fillip.local/blog/")
            assert attempts["count"] == 2
            planner_calls = [
                call
                for call in fake.calls
                if call["schema"] is AutopilotTopicPlan
            ]
            assert len(planner_calls) == planner_before_retry

            # Completed run cannot be retried.
            with pytest.raises(ContentValidationError):
                await svc.retry_run(run.id, background=False)
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


def test_campaign_creation_validation_and_idempotency(tmp_path) -> None:
    async def scenario() -> None:
        runtime, fake = _make_runtime(
            tmp_path,
            topics=[
                "AI Reporting for Lean Teams",
                "AI Workflow Audits for Lean Teams",
                "AI Knowledge Base Maintenance",
                "AI Vendor Evaluation Checklist",
            ],
        )
        try:
            svc = runtime.autopilot_service
            payload = _campaign_input(
                posts_count=2,
                frequency="custom",
                custom_interval_days=4,
                timezone="Asia/Kolkata",
                idempotency_key="campaign-key-1",
            )
            first = await svc.create_campaign(payload, background=False)
            again = await svc.create_campaign(payload, background=False)
            assert again.campaign.id == first.campaign.id
            assert first.campaign.interval_days == 4
            assert first.campaign.timezone == "Asia/Kolkata"
            assert [p.scheduled_at.isoformat() for p in first.campaign.posts] == [
                "2031-05-02T03:30:00+00:00",
                "2031-05-06T03:30:00+00:00",
            ]
            assert len(
                [c for c in fake.calls if c["schema"] is AutopilotTopicPlan]
            ) == 1

            for overrides in (
                {"timezone": "Mars/Olympus"},
                {"start_date": "2031/05/02"},
                {"preferred_time": "9:00"},
                {"frequency": "custom", "custom_interval_days": 0},
                {"destination": "linkedin"},
            ):
                with pytest.raises(ContentValidationError):
                    await svc.create_campaign(
                        _campaign_input(**overrides), background=False
                    )
            with pytest.raises(Exception):
                _campaign_input(posts_count=0)
            assert (await svc.list_campaigns()).total == 1
        finally:
            await runtime.aclose()

    asyncio.run(scenario())


# ----------------------------------------------------------------------- API


def _wait_for(predicate, *, timeout: float = 15.0) -> Any:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for condition (last={last!r})")


@pytest.fixture
def api_runtime(tmp_path):
    topics = [
        "API Topic One for AI Reporting",
        "API Topic Two for AI Workflow",
        "API Topic Three for AI Vendor Review",
        "API Topic Four for AI Onboarding",
        "API Topic Five for AI Support",
    ]
    fake = FakeClaude(_responses(topics))
    runtime = Runtime(
        _settings(tmp_path, autopilot_batch_size=2),
        claude_factory=lambda: fake,
    )
    return runtime


@pytest.fixture
def client(api_runtime, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    app = create_app(runtime=api_runtime)
    with TestClient(app) as test_client:
        yield test_client


def test_autopilot_api_status_run_list_and_error_shapes(client) -> None:
    status = client.get("/api/autopilot/status")
    assert status.status_code == 200
    data = status.json()
    assert data["cms_mode"] == "mock"
    assert data["simulated_publishing"] is True
    assert "image_generation_configured" in data
    assert "api_key" not in status.text.lower()
    assert SECRET_KEY not in status.text

    missing = client.get("/api/autopilot/runs/does-not-exist")
    assert missing.status_code == 404
    body = missing.json()
    assert body["success"] is False
    assert body["error"]["code"] == "not_found"

    started = client.post(
        "/api/autopilot/runs", json={"idempotency_key": "api-click-1"}
    )
    assert started.status_code == 200, started.text
    run = started.json()
    assert run["idempotency_key"] == "api-click-1"
    assert SECRET_KEY not in started.text

    completed = _wait_for(
        lambda: (
            lambda res: res.json() if res.json().get("status") == "completed" else None
        )(client.get(f"/api/autopilot/runs/{run['id']}"))
    )
    assert completed["published_url"].startswith("https://mock.fillip.local/blog/")
    assert completed["simulated"] is True
    assert all(
        step["status"] in ("completed", "skipped") for step in completed["steps"]
    )

    again = client.post(
        "/api/autopilot/runs", json={"idempotency_key": "api-click-1"}
    )
    assert again.json()["id"] == run["id"]

    listing = client.get("/api/autopilot/runs", params={"limit": 5})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    retry_completed = client.post(f"/api/autopilot/runs/{run['id']}/retry")
    assert retry_completed.status_code == 422
    assert retry_completed.json()["error"]["code"] == "validation_error"

    process = client.post("/api/autopilot/process-due", json={"limit": 5})
    assert process.status_code == 200
    process_body = process.json()
    assert "autopilot_generated" in process_body
    assert "blog_ids" in process_body


def test_autopilot_api_campaigns_review_approve_and_pause(client) -> None:
    invalid = client.post(
        "/api/autopilot/campaigns",
        json={
            "name": "Bad Timezone",
            "posts_count": 1,
            "start_date": "2031-05-02",
            "frequency": "daily",
            "preferred_time": "09:00",
            "timezone": "Mars/Olympus",
            "mode": "auto_publish",
        },
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"

    unsupported_destination = client.post(
        "/api/autopilot/campaigns",
        json={
            "name": "Unsupported Destination",
            "posts_count": 1,
            "start_date": "2031-05-02",
            "frequency": "daily",
            "preferred_time": "09:00",
            "timezone": "UTC",
            "destination": "linkedin",
            "mode": "auto_publish",
        },
    )
    assert unsupported_destination.status_code == 422
    assert unsupported_destination.json()["error"]["code"] == "validation_error"

    missing = client.post(
        "/api/autopilot/campaigns",
        json={
            "name": "",
            "posts_count": 1,
            "start_date": "2031-05-02",
            "mode": "auto_publish",
        },
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "request_validation_error"

    created = client.post(
        "/api/autopilot/campaigns",
        json={
            "name": "API Review Campaign",
            "posts_count": 1,
            "start_date": "2020-01-01",
            "frequency": "daily",
            "preferred_time": "00:00",
            "timezone": "UTC",
            "mode": "review_first",
            "idempotency_key": "api-campaign-1",
        },
    )
    assert created.status_code == 200, created.text
    campaign_id = created.json()["campaign"]["id"]

    draft = _wait_for(
        lambda: (
            lambda res: (
                res.json()
                if res.json()["campaign"]["posts"][0]["status"] == "draft"
                else None
            )
        )(client.get(f"/api/autopilot/campaigns/{campaign_id}"))
    )
    assert draft["totals"]["draft"] == 1
    post_id = draft["campaign"]["posts"][0]["id"]

    duplicate = client.post(
        "/api/autopilot/campaigns",
        json={
            "name": "API Review Campaign",
            "posts_count": 1,
            "start_date": "2020-01-01",
            "frequency": "daily",
            "preferred_time": "00:00",
            "timezone": "UTC",
            "mode": "review_first",
            "idempotency_key": "api-campaign-1",
        },
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["campaign"]["id"] == campaign_id

    listing = client.get("/api/autopilot/campaigns")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    approved = client.post(
        f"/api/autopilot/campaigns/{campaign_id}/posts/{post_id}/approve"
    )
    assert approved.status_code == 200, approved.text
    approved_body = approved.json()
    assert approved_body["campaign"]["posts"][0]["status"] == "published"
    assert approved_body["campaign"]["status"] == "completed"
    assert approved_body["totals"]["published"] == 1
    assert approved_body["campaign"]["posts"][0]["published_url"].startswith(
        "https://mock.fillip.local/blog/"
    )

    # Completed campaigns cannot be paused/cancelled.
    pause_completed = client.post(
        f"/api/autopilot/campaigns/{campaign_id}/pause"
    )
    assert pause_completed.status_code == 422

    second = client.post(
        "/api/autopilot/campaigns",
        json={
            "name": "API Auto Campaign",
            "posts_count": 2,
            "start_date": "2031-05-02",
            "frequency": "alternate_days",
            "preferred_time": "09:00",
            "timezone": "UTC",
            "mode": "auto_publish",
            "idempotency_key": "api-campaign-2",
        },
    )
    assert second.status_code == 200, second.text
    second_body = second.json()
    second_id = second_body["campaign"]["id"]
    assert second_body["totals"]["total"] == 2

    scheduled = _wait_for(
        lambda: (
            lambda res: (
                res.json()
                if res.json()["totals"]["scheduled"] == 2
                else None
            )
        )(client.get(f"/api/autopilot/campaigns/{second_id}"))
    )
    assert all(
        post["status"] == "scheduled" for post in scheduled["campaign"]["posts"]
    )

    paused = client.post(f"/api/autopilot/campaigns/{second_id}/pause")
    assert paused.status_code == 200
    assert paused.json()["campaign"]["status"] == "paused"
    assert all(
        post["status"] == "paused" for post in paused.json()["campaign"]["posts"]
    )

    resumed = client.post(f"/api/autopilot/campaigns/{second_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["campaign"]["status"] == "active"

    resumed_ready = _wait_for(
        lambda: (
            lambda res: (
                res.json()
                if res.json()["totals"]["scheduled"] == 2
                else None
            )
        )(client.get(f"/api/autopilot/campaigns/{second_id}"))
    )
    assert resumed_ready["totals"]["scheduled"] == 2

    no_failures = client.post(
        f"/api/autopilot/campaigns/{second_id}/retry-failed"
    )
    assert no_failures.status_code == 422
    assert no_failures.json()["error"]["code"] == "validation_error"
    healthy_post_id = resumed_ready["campaign"]["posts"][0]["id"]
    not_failed = client.post(
        f"/api/autopilot/campaigns/{second_id}/posts/{healthy_post_id}/retry"
    )
    assert not_failed.status_code == 422
    assert not_failed.json()["error"]["code"] == "validation_error"

    cancelled = client.post(f"/api/autopilot/campaigns/{second_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["campaign"]["status"] == "cancelled"
    assert all(
        post["status"] == "cancelled" for post in cancelled.json()["campaign"]["posts"]
    )
    assert all(
        post["blog_id"] for post in cancelled.json()["campaign"]["posts"]
    )
