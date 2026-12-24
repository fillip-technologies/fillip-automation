"""Dashboard REST API tests (mock CMS + mock social + fake AI, no network)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from conftest import FakeClaude, article_body
from dashboard.backend.api.server import create_app
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.schemas.social import SocialPost


@pytest.fixture
def runtime(tmp_path) -> Runtime:
    settings = Settings(
        ai_provider="claude",
        anthropic_api_key="test-ai-key-not-real",
        anthropic_model="claude-test",
        cms_mode="mock",
        social_mode="mock",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        mock_cms_base_url="https://mock.fillip.local",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-social-token-key",
        blog_import_store_path=str(tmp_path / "imports.json"),
        blog_schedule_store_path=str(tmp_path / "schedules.json"),
        blog_import_dir=str(tmp_path / "blogs"),
        scheduler_timezone="UTC",
        automation_poll_seconds=0,
        log_level="WARNING",
        _env_file=None,
    )
    (tmp_path / "blogs").mkdir()
    return Runtime(settings, claude_factory=lambda: FakeClaude())


@pytest.fixture
def client(runtime, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    app = create_app(runtime=runtime)
    with TestClient(app) as test_client:
        # Login as administrator to authenticate the test client
        login_response = test_client.post(
            "/api/auth/login",
            json={"identifier": "admin", "password": "test-admin-token-value-123"}
        )
        # Cookie is set automatically by TestClient for subsequent requests
        if login_response.status_code != 200:
            # If login fails, still yield the client (tests may handle auth differently)
            pass
        yield test_client


def _future_iso(minutes: int = 60) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _publishable_blog_payload(title: str, category: str = "Guides") -> dict:
    """A blog draft that passes the deterministic pre-publish validation."""
    return {
        "title": title,
        "body_markdown": "# " + title + "\n\n" + article_body(),
        "category": category,
        "excerpt": "A short, clear summary for the publishable draft.",
        "focus_keyword": "ai automation for small business",
        "meta_title": title,
        "meta_description": (
            "A practical guide to AI automation for small business with clear steps."
        ),
        "tags": ["AI automation", "small business"],
    }


def _create_publishable_blog(client, title: str, category: str = "Guides") -> dict:
    created = client.post(
        "/api/blogs", json=_publishable_blog_payload(title, category)
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_health_and_validation_error_shape(client) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "dashboard"}

    bad = client.post("/api/blogs/generate", json={"topic": ""})
    assert bad.status_code == 422
    body = bad.json()
    assert body["success"] is False
    assert body["error"]["code"] == "request_validation_error"
    assert body["detail"]

    # With no ADMIN_TOKEN the dashboard runs without token protection
    # (local development), so a missing blog is a plain not-found error.
    missing = client.get("/api/blogs/does-not-exist")
    assert missing.status_code == 404
    body = missing.json()
    assert body["success"] is False
    assert body["error"]["code"] == "not_found"


def test_blog_lifecycle_search_and_publish(client) -> None:
    created = client.post(
        "/api/blogs",
        json=_publishable_blog_payload("First Dashboard Post", "Guides"),
    )
    assert created.status_code == 201, created.text
    blog = created.json()
    assert blog["status"] == "draft"
    assert blog["slug"] == "first-dashboard-post"

    second = client.post(
        "/api/blogs",
        json={"title": "Second Post", "body_markdown": article_body(), "category": "News"},
    ).json()

    listing = client.get("/api/blogs").json()
    assert listing["total"] == 2

    search = client.get("/api/blogs", params={"q": "dashboard"}).json()
    assert search["total"] == 1
    assert search["items"][0]["id"] == blog["id"]
    search_cat = client.get("/api/blogs", params={"category": "News"}).json()
    assert search_cat["total"] == 1
    assert search_cat["items"][0]["id"] == second["id"]

    full = client.get(f"/api/blogs/{blog['id']}")
    assert full.status_code == 200
    assert "First Dashboard Post" in full.json()["body_markdown"]
    assert "AI automation" in full.json()["body_markdown"]

    patched = client.patch(
        f"/api/blogs/{blog['id']}",
        json={"title": "Updated Post", "meta_description": "Meta", "tags": ["a", "b"]},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Updated Post"

    published = client.post(f"/api/blogs/{blog['id']}/publish", json={"published": True})
    assert published.status_code == 200, published.text
    data = published.json()
    assert data["status"] == "published"
    assert data["simulated"] is True

    unpublished = client.post(f"/api/blogs/{blog['id']}/publish", json={"published": False})
    assert unpublished.json()["status"] == "unpublished"

    refused = client.delete(f"/api/blogs/{blog['id']}")
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "validation_error"

    deleted = client.delete(f"/api/blogs/{blog['id']}", params={"confirm": "true"})
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get("/api/blogs").json()["total"] == 1


def test_generate_outline_and_image_requires_configuration(client) -> None:
    outline = client.post(
        "/api/blogs/outline",
        json={
            "topic": "AI automation for small business",
            "primary_keyword": "ai automation for small business",
            "category": "AI Automation",
            "target_word_count": 800,
        },
    )
    assert outline.status_code == 200, outline.text
    assert outline.json()["title"]

    generated = client.post(
        "/api/blogs/generate",
        json={
            "topic": "AI automation for small business",
            "description": "A practical brief focused on time savings.",
            "audience": "small business owners",
            "tone": "practical",
            "category": "AI Automation",
            "target_word_count": 800,
            "generate_image": False,
        },
    )
    assert generated.status_code == 200, generated.text
    body = generated.json()
    # Generation must always produce a draft, never auto-publish.
    assert body["mode"] == "draft"
    assert body["blog"]["status"] == "draft"
    blog_id = body["blog"]["id"]

    image = client.post(f"/api/blogs/{blog_id}/image", json={})
    assert image.status_code == 503
    err = image.json()
    assert err["success"] is False
    assert err["error"]["code"] == "configuration_required"

    # The draft was created exactly once.
    assert client.get("/api/blogs").json()["total"] == 1


def test_blog_import_upload_preview_and_duplicates(client) -> None:
    md = (
        "---\n"
        "title: Uploaded Guide\n"
        "category: Guides\n"
        "tags: [one, two]\n"
        "---\n\n"
        "# Uploaded Guide\n\n"
        "This is the body of the uploaded guide.\n"
    )
    files = [("files", ("uploaded.md", BytesIO(md.encode("utf-8")), "text/markdown"))]

    preview = client.post("/api/blogs/import/preview", files=files)
    assert preview.status_code == 200, preview.text
    item = preview.json()["items"][0]
    assert item["valid"] is True
    assert item["title"] == "Uploaded Guide"
    assert item["duplicate"] is False
    assert client.get("/api/blogs").json()["total"] == 0  # preview saves nothing

    files = [("files", ("uploaded.md", BytesIO(md.encode("utf-8")), "text/markdown"))]
    imported = client.post("/api/blogs/import/upload", files=files)
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert result["imported"] == 1
    assert result["results"][0]["status"] == "imported"
    assert result["results"][0]["slug"]

    files = [
        ("files", ("uploaded.md", BytesIO(md.encode("utf-8")), "text/markdown")),
        ("files", ("bad.pdf", BytesIO(b"%PDF-1.4"), "application/pdf")),
        ("files", ("empty.txt", BytesIO(b""), "text/plain")),
    ]
    again = client.post("/api/blogs/import/upload", files=files)
    assert again.status_code == 200, again.text
    data = again.json()
    assert data["imported"] == 0
    assert data["skipped"] == 1
    assert data["failed"] == 2
    assert data["results"][0]["status"] == "skipped"
    assert data["results"][2]["status"] == "failed"

    # Duplicate preview is flagged after import.
    previewable = [("files", ("uploaded.md", BytesIO(md.encode("utf-8")), "text/markdown"))]
    dup = client.post("/api/blogs/import/preview", files=previewable).json()["items"][0]
    assert dup["duplicate"] is True

    # Server-side file listing + import.
    (client.app.state.runtime.settings.blog_import_dir and __import__("pathlib").Path(client.app.state.runtime.settings.blog_import_dir) / "server.txt").write_text(
        "Title: Server File\n\nBody from the server directory.", encoding="utf-8"
    )
    listing = client.get("/api/blogs/import/files").json()
    assert listing["total"] == 1
    assert listing["details"][0]["filename"] == "server.txt"
    server_import = client.post("/api/blogs/import", json={"files": ["server.txt"]})
    assert server_import.status_code == 200, server_import.text
    assert server_import.json()["imported"] == 1
    # The server-side import was saved as a draft.
    drafts = client.get("/api/blogs", params={"status": "draft"}).json()
    assert drafts["total"] == 2


def test_blog_schedule_reschedule_cancel_and_retry(client, runtime) -> None:
    blog = _create_publishable_blog(client, "Scheduled Post")

    scheduled = client.post(
        "/api/blogs/schedule",
        json={
            "blog_id": blog["id"],
            "scheduled_at": _future_iso(120),
            "timezone": "UTC",
        },
    )
    assert scheduled.status_code == 200, scheduled.text
    schedule = scheduled.json()
    assert schedule["status"] == "scheduled"

    listing = client.get("/api/blogs/schedule").json()
    assert listing["total"] == 1

    rescheduled = client.post(
        f"/api/blogs/schedule/{schedule['id']}/reschedule",
        json={"scheduled_at": _future_iso(240), "timezone": "UTC"},
    )
    assert rescheduled.status_code == 200, rescheduled.text
    assert rescheduled.json()["status"] == "scheduled"

    # Retrying a non-failed schedule is a validation error, not a crash.
    retry_invalid = client.post(f"/api/blogs/schedule/{schedule['id']}/retry", json={})
    assert retry_invalid.status_code == 422

    cancelled = client.post(f"/api/blogs/schedule/{schedule['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # Simulate a failed schedule and retry it.
    failed = schedule.copy()
    failed.update(
        {"id": "bs_failed_test", "status": "failed", "last_error": "temporary error"}
    )
    from fillip_content.schemas.blog_schedule import BlogSchedule

    failed_schedule = BlogSchedule.model_validate(failed)

    async def _make_failed() -> BlogSchedule:
        return await runtime.blog_schedule_store.save_schedule(failed_schedule)

    saved = asyncio.run(_make_failed())
    retried = client.post(
        f"/api/blogs/schedule/{saved.id}/retry", json={"run_now": True}
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "published"
    assert client.get(f"/api/blogs/{blog['id']}").json()["status"] == "published"


def test_social_accounts_generate_preview_publish_and_history(client, runtime) -> None:
    caps = client.get("/api/social/capabilities").json()
    assert caps["total"] == 5
    status = client.get("/api/social/status").json()
    assert status["mode"] == "mock"
    diagnostic = client.get("/api/social/diagnostic").json()
    assert diagnostic["social_mode"] == "mock"

    started = client.post("/api/social/connect/linkedin", json={"account_type": "person"})
    assert started.status_code == 200, started.text
    start = started.json()
    assert start["authorization_url"]
    assert start["state"]

    completed = client.post(
        "/api/social/complete/linkedin",
        json={"code": "mock-code", "state": start["state"], "external_id": "ext-1"},
    )
    assert completed.status_code == 200, completed.text
    account = completed.json()
    assert account["connected"] is True

    accounts = client.get("/api/social/accounts").json()
    assert accounts["total"] == 1
    assert accounts["mode"] == "mock"

    generated = client.post(
        "/api/social/generate",
        json={
            "platform": "linkedin",
            "topic": "AI automation for small business",
            "account_id": account["id"],
        },
    )
    assert generated.status_code == 200, generated.text
    draft = generated.json()
    assert draft["platform"] == "linkedin"
    assert draft["caption"]

    preview = client.post("/api/social/preview", json={"draft": draft})
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True

    publish_res = client.post(
        f"/api/social/{account['id']}/publish",
        json={"draft": draft, "idempotency_key": "key-1"},
    )
    assert publish_res.status_code == 200, publish_res.text
    published = publish_res.json()
    assert published["post"]["status"] == "published"
    assert published["post"]["simulated"] is True

    # Duplicate submission with the same idempotency key returns the same post.
    dup_res = client.post(
        f"/api/social/{account['id']}/publish",
        json={"draft": draft, "idempotency_key": "key-1"},
    )
    assert dup_res.status_code == 200
    assert dup_res.json()["post"]["id"] == published["post"]["id"]
    assert dup_res.json()["duplicate"] is True

    # Schedule a future post, reschedule it, then cancel it.
    scheduled_draft = {**draft, "scheduled_at": _future_iso(180)}
    scheduled_res = client.post(
        f"/api/social/{account['id']}/publish",
        json={"draft": scheduled_draft, "idempotency_key": "key-2"},
    )
    assert scheduled_res.status_code == 200, scheduled_res.text
    scheduled_post = scheduled_res.json()["post"]
    assert scheduled_post["status"] == "scheduled"

    rescheduled = client.post(
        f"/api/scheduled-posts/{scheduled_post['id']}/reschedule",
        json={"scheduled_at": _future_iso(300), "timezone": "UTC"},
    )
    assert rescheduled.status_code == 200, rescheduled.text
    assert rescheduled.json()["status"] == "scheduled"

    scheduled_list = client.get("/api/scheduled-posts", params={"status": "scheduled"}).json()
    assert any(p["id"] == scheduled_post["id"] for p in scheduled_list["items"])

    cancelled = client.post(f"/api/social/posts/{scheduled_post['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    history = client.get("/api/social/posts").json()
    assert history["total"] == 2
    failures = client.get("/api/social/failures").json()
    assert failures["total"] == 0

    # Simulate a failed post directly in the store and retry it via API.
    failed_post = SocialPost(
        id="sp_failed_test",
        platform="linkedin",
        account_id=account["id"],
        status="failed",
        caption="Retry me",
        error="temporary",
        attempts=1,
    )

    async def _save_failed() -> None:
        await runtime.social_service.store.save_post(failed_post)

    asyncio.run(_save_failed())
    failures = client.get("/api/social/posts", params={"status": "failed"}).json()
    assert failures["total"] == 1
    retried = client.post("/api/social/posts/sp_failed_test/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "published"

    disconnected = client.post(f"/api/social/disconnect/{account['id']}")
    assert disconnected.status_code == 200
    assert client.get("/api/social/accounts").json()["total"] == 0


def test_scheduler_calendar_blog_and_social(client) -> None:
    blog = _create_publishable_blog(client, "Calendar Blog")
    client.post(
        "/api/blogs/schedule",
        json={"blog_id": blog["id"], "scheduled_at": _future_iso(90), "timezone": "UTC"},
    )
    start = client.post("/api/social/connect/x", json={"account_type": "person"}).json()
    account = client.post(
        "/api/social/complete/x",
        json={"code": "mock", "state": start["state"], "external_id": "x1"},
    ).json()
    draft = {
        "platform": "x",
        "account_id": account["id"],
        "caption": "Scheduled X post",
        "hashtags": ["ai"],
        "scheduled_at": _future_iso(30),
    }
    res = client.post(
        f"/api/social/{account['id']}/publish",
        json={"draft": draft, "idempotency_key": "x-1"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["post"]["status"] == "scheduled"

    calendar = client.get("/api/scheduled-posts/calendar").json()
    kinds = {item["kind"] for item in calendar["items"]}
    assert kinds == {"blog", "social"}
    assert calendar["total"] == 2

    process = client.post("/api/scheduled-posts/process-due", json={"limit": 10})
    assert process.status_code == 200, process.text
    # Neither item is due yet, so nothing should publish.
    assert process.json()["published"] == 0
    assert process.json()["blogs_published"] == 0


def test_analytics_overview_uses_real_counts(client) -> None:
    client.post(
        "/api/blogs",
        json={"title": "Draft One", "body_markdown": article_body(), "category": "Guides"},
    )
    published = _create_publishable_blog(client, "Published One", "Guides")
    pub_res = client.post(f"/api/blogs/{published['id']}/publish", json={"published": True})
    assert pub_res.status_code == 200, pub_res.text

    overview_res = client.get("/api/analytics/overview")
    assert overview_res.status_code == 200, overview_res.text
    overview = overview_res.json()
    assert overview["blogs"]["total"] == 2
    assert overview["blogs"]["published"] == 1
    assert overview["blogs"]["draft"] == 1
    assert overview["blogs"]["categories"] == [{"category": "Guides", "count": 2}]
    assert overview["social"]["accounts_total"] == 0
    assert overview["modes"]["cms"] == "mock"
    trends = overview["trends"]
    assert len(trends["published_by_day"]) == 14
    assert len(trends["upcoming_by_day"]) == 14
    assert trends["published_by_day"][-1]["blogs"] == 1
    assert "no values are invented" in trends["basis"].lower()
    assert len(overview["recent_activity"]) >= 2

    # Unknown post metrics produce a safe 404, not fabricated data.
    missing = client.post("/api/analytics/post/nope")
    assert missing.status_code == 404


def test_settings_overview_never_leaks_secrets(client, monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", "super-secret-admin-token-value")
    headers = {"X-Admin-Token": "super-secret-admin-token-value"}
    # Without the header the protected endpoint is rejected.
    assert client.get("/api/settings").status_code == 401
    # Health stays public.
    assert client.get("/api/health").status_code == 200
    res = client.get("/api/settings", headers=headers)
    assert res.status_code == 200, res.text
    text = res.text
    assert "test-ai-key-not-real" not in text
    assert "test-social-token-key" not in text
    assert "super-secret-admin-token-value" not in text
    data = res.json()
    assert data["ai_provider"] == "claude"
    assert data["ai_configured"] is True
    assert data["cms_mode"] == "mock"
    assert data["social_mode"] == "mock"
    assert data["image_configured"] is False
    assert data["scheduler_timezone"] == "UTC"
    assert isinstance(data["startup_warnings"], list)
    assert data["social"]["token_key_configured"] is True
    assert any(item["name"] == "ANTHROPIC_API_KEY" for item in data["advanced"]["env_reference"])
    assert "value" not in next(
        item for item in data["advanced"]["env_reference"] if item["secret"]
    )

    for suffix in ("/ai", "/cms", "/social", "/integrations"):
        sub = client.get(f"/api/settings{suffix}", headers=headers)
        assert sub.status_code == 200
        assert "test-ai-key-not-real" not in sub.text
        assert "test-social-token-key" not in sub.text


def test_automations_lifecycle(client) -> None:
    start = client.post("/api/social/connect/facebook", json={"account_type": "page"}).json()
    account = client.post(
        "/api/social/complete/facebook",
        json={"code": "mock", "state": start["state"], "external_id": "fb1"},
    ).json()
    blog = _create_publishable_blog(client, "Automation Blog")
    pub_res = client.post(f"/api/blogs/{blog['id']}/publish", json={"published": True})
    assert pub_res.status_code == 200, pub_res.text

    created = client.post(
        "/api/automations",
        json={
            "name": "New blog to Facebook",
            "mode": "manual",
            "blog_id": blog["id"],
            "targets": [{"platform": "facebook", "account_id": account["id"]}],
        },
    )
    assert created.status_code == 200, created.text
    automation = created.json()
    assert automation["id"].startswith("au_")

    run = client.post(f"/api/automations/{automation['id']}/run")
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "completed"
    assert run.json()["results"][0]["status"] == "published"

    runs = client.get("/api/automations/runs", params={"automation_id": automation["id"]}).json()
    assert runs["total"] == 1

    updated = client.put(
        f"/api/automations/{automation['id']}",
        json={
            "id": automation["id"],
            "name": "Renamed rule",
            "enabled": False,
            "mode": "manual",
            "blog_id": blog["id"],
            "targets": [{"platform": "facebook", "account_id": account["id"]}],
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Renamed rule"
    assert updated.json()["enabled"] is False

    enabled = client.post(
        f"/api/automations/{automation['id']}/enable", json={"enabled": True}
    )
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True

    deleted = client.delete(f"/api/automations/{automation['id']}")
    assert deleted.status_code == 200
    assert client.get("/api/automations").json()["total"] == 0


def test_seo_endpoints_use_request_models(client) -> None:
    keywords = client.post(
        "/api/seo/keywords",
        json={"topic": "AI automation for small business", "language": "en"},
    )
    assert keywords.status_code == 200, keywords.text
    assert keywords.json()["primary_keyword"]

    audit = client.post(
        "/api/seo/audit",
        json={
            "title": "A Short Title",
            "body_markdown": "Some thin content.",
            "focus_keyword": "ai automation",
            "category": "Guides",
            "excerpt": "Excerpt",
        },
    )
    assert audit.status_code == 200, audit.text
    assert "score" in audit.json()
    assert client.get("/api/seo").status_code == 200
