"""Focused mocked tests for blog file import and scheduled blog publishing."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import FakeClaude, article_body
from mcp.server.mcpserver.exceptions import ToolError

from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import (
    CMSAuthError,
    CMSRequestError,
    ContentValidationError,
)
from fillip_content.mcp.server import create_server
from fillip_content.schemas.blog import BlogInput
from fillip_content.schemas.social import utcnow

REPO_ROOT = Path(__file__).resolve().parents[1]


def _valid_blog_input(title: str = "Scheduled AI Automation Guide") -> BlogInput:
    return BlogInput(
        title=title,
        excerpt="Practical guide to scheduled publishing.",
        body_markdown=article_body(),
        category="AI Automation",
        tags=["AI", "Automation"],
        focus_keyword="AI automation for small business",
        meta_title=title,
        meta_description="Practical guide to scheduled publishing.",
    )


async def _scheduled_draft(
    runtime: Runtime,
    *,
    scheduled_at: datetime | str,
    timezone_name: str = "UTC",
    title: str = "Scheduled AI Automation Guide",
) -> tuple[str, str]:
    blog = await runtime.blog_service.save_draft(_valid_blog_input(title))
    schedule = await runtime.blog_schedule_service.schedule_blog(
        blog.id, scheduled_at, timezone_name=timezone_name
    )
    return blog.id, schedule.id


def test_import_multi_file_markdown_and_txt_as_drafts(
    runtime: Runtime, tmp_path: Path
) -> None:
    content = tmp_path / "content_blogs"
    content.mkdir()
    md = content / "first.md"
    md_text = (
        "---\n"
        "title: Imported AI Guide\n"
        "excerpt: Imported excerpt.\n"
        "category: AI Automation\n"
        "tags:\n"
        "  - AI\n"
        "  - Automation\n"
        "featured_image: https://mock.fillip.local/cover.png\n"
        "---\n\n" + article_body()
    )
    md.write_text(md_text, encoding="utf-8")
    txt = content / "second-post.txt"
    txt_text = "Plain Text Imported Post\n\n" + ("Plain text body sentence. " * 80)
    txt.write_text(txt_text, encoding="utf-8")
    originals = {md: md.read_bytes(), txt: txt.read_bytes()}

    async def scenario() -> None:
        server = create_server(runtime=runtime)
        result = await server.call_tool(
            "import_blog_files", {"content_dir": str(content)}
        )
        assert result.is_error is False
        data = result.structured_content
        assert data["imported"] == 2
        assert data["failed"] == 0
        assert data["skipped"] == 0
        by_name = {item["filename"]: item for item in data["results"]}
        assert set(by_name) == {"first.md", "second-post.txt"}
        for item in by_name.values():
            assert item["status"] == "imported"
            assert item["blog_id"]
            assert item["slug"]
            assert item["errors"] == []

        md_blog = await runtime.blog_service.get_blog(by_name["first.md"]["blog_id"])
        assert md_blog.status == "draft"
        assert md_blog.published_at is None
        assert md_blog.title == "Imported AI Guide"
        assert md_blog.slug == "imported-ai-guide"
        assert md_blog.excerpt == "Imported excerpt."
        assert md_blog.category == "AI Automation"
        assert md_blog.tags == ["AI", "Automation"]
        assert md_blog.featured_image == "https://mock.fillip.local/cover.png"

        txt_blog = await runtime.blog_service.get_blog(
            by_name["second-post.txt"]["blog_id"]
        )
        assert txt_blog.status == "draft"
        assert txt_blog.published_at is None
        assert txt_blog.title == "Plain Text Imported Post"
        assert txt_blog.slug == "plain-text-imported-post"
        assert txt_blog.excerpt.startswith("Plain text body sentence.")
        assert txt_blog.excerpt != txt_blog.title

    asyncio.run(scenario())
    for path, original in originals.items():
        assert path.exists()
        assert path.read_bytes() == original


def test_import_uses_configured_blog_import_dir_by_default(
    runtime: Runtime, tmp_path: Path
) -> None:
    content = tmp_path / "configured_blogs"
    content.mkdir()
    source = content / "configured-post.md"
    source.write_text(
        "# Configured Imported Post\n\n" + ("configured content sentence. " * 60),
        encoding="utf-8",
    )
    original = source.read_bytes()
    runtime.settings.blog_import_dir = str(content)

    async def scenario() -> None:
        server = create_server(runtime=runtime)
        result = await server.call_tool("import_blog_files", {})
        data = result.structured_content
        assert data["imported"] == 1
        item = data["results"][0]
        assert item["filename"] == "configured-post.md"
        assert item["status"] == "imported"
        blog = await runtime.blog_service.get_blog(item["blog_id"])
        assert blog.status == "draft"
        assert blog.title == "Configured Imported Post"

        selected = await server.call_tool(
            "import_blog_files", {"files": ["configured-post.md"]}
        )
        assert selected.structured_content["skipped"] == 1
        assert selected.structured_content["imported"] == 0

    asyncio.run(scenario())
    assert source.exists()
    assert source.read_bytes() == original


def test_import_selected_invalid_and_duplicate_files(
    runtime: Runtime, tmp_path: Path
) -> None:
    content = tmp_path / "docs"
    content.mkdir()
    good = content / "good.md"
    good.write_text(
        "# Good Imported Post\n\n" + ("imported paragraph words here. " * 60),
        encoding="utf-8",
    )
    broken = content / "broken.md"
    broken.write_text("---\ntitle: Broken\nNo closing delimiter", encoding="utf-8")
    empty = content / "empty.txt"
    empty.write_text("   \n\n", encoding="utf-8")
    asset = content / "asset.pdf"
    asset.write_bytes(b"%PDF-fake")
    originals = {
        path: path.read_bytes() for path in (good, broken, empty, asset)
    }

    async def scenario() -> None:
        server = create_server(runtime=runtime)
        first = await server.call_tool(
            "import_blog_files",
            {
                "files": [
                    "good.md",
                    "broken.md",
                    "empty.txt",
                    "missing.md",
                    "asset.pdf",
                ],
                "content_dir": str(content),
            },
        )
        data = first.structured_content
        by_name = {item["filename"]: item for item in data["results"]}
        assert data["imported"] == 1
        assert data["failed"] == 4
        assert (await runtime.blog_service.list_blogs(limit=100)).total == 1
        good_result = by_name["good.md"]
        assert good_result["status"] == "imported"
        assert good_result["slug"] == "good-imported-post"
        assert good_result["errors"] == []
        for name in ("broken.md", "empty.txt", "missing.md", "asset.pdf"):
            assert by_name[name]["status"] == "failed"
            assert by_name[name]["errors"]
        assert "frontmatter" in by_name["broken.md"]["errors"][0].lower()
        assert "Unsupported" in by_name["asset.pdf"]["errors"][0]

        duplicate = await server.call_tool(
            "import_blog_files",
            {"files": ["good.md"], "content_dir": str(content)},
        )
        dup_data = duplicate.structured_content
        assert dup_data["imported"] == 0
        assert dup_data["skipped"] == 1
        dup_item = dup_data["results"][0]
        assert dup_item["status"] == "skipped"
        assert dup_item["blog_id"] == good_result["blog_id"]
        assert dup_item["slug"] == good_result["slug"]

        all_files = await server.call_tool(
            "import_blog_files", {"content_dir": str(content)}
        )
        all_data = all_files.structured_content
        assert all_data["imported"] == 0
        assert all_data["skipped"] == 1
        assert all_data["failed"] == 2
        assert (await runtime.blog_service.list_blogs(limit=100)).total == 1

    asyncio.run(scenario())
    for path, original in originals.items():
        assert path.exists()
        assert path.read_bytes() == original


def test_schedule_future_blog_stays_draft_then_publishes_when_due(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(_valid_blog_input())
        future = utcnow() + timedelta(hours=1)
        server = create_server(runtime=runtime)
        scheduled = await server.call_tool(
            "schedule_blog",
            {
                "blog_id": blog.id,
                "scheduled_at": future.isoformat(),
                "timezone": "UTC",
            },
        )
        data = scheduled.structured_content
        assert data["status"] == "scheduled"
        assert data["blog_id"] == blog.id
        assert data["attempts"] == 0
        assert data["published_at"] is None
        assert data["last_error"] == ""
        schedule_id = data["id"]

        draft = await runtime.blog_service.get_blog(blog.id)
        assert draft.status == "draft"
        assert draft.published_at is None

        early = await runtime.automation_service.process_due(
            now=future - timedelta(seconds=1)
        )
        assert early.published == 0
        assert early.blogs_published == 0
        assert (await runtime.blog_service.get_blog(blog.id)).status == "draft"

        due = await runtime.automation_service.process_due(
            now=future + timedelta(seconds=1)
        )
        assert due.blogs_published == 1
        assert due.published == 1
        assert due.blog_ids == [blog.id]
        schedule = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert schedule is not None
        assert schedule.status == "published"
        assert schedule.attempts == 1
        assert schedule.last_error == ""
        assert schedule.published_at is not None
        assert schedule.published_url.startswith("https://mock.fillip.local/blog/")

        published = await runtime.blog_service.get_blog(blog.id)
        assert published.status == "published"
        assert published.published_at is not None
        assert published.url == schedule.published_url

        again = await runtime.automation_service.process_due(
            now=future + timedelta(hours=1)
        )
        assert again.blogs_published == 0
        still = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert still is not None and still.attempts == 1

    asyncio.run(scenario())


def test_failing_other_scheduler_stages_do_not_block_due_blog(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        blog_id, schedule_id = await _scheduled_draft(
            runtime, scheduled_at=utcnow() - timedelta(seconds=5)
        )

        async def failing_posts(*args, **kwargs):
            raise RuntimeError("social store unavailable")

        async def failing_autopilot(*args, **kwargs):
            raise RuntimeError("autopilot worker failed")

        runtime.automation_service.process_due_posts = failing_posts  # type: ignore[method-assign]
        runtime.autopilot_service.process_due = failing_autopilot  # type: ignore[method-assign]

        result = await runtime.automation_service.process_due()
        assert result.blogs_published == 1
        assert result.blog_ids == [blog_id]
        assert any("social_posts stage failed" in message for message in result.messages)
        assert any("autopilot stage failed" in message for message in result.messages)
        stored = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert stored is not None
        assert stored.status == "published"
        assert stored.attempts == 1
        assert (await runtime.blog_service.get_blog(blog_id)).status == "published"

        again = await runtime.automation_service.process_due(
            now=utcnow() + timedelta(hours=1)
        )
        assert again.blogs_published == 0
        unchanged = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert unchanged is not None
        assert unchanged.status == "published"
        assert unchanged.attempts == 1

    asyncio.run(scenario())


def test_schedule_list_cancel_idempotency_and_reschedule(runtime: Runtime) -> None:
    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(_valid_blog_input())
        server = create_server(runtime=runtime)
        target = (utcnow() + timedelta(days=1)).isoformat()
        created = await server.call_tool(
            "create_blog_schedule",
            {
                "blog_id": blog.id,
                "scheduled_at": target,
                "timezone": "Asia/Kolkata",
                "idempotency_key": "schedule-key-1",
            },
        )
        data = created.structured_content
        schedule_id = data["id"]
        assert data["status"] == "scheduled"
        assert data["timezone"] == "Asia/Kolkata"

        same = await server.call_tool(
            "schedule_blog",
            {
                "blog_id": blog.id,
                "scheduled_at": target,
                "timezone": "Asia/Kolkata",
                "idempotency_key": "schedule-key-1",
            },
        )
        assert same.structured_content["id"] == schedule_id

        with pytest.raises(ToolError, match="already has active schedule"):
            await server.call_tool(
                "schedule_blog",
                {
                    "blog_id": blog.id,
                    "scheduled_at": target,
                    "timezone": "Asia/Kolkata",
                },
            )

        listed = await server.call_tool(
            "list_scheduled_blogs", {"blog_id": blog.id}
        )
        assert listed.structured_content["total"] == 1
        assert listed.structured_content["items"][0]["id"] == schedule_id

        cancelled = await server.call_tool(
            "cancel_scheduled_blog", {"schedule_id": schedule_id}
        )
        assert cancelled.structured_content["status"] == "cancelled"

        processed = await runtime.automation_service.process_due(
            now=utcnow() + timedelta(days=2)
        )
        assert processed.blogs_published == 0
        assert (await runtime.blog_service.get_blog(blog.id)).status == "draft"
        cancelled_list = await server.call_tool(
            "list_scheduled_blogs", {"status": "cancelled"}
        )
        assert cancelled_list.structured_content["total"] == 1

        rescheduled = await server.call_tool(
            "schedule_blog",
            {
                "blog_id": blog.id,
                "scheduled_at": (utcnow() + timedelta(days=3)).isoformat(),
                "timezone": "UTC",
            },
        )
        assert rescheduled.structured_content["status"] == "scheduled"
        assert rescheduled.structured_content["id"] != schedule_id

    asyncio.run(scenario())


def test_schedule_persists_across_restart_and_no_duplicate_publish(
    runtime: Runtime, fake_claude: FakeClaude
) -> None:
    async def scenario() -> None:
        blog = await runtime.blog_service.save_draft(_valid_blog_input())
        future = utcnow() + timedelta(minutes=5)
        schedule = await runtime.blog_schedule_service.schedule_blog(
            blog.id, future.isoformat(), timezone_name="UTC"
        )
        schedule_path = Path(runtime.settings.blog_schedule_store_path)
        assert schedule_path.exists()
        assert schedule_path.name == "blog_schedules.json"

        restarted = Runtime(runtime.settings, claude_factory=lambda: fake_claude)
        listed = await restarted.blog_schedule_service.list_schedules()
        assert listed.total == 1
        assert listed.items[0].id == schedule.id
        assert listed.items[0].status == "scheduled"

        result = await restarted.automation_service.process_due(
            now=future + timedelta(seconds=1)
        )
        assert result.blogs_published == 1
        published = await restarted.blog_service.get_blog(blog.id)
        assert published.status == "published"

        restarted_again = Runtime(
            runtime.settings, claude_factory=lambda: fake_claude
        )
        again = await restarted_again.automation_service.process_due(
            now=future + timedelta(hours=1)
        )
        assert again.blogs_published == 0
        stored = await restarted_again.blog_schedule_store.get_schedule(
            schedule.id
        )
        assert stored is not None
        assert stored.status == "published"
        assert stored.attempts == 1

    asyncio.run(scenario())


def test_concurrent_due_processing_publishes_blog_once(
    runtime: Runtime, fake_claude: FakeClaude
) -> None:
    async def scenario() -> None:
        blog_id, schedule_id = await _scheduled_draft(
            runtime, scheduled_at=utcnow() - timedelta(seconds=5)
        )
        other = Runtime(runtime.settings, claude_factory=lambda: fake_claude)
        calls = 0
        original = runtime.cms.publish_blog
        original_other = other.cms.publish_blog

        async def counting(blog_id_arg: str, *, published: bool = True):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return await original(blog_id_arg, published=published)

        async def counting_other(blog_id_arg: str, *, published: bool = True):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return await original_other(blog_id_arg, published=published)

        runtime.cms.publish_blog = counting  # type: ignore[method-assign]
        other.cms.publish_blog = counting_other  # type: ignore[method-assign]

        first, second = await asyncio.gather(
            runtime.blog_schedule_service.process_due(),
            other.blog_schedule_service.process_due(),
        )
        assert first.published + second.published == 1
        assert calls == 1
        stored = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert stored is not None
        assert stored.status == "published"
        assert stored.attempts == 1
        assert (await runtime.blog_service.get_blog(blog_id)).status == "published"

    asyncio.run(scenario())


def test_temporary_cms_errors_retry_with_bounded_backoff(runtime: Runtime) -> None:
    async def scenario() -> None:
        runtime.settings.blog_schedule_retry_base_seconds = 5
        runtime.settings.blog_schedule_retry_max_seconds = 8
        runtime.settings.automation_max_attempts = 3
        now = utcnow()
        blog_id, schedule_id = await _scheduled_draft(
            runtime, scheduled_at=now - timedelta(seconds=1)
        )
        calls = 0
        original = runtime.cms.publish_blog

        async def flaky(blog_id_arg: str, *, published: bool = True):
            nonlocal calls
            calls += 1
            if calls < 3:
                raise CMSRequestError("temporary CMS outage")
            return await original(blog_id_arg, published=published)

        runtime.cms.publish_blog = flaky  # type: ignore[method-assign]

        first = await runtime.blog_schedule_service.process_due(now=now)
        assert first.retried == 1
        assert first.published == 0
        assert first.failed == 0
        stored1 = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert stored1 is not None
        assert stored1.status == "scheduled"
        assert stored1.attempts == 1
        assert "temporary CMS outage" in stored1.last_error
        assert stored1.next_attempt_at == now + timedelta(seconds=5)

        early = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(seconds=4)
        )
        assert early.retried == 0 and early.published == 0
        assert calls == 1

        second = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(seconds=5)
        )
        assert second.retried == 1
        assert calls == 2
        stored2 = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert stored2 is not None
        assert stored2.attempts == 2
        assert stored2.status == "scheduled"
        # 5 * 2^(2-1) = 10, capped by max 8.
        assert stored2.next_attempt_at == now + timedelta(seconds=5 + 8)

        third = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(seconds=13)
        )
        assert third.published == 1
        assert third.retried == 0
        assert calls == 3
        stored3 = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert stored3 is not None
        assert stored3.status == "published"
        assert stored3.attempts == 3
        assert stored3.last_error == ""
        assert stored3.published_at is not None
        assert (await runtime.blog_service.get_blog(blog_id)).status == "published"

    asyncio.run(scenario())


def test_temporary_error_stops_at_max_attempts(runtime: Runtime) -> None:
    async def scenario() -> None:
        runtime.settings.blog_schedule_retry_base_seconds = 0
        runtime.settings.blog_schedule_retry_max_seconds = 1
        runtime.settings.automation_max_attempts = 2
        now = utcnow()
        blog_id, schedule_id = await _scheduled_draft(
            runtime, scheduled_at=now - timedelta(seconds=1)
        )
        calls = 0

        async def always_down(blog_id_arg: str, *, published: bool = True):
            nonlocal calls
            calls += 1
            raise CMSRequestError("CMS still unavailable")

        runtime.cms.publish_blog = always_down  # type: ignore[method-assign]

        first = await runtime.blog_schedule_service.process_due(now=now)
        assert first.retried == 1 and first.failed == 0
        second = await runtime.blog_schedule_service.process_due(now=now)
        assert second.failed == 1 and second.retried == 0
        assert calls == 2
        stored = await runtime.blog_schedule_store.get_schedule(schedule_id)
        assert stored is not None
        assert stored.status == "failed"
        assert stored.attempts == 2
        assert "CMS still unavailable" in stored.last_error
        assert stored.next_attempt_at is None

        later = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(hours=1)
        )
        assert later.failed == 0 and later.published == 0
        assert calls == 2
        assert (await runtime.blog_service.get_blog(blog_id)).status == "draft"

    asyncio.run(scenario())


def test_permanent_validation_and_auth_errors_do_not_retry(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        bad = await runtime.blog_service.save_draft(
            BlogInput(title="Short Draft", body_markdown="# Short\n\nToo short.")
        )
        now = utcnow()
        bad_schedule = await runtime.blog_schedule_service.schedule_blog(
            bad.id, now - timedelta(seconds=1), timezone_name="UTC"
        )
        result = await runtime.blog_schedule_service.process_due(now=now)
        assert result.failed == 1
        assert result.retried == 0
        stored_bad = await runtime.blog_schedule_store.get_schedule(
            bad_schedule.id
        )
        assert stored_bad is not None
        assert stored_bad.status == "failed"
        assert stored_bad.attempts == 1
        assert "Publishing blocked by validation" in stored_bad.last_error
        assert stored_bad.next_attempt_at is None

        again = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(hours=1)
        )
        assert again.failed == 0
        unchanged = await runtime.blog_schedule_store.get_schedule(
            bad_schedule.id
        )
        assert unchanged is not None and unchanged.attempts == 1
        assert (await runtime.blog_service.get_blog(bad.id)).status == "draft"

        good = await runtime.blog_service.save_draft(_valid_blog_input())
        good_schedule = await runtime.blog_schedule_service.schedule_blog(
            good.id, now - timedelta(seconds=1), timezone_name="UTC"
        )
        calls = 0

        async def denied(blog_id_arg: str, *, published: bool = True):
            nonlocal calls
            calls += 1
            raise CMSAuthError("CMS authentication failed")

        runtime.cms.publish_blog = denied  # type: ignore[method-assign]

        auth_result = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(hours=2)
        )
        assert auth_result.failed == 1
        assert auth_result.retried == 0
        assert calls == 1
        stored_good = await runtime.blog_schedule_store.get_schedule(
            good_schedule.id
        )
        assert stored_good is not None
        assert stored_good.status == "failed"
        assert stored_good.attempts == 1
        assert "authentication failed" in stored_good.last_error
        assert stored_good.next_attempt_at is None

        final = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(hours=3)
        )
        assert final.failed == 0
        assert calls == 1
        assert (await runtime.blog_service.get_blog(good.id)).status == "draft"

    asyncio.run(scenario())


def test_stale_publishing_recovery_checks_cms_without_duplicate_publish(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        now = utcnow()
        interrupted = await runtime.blog_service.save_draft(
            _valid_blog_input("Interrupted Publishing Guide")
        )
        interrupted_schedule = await runtime.blog_schedule_service.schedule_blog(
            interrupted.id, now - timedelta(seconds=1), timezone_name="UTC"
        )
        claimed = await runtime.blog_schedule_store.claim_due_schedule(
            interrupted_schedule.id, now=now
        )
        assert claimed is not None
        assert claimed.status == "publishing"

        already = await runtime.blog_service.save_draft(
            _valid_blog_input("Published Before Crash Guide")
        )
        already_schedule = await runtime.blog_schedule_service.schedule_blog(
            already.id, now - timedelta(seconds=1), timezone_name="UTC"
        )
        claimed_already = await runtime.blog_schedule_store.claim_due_schedule(
            already_schedule.id, now=now
        )
        assert claimed_already is not None
        # Simulate a crash after the CMS publish succeeded but before the
        # schedule record was updated.
        await runtime.blog_service.publish_blog(already.id)

        calls = 0
        original = runtime.cms.publish_blog

        async def counting(blog_id_arg: str, *, published: bool = True):
            nonlocal calls
            calls += 1
            return await original(blog_id_arg, published=published)

        runtime.cms.publish_blog = counting  # type: ignore[method-assign]

        result = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(seconds=901)
        )
        assert calls == 0
        assert result.failed == 1
        assert result.published == 0
        assert (await runtime.blog_service.get_blog(interrupted.id)).status == "draft"
        recovered_failed = await runtime.blog_schedule_store.get_schedule(
            interrupted_schedule.id
        )
        assert recovered_failed is not None
        assert recovered_failed.status == "failed"
        assert recovered_failed.attempts == 1
        assert "interrupted" in recovered_failed.last_error.lower()

        recovered_published = await runtime.blog_schedule_store.get_schedule(
            already_schedule.id
        )
        assert recovered_published is not None
        assert recovered_published.status == "published"
        assert recovered_published.published_at is not None
        assert (await runtime.blog_service.get_blog(already.id)).status == "published"

        again = await runtime.blog_schedule_service.process_due(
            now=now + timedelta(seconds=1000)
        )
        assert again.published == 0
        assert again.failed == 0
        assert calls == 0

    asyncio.run(scenario())


def test_timezone_defaults_to_asia_kolkata_and_handles_overrides(
    runtime: Runtime,
) -> None:
    async def scenario() -> None:
        assert runtime.settings.scheduler_timezone == "Asia/Kolkata"
        blog1 = await runtime.blog_service.save_draft(
            _valid_blog_input("Timezone Default Guide")
        )
        default_schedule = await runtime.blog_schedule_service.schedule_blog(
            blog1.id, "2030-01-01T10:00:00"
        )
        assert default_schedule.timezone == "Asia/Kolkata"
        assert default_schedule.scheduled_at == datetime(
            2030, 1, 1, 4, 30, tzinfo=timezone.utc
        )

        before = await runtime.blog_schedule_service.process_due(
            now=datetime(2030, 1, 1, 4, 29, tzinfo=timezone.utc)
        )
        assert before.published == 0
        at_due = await runtime.blog_schedule_service.process_due(
            now=datetime(2030, 1, 1, 4, 30, tzinfo=timezone.utc)
        )
        assert at_due.published == 1
        assert (await runtime.blog_service.get_blog(blog1.id)).status == "published"

        blog2 = await runtime.blog_service.save_draft(
            _valid_blog_input("UTC Override Guide")
        )
        utc_schedule = await runtime.blog_schedule_service.schedule_blog(
            blog2.id, "2030-01-02T10:00:00", timezone_name="UTC"
        )
        assert utc_schedule.timezone == "UTC"
        assert utc_schedule.scheduled_at == datetime(
            2030, 1, 2, 10, 0, tzinfo=timezone.utc
        )

        blog3 = await runtime.blog_service.save_draft(
            _valid_blog_input("Aware Offset Guide")
        )
        aware_schedule = await runtime.blog_schedule_service.schedule_blog(
            blog3.id,
            "2030-01-03T10:00:00+05:30",
            timezone_name="UTC",
        )
        assert aware_schedule.scheduled_at == datetime(
            2030, 1, 3, 4, 30, tzinfo=timezone.utc
        )

        blog4 = await runtime.blog_service.save_draft(
            _valid_blog_input("Invalid Timezone Guide")
        )
        with pytest.raises(ContentValidationError, match="Unknown timezone"):
            await runtime.blog_schedule_service.schedule_blog(
                blog4.id,
                "2030-01-04T10:00:00",
                timezone_name="Not/AZone",
            )

    asyncio.run(scenario())


def test_standalone_scheduler_worker_publishes_due_blog(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    settings = Settings(
        anthropic_api_key="test-key",
        mock_cms_path=str(data_dir / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        social_store_path=str(data_dir / "social.json"),
        social_token_key="test-key",
        log_level="WARNING",
        _env_file=None,
    )

    async def prepare() -> tuple[str, str]:
        rt = Runtime(settings, claude_factory=lambda: FakeClaude())
        blog = await rt.blog_service.save_draft(_valid_blog_input())
        schedule = await rt.blog_schedule_service.schedule_blog(
            blog.id, utcnow() - timedelta(seconds=2), timezone_name="UTC"
        )
        return blog.id, schedule.id

    blog_id, schedule_id = asyncio.run(prepare())
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        not in {
            "AUTOMATION_POLL_SECONDS",
            "APP_ENV",
            "AI_PROVIDER",
            "ANTHROPIC_API_KEY",
            "CMS_MODE",
            "SOCIAL_MODE",
            "SOCIAL_TOKEN_KEY",
            "MOCK_CMS_PATH",
            "SOCIAL_STORE_PATH",
            "BLOG_IMPORT_DIR",
            "BLOG_IMPORT_STORE_PATH",
            "BLOG_SCHEDULE_STORE_PATH",
            "BLOG_SCHEDULE_RETRY_BASE_SECONDS",
            "BLOG_SCHEDULE_RETRY_MAX_SECONDS",
            "AUTOMATION_MAX_ATTEMPTS",
            "SCHEDULER_TIMEZONE",
            "FILLIP_CMS_BASE_URL",
            "FILLIP_CMS_API_KEY",
        }
    }
    env.update(
        {
            "FILLIP_HOME": str(tmp_path),
            "AUTOMATION_POLL_SECONDS": "1",
            "CMS_MODE": "mock",
            "SOCIAL_MODE": "mock",
            "SOCIAL_TOKEN_KEY": "test-key",
            "ANTHROPIC_API_KEY": "test-key",
            "LOG_LEVEL": "WARNING",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, str(REPO_ROOT / "scripts" / "run_scheduler.py")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    published = False
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                store = json.loads(
                    (data_dir / "mock_cms.json").read_text(encoding="utf-8")
                )
                record = store["blogs"].get(blog_id)
                if record and record.get("status") == "published":
                    published = True
                    break
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(0.2)
        assert published, (
            f"scheduler did not publish due blog; returncode={proc.poll()}"
        )
        stored = json.loads(
            (data_dir / "blog_schedules.json").read_text(encoding="utf-8")
        )
        assert stored["schedules"][schedule_id]["status"] == "published"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
