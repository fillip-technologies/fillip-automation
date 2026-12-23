"""AI SEO Optimizer tests (mock CMS, fake AI, no network)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import FakeClaude, article_body, default_responses
from dashboard.backend.api.server import create_app
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import ContentValidationError
from fillip_content.schemas.blog import BlogInput, BlogPatch
from fillip_content.schemas.seo_optimizer import SeoOptimizationDraft

TITLE = "AI Automation for Small Business: A Practical Guide"
KEYWORD = "ai automation for small business"


def _settings(tmp_path, **overrides: Any) -> Settings:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    values: dict[str, Any] = dict(
        ai_provider="claude",
        anthropic_api_key="test-ai-key-not-real",
        anthropic_model="claude-test",
        cms_mode="mock",
        social_mode="mock",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-social-token-key",
        settings_store_path=str(tmp_path / "settings.json"),
        seo_optimizer_store_path=str(tmp_path / "seo_optimizer.json"),
        autopilot_store_path=str(tmp_path / "autopilot.json"),
        blog_import_store_path=str(tmp_path / "imports.json"),
        blog_schedule_store_path=str(tmp_path / "schedules.json"),
        blog_import_dir=str(tmp_path / "blogs"),
        scheduler_timezone="UTC",
        automation_poll_seconds=0,
        log_level="WARNING",
        _env_file=None,
    )
    values.update(overrides)
    return Settings(**values)


def _runtime(tmp_path, fake: FakeClaude | None = None, **overrides: Any) -> Runtime:
    provider = fake or FakeClaude()
    return Runtime(_settings(tmp_path, **overrides), claude_factory=lambda: provider)


def _blog_payload(title: str = TITLE) -> dict[str, Any]:
    return {
        "title": title,
        "body_markdown": f"# {title}\n\n" + article_body(),
        "category": "Guides",
        "excerpt": "A short practical summary of AI automation for small business.",
        "focus_keyword": KEYWORD,
    }


async def _create_blog(runtime: Runtime, title: str = TITLE) -> Any:
    return await runtime.blog_service.save_draft(BlogInput.model_validate(_blog_payload(title)))


def _draft_response(**overrides: Any) -> dict[str, Any]:
    responses = default_responses()
    value = dict(responses[SeoOptimizationDraft])
    value.update(overrides)
    return value


def test_audit_optimize_compare_and_save_new_draft(tmp_path) -> None:
    asyncio.run(_scenario_audit_optimize_save(tmp_path))


async def _scenario_audit_optimize_save(tmp_path) -> None:
    responses = default_responses()
    fake = FakeClaude(responses)
    runtime = _runtime(tmp_path, fake)
    blog = await _create_blog(runtime)
    related = await _create_blog(
        runtime, "AI Automation for Small Business: Implementation Checklist"
    )
    responses[SeoOptimizationDraft] = _draft_response(
        slug_suggestion="new-advisory-slug",
        internal_link_suggestions=[
            {
                "target_blog_id": related.id,
                "anchor_text": "implementation checklist",
                "reason": "Related implementation guide.",
            },
            {
                "target_blog_id": "does-not-exist",
                "anchor_text": "fabricated",
                "reason": "Should be dropped.",
            },
        ],
    )
    svc = runtime.seo_optimizer_service

    listing = await svc.list_blogs()
    assert listing.total == 2
    assert {item.id for item in listing.items} == {blog.id, related.id}
    assert listing.disclaimer

    detail = await svc.get_blog_detail(blog.id)
    assert detail.blog.id == blog.id
    assert detail.audit.checks["min_words"] is True
    assert detail.audit_basis.checks
    assert "ranking" in detail.disclaimer.lower() or "guarantee" in detail.disclaimer.lower()
    assert detail.history == []

    audit = await svc.audit_blog(blog.id)
    assert audit.blog_id == blog.id
    assert audit.audit.score == detail.audit.score
    assert audit.audit_basis.description

    record = await svc.optimize_blog(blog.id, background=False)
    assert record.status == "completed", record.error
    assert record.progress == 100
    assert record.optimized is not None
    assert record.original is not None
    assert record.original.title == blog.title
    assert record.original.body_markdown == blog.body_markdown
    assert record.optimized.meta_title
    assert record.optimized.meta_description
    assert record.optimized.slug == blog.slug
    assert record.optimized.slug_suggestion == "new-advisory-slug"
    assert record.slug_before == blog.slug
    assert record.slug_after == blog.slug
    assert record.slug_preserved is True
    assert record.url_changed is False
    assert record.original_preserved is True
    assert record.audit_before is not None
    assert record.audit_after is not None
    assert len(record.optimized.internal_link_suggestions) == 1
    link = record.optimized.internal_link_suggestions[0]
    assert link.verified is True
    assert link.target_blog_id == related.id
    assert any("Dropped 1" in note for note in record.optimized.notes)
    assert any("advisory" in note.lower() for note in record.optimized.notes)

    view = await svc.get_record_view(record.id)
    assert view.comparison is not None
    assert view.comparison.ranking_improvement_claimed is False
    assert view.comparison.slug_preserved is True
    assert view.comparison.url_changed is False
    assert view.comparison.original_preserved is True
    assert view.comparison.score_delta == (
        view.comparison.audit_after.score - view.comparison.audit_before.score
    )
    changed = {item.field: item for item in view.comparison.changes}
    assert changed["slug"].before == blog.slug
    assert changed["slug"].after == blog.slug
    assert changed["slug"].changed is False
    assert changed["meta_description"].changed is True

    saved = await svc.save_record(record.id, target="new_draft")
    assert saved.already_saved is False
    assert saved.blog is not None
    assert saved.blog.id != blog.id
    assert saved.blog.status == "draft"
    assert saved.blog.slug == f"{blog.slug}-optimized"
    assert saved.blog.meta_description == record.optimized.meta_description
    assert saved.record.status == "saved_draft"
    assert saved.record.saved_mode == "new_draft"
    assert saved.record.saved_blog_id == saved.blog.id
    assert saved.record.slug_preserved is True
    assert saved.record.url_changed is False

    original_after = await runtime.blog_service.get_blog(blog.id)
    assert original_after.title == blog.title
    assert original_after.body_markdown == blog.body_markdown
    assert original_after.meta_description == blog.meta_description
    assert original_after.slug == blog.slug
    assert original_after.url == blog.url

    again = await svc.save_record(record.id, target="new_draft")
    assert again.already_saved is True
    assert again.blog is not None
    assert again.blog.id == saved.blog.id

    history = await svc.list_records(blog_id=blog.id)
    assert len(history) == 1
    assert history[0].id == record.id


def test_update_existing_requires_confirmation_and_detects_stale_edit(tmp_path) -> None:
    asyncio.run(_scenario_update_existing(tmp_path))


async def _scenario_update_existing(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    blog = await _create_blog(runtime)
    svc = runtime.seo_optimizer_service

    record = await svc.optimize_blog(blog.id, background=False)
    assert record.status == "completed", record.error

    with pytest.raises(ContentValidationError, match="confirmation"):
        await svc.save_record(record.id, target="update_existing", confirm=False)

    await runtime.blog_service.update_blog(
        blog.id, BlogPatch(excerpt="Edited in the CMS after optimization started.")
    )
    with pytest.raises(ContentValidationError, match="changed"):
        await svc.save_record(record.id, target="update_existing", confirm=True)

    fresh = await svc.optimize_blog(blog.id, background=False)
    assert fresh.status == "completed", fresh.error
    applied = await svc.save_record(
        fresh.id, target="update_existing", confirm=True
    )
    assert applied.already_saved is False
    assert applied.blog is not None
    assert applied.blog.id == blog.id
    assert applied.blog.slug == blog.slug
    assert applied.blog.url == blog.url
    assert applied.blog.meta_title == fresh.optimized.meta_title
    assert applied.blog.meta_description == fresh.optimized.meta_description
    assert applied.record.status == "updated"
    assert applied.record.saved_mode == "update_existing"
    assert applied.record.slug_preserved is True
    assert applied.record.url_changed is False
    assert applied.record.original_preserved is True
    assert "preserved" in applied.message.lower()
    assert applied.blog.slug in applied.message
    assert applied.comparison is not None
    assert applied.comparison.ranking_improvement_claimed is False

    with pytest.raises(ContentValidationError, match="confirmation"):
        await svc.save_record(fresh.id, target="update_existing", confirm=False)
    repeated = await svc.save_record(
        fresh.id, target="update_existing", confirm=True
    )
    assert repeated.already_saved is True
    assert repeated.blog is not None
    assert repeated.blog.id == blog.id
    with pytest.raises(ContentValidationError, match="already applied"):
        await svc.save_record(fresh.id, target="new_draft")


def test_failure_retry_idempotency_and_bulk_jobs(tmp_path) -> None:
    asyncio.run(_scenario_failure_retry_bulk(tmp_path))


async def _scenario_failure_retry_bulk(tmp_path) -> None:
    class FlakyClaude(FakeClaude):
        def __init__(self) -> None:
            super().__init__()
            self.fail_once = True

        async def generate_json(self, *, prompt, system, schema, max_tokens=None):
            if schema is SeoOptimizationDraft and self.fail_once:
                self.fail_once = False
                raise RuntimeError("temporary AI outage")
            return await super().generate_json(
                prompt=prompt, system=system, schema=schema, max_tokens=max_tokens
            )

    fake = FlakyClaude()
    runtime = _runtime(tmp_path, fake)
    first = await _create_blog(runtime)
    second = await _create_blog(
        runtime, "AI Automation for Small Business: Implementation Checklist"
    )
    svc = runtime.seo_optimizer_service

    failed = await svc.optimize_blog(first.id, idempotency_key="job-1", background=False)
    assert failed.status == "failed"
    assert "temporary AI outage" in failed.error
    assert failed.attempts == 1

    retried = await svc.retry_record(failed.id, background=False)
    assert retried.status == "completed", retried.error
    assert retried.attempts == 2
    assert retried.error == ""

    same = await svc.optimize_blog(first.id, idempotency_key="job-1", background=False)
    assert same.id == failed.id
    assert same.status == "completed"

    bulk_audit = await svc.bulk_audit([first.id, second.id, "missing-id"])
    assert bulk_audit.total == 3
    assert len(bulk_audit.items) == 3
    assert any(item.error for item in bulk_audit.items if item.blog_id == "missing-id")
    assert bulk_audit.audit_basis.checks

    queued = await svc.bulk_optimize(
        [first.id, second.id], idempotency_key="batch-1"
    )
    assert queued.total == 2
    assert queued.created == 2
    assert all(item.status == "queued" for item in queued.records)
    await svc.wait_for_idle()

    completed = await svc.list_records()
    batch_records = [item for item in completed if "batch-1" in item.idempotency_key]
    assert len(batch_records) == 2
    assert all(item.status == "completed" for item in batch_records)

    duplicate_batch = await svc.bulk_optimize(
        [first.id, second.id], idempotency_key="batch-1"
    )
    assert duplicate_batch.created == 0
    assert {item.id for item in duplicate_batch.records} == {
        item.id for item in batch_records
    }


def test_retry_failed_resets_all_failed_jobs(tmp_path) -> None:
    asyncio.run(_scenario_retry_failed(tmp_path))


async def _scenario_retry_failed(tmp_path) -> None:
    class AlwaysFailThenRecover(FakeClaude):
        def __init__(self) -> None:
            super().__init__()
            self.broken = True

        async def generate_json(self, *, prompt, system, schema, max_tokens=None):
            if schema is SeoOptimizationDraft and self.broken:
                raise RuntimeError("provider unavailable")
            return await super().generate_json(
                prompt=prompt, system=system, schema=schema, max_tokens=max_tokens
            )

    fake = AlwaysFailThenRecover()
    runtime = _runtime(tmp_path, fake)
    blog = await _create_blog(runtime)
    svc = runtime.seo_optimizer_service

    failed = await svc.optimize_blog(blog.id, background=False)
    assert failed.status == "failed"

    fake.broken = False
    recovered = await svc.retry_failed(background=False)
    assert len(recovered) == 1
    assert recovered[0].status == "completed"
    assert recovered[0].id == failed.id


def test_seo_optimizer_api_end_to_end(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        created = client.post("/api/blogs", json=_blog_payload())
        assert created.status_code == 201, created.text
        blog = created.json()

        listing = client.get("/api/seo-optimizer/blogs")
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["total"] == 1
        assert body["items"][0]["id"] == blog["id"]
        assert body["disclaimer"]

        detail = client.get(f"/api/seo-optimizer/blogs/{blog['id']}")
        assert detail.status_code == 200, detail.text
        detail_body = detail.json()
        assert detail_body["blog"]["id"] == blog["id"]
        assert detail_body["audit"]["checks"]["min_words"] is True
        assert detail_body["audit_basis"]["checks"]

        audit = client.post(f"/api/seo-optimizer/blogs/{blog['id']}/audit")
        assert audit.status_code == 200, audit.text
        assert audit.json()["blog_id"] == blog["id"]

        bulk_audit = client.post(
            "/api/seo-optimizer/blogs/bulk-audit",
            json={"blog_ids": [blog["id"]]},
        )
        assert bulk_audit.status_code == 200, bulk_audit.text
        assert bulk_audit.json()["total"] == 1

        optimized = client.post(
            f"/api/seo-optimizer/blogs/{blog['id']}/optimize",
            json={"background": False},
        )
        assert optimized.status_code == 200, optimized.text
        record = optimized.json()
        assert record["status"] == "completed", record.get("error")
        assert record["slug_preserved"] is True
        assert record["url_changed"] is False

        view = client.get(f"/api/seo-optimizer/records/{record['id']}")
        assert view.status_code == 200, view.text
        comparison = view.json()["comparison"]
        assert comparison["ranking_improvement_claimed"] is False
        assert comparison["slug_preserved"] is True
        assert any(item["field"] == "slug" for item in comparison["changes"])

        unconfirmed = client.post(
            f"/api/seo-optimizer/records/{record['id']}/save",
            json={"target": "update_existing", "confirm": False},
        )
        assert unconfirmed.status_code == 422, unconfirmed.text

        saved = client.post(
            f"/api/seo-optimizer/records/{record['id']}/save",
            json={"target": "new_draft"},
        )
        assert saved.status_code == 200, saved.text
        saved_body = saved.json()
        assert saved_body["blog"]["status"] == "draft"
        assert saved_body["blog"]["slug"] == f"{blog['slug']}-optimized"
        assert saved_body["record"]["status"] == "saved_draft"

        original = client.get(f"/api/blogs/{blog['id']}")
        assert original.status_code == 200
        assert original.json()["slug"] == blog["slug"]
        assert original.json()["meta_description"] == ""

        history = client.get(
            "/api/seo-optimizer/records", params={"blog_id": blog["id"]}
        )
        assert history.status_code == 200, history.text
        assert history.json()["total"] == 1

        bulk_optimize = client.post(
            "/api/seo-optimizer/blogs/bulk-optimize",
            json={"blog_ids": [blog["id"]], "idempotency_key": "api-batch"},
        )
        assert bulk_optimize.status_code == 200, bulk_optimize.text
        bulk_body = bulk_optimize.json()
        assert bulk_body["total"] == 1
        assert bulk_body["created"] == 1
        assert bulk_body["records"][0]["status"] in ("queued", "completed", "running")

    # Original slug/URL is never changed by any SEO optimizer operation.
    assert client.get("/api/health").status_code == 200
