"""Focused regression tests for OAuth callback capture, scheduler config,
scheduled-post claims, and analytics normalization/snapshots."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from dashboard.backend.api.server import create_app
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import ConfigurationRequiredError, SocialAuthError
from fillip_content.integrations.social.base import OAuthTokens
from fillip_content.integrations.social.callback_server import CallbackServer
from fillip_content.integrations.social.store import SocialStore
from fillip_content.integrations.social.x import XClient
from fillip_content.schemas.social import (
    SocialAccount,
    SocialPost,
    SocialPostDraft,
    utcnow,
)
from fillip_content.services.analytics_service import AnalyticsService
from fillip_content.services.social_service import SocialService

REPO_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _connect_account(runtime: Runtime, platform: str = "linkedin") -> SocialAccount:
    async def _go() -> SocialAccount:
        service = runtime.social_service
        start = await service.start_connection(platform)
        return await service.complete_connection(
            platform, code="mock-code", state=start.state
        )

    return _go()


def test_callback_server_captures_code_and_persists(tmp_path) -> None:
    port = _free_port()
    redirect = f"http://127.0.0.1:{port}/callback"
    settings = Settings(
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-key",
        _env_file=None,
    )
    captured: list[tuple[str, str]] = []

    async def on_code(state: str, code: str) -> None:
        captured.append((state, code))

    async def scenario() -> None:
        server = CallbackServer(
            settings, redirect, ttl_seconds=10, on_code=on_code
        )
        await server.start()
        try:
            assert server.running is True
            async with httpx.AsyncClient() as client:
                wrong = await client.get(f"http://127.0.0.1:{port}/other")
                assert wrong.status_code == 404
                ok = await client.get(
                    redirect, params={"code": "auth-code", "state": "st-123"}
                )
                assert ok.status_code == 200
            assert captured == [("st-123", "auth-code")]
            assert server.get_captured() == {
                "state": "st-123",
                "code": "auth-code",
            }
        finally:
            await server.close()
        assert server.running is False

    asyncio.run(scenario())


def test_callback_server_rejects_non_loopback_redirect(tmp_path) -> None:
    settings = Settings(
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-key",
        _env_file=None,
    )
    server = CallbackServer(settings, "https://example.com/callback")

    async def scenario() -> None:
        with pytest.raises(ConfigurationRequiredError, match="loopback"):
            await server.start()

    asyncio.run(scenario())


def test_complete_connection_uses_captured_code_once(runtime: Runtime) -> None:
    async def scenario() -> None:
        service = runtime.social_service
        start = await service.start_connection("x")
        assert await service.store.save_state_code(start.state, "captured-code")
        account = await service.complete_connection("x", state=start.state)
        assert account.platform == "x"
        with pytest.raises(SocialAuthError, match="invalid or expired"):
            await service.complete_connection("x", state=start.state)

        start2 = await service.start_connection("x")
        with pytest.raises(SocialAuthError, match="No authorization code"):
            await service.complete_connection("x", state=start2.state)
        await service.aclose()

    asyncio.run(scenario())


def test_token_refresh_preserves_omitted_refresh_token_and_scopes(tmp_path) -> None:
    settings = Settings(
        social_mode="mock",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-key",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        _env_file=None,
    )
    store = SocialStore(settings.social_store_path, "test-key")

    class FakeClient:
        async def refresh_tokens(self, tokens: OAuthTokens) -> OAuthTokens:
            assert tokens.refresh_token == "keep-me"
            return OAuthTokens(
                access_token="fresh",
                expires_at=utcnow() + timedelta(hours=1),
            )

        async def aclose(self) -> None:
            return None

    async def scenario() -> None:
        account = SocialAccount(
            id="sa_refresh", platform="x", display_name="X", external_id="1"
        )
        expired = OAuthTokens(
            access_token="old",
            refresh_token="keep-me",
            expires_at=utcnow() - timedelta(seconds=5),
            scopes=["tweet.read"],
        )
        await store.save_account(account, expired)
        service = SocialService(
            settings, store, None, lambda: None, clients={"x": FakeClient()}  # type: ignore[arg-type]
        )
        _, refreshed, _ = await service.fresh_credentials(account.id)
        assert refreshed.access_token == "fresh"
        assert refreshed.refresh_token == "keep-me"
        assert refreshed.scopes == ["tweet.read"]
        stored_account, stored_tokens = await store.get_account(account.id)
        assert stored_tokens.refresh_token == "keep-me"
        assert stored_tokens.access_token == "fresh"
        await service.aclose()

    asyncio.run(scenario())


def test_scheduler_loads_project_env(tmp_path) -> None:
    (tmp_path / ".env").write_text(
        "AUTOMATION_POLL_SECONDS=30\nAPP_ENV=production\nANTHROPIC_API_KEY=\n",
        encoding="utf-8",
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        not in {
            "AUTOMATION_POLL_SECONDS",
            "APP_ENV",
            "AI_PROVIDER",
            "ANTHROPIC_API_KEY",
        }
    }
    env["FILLIP_HOME"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "run_scheduler.py")],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "APP_ENV=production requires ANTHROPIC_API_KEY" in combined


def test_scheduler_requires_positive_poll_interval(tmp_path) -> None:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {"AUTOMATION_POLL_SECONDS", "APP_ENV", "AI_PROVIDER"}
    }
    env["FILLIP_HOME"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "run_scheduler.py")],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "AUTOMATION_POLL_SECONDS must be greater than 0" in (
        result.stdout + result.stderr
    )


def test_dashboard_lifespan_starts_and_stops_configured_polling(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    settings = Settings(
        anthropic_api_key="test-key",
        cms_mode="mock",
        social_mode="mock",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-token-key",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        blog_schedule_store_path=str(tmp_path / "blogs_schedules.json"),
        blog_import_store_path=str(tmp_path / "blog_imports.json"),
        blog_import_dir=str(tmp_path / "blogs"),
        autopilot_store_path=str(tmp_path / "autopilot.json"),
        settings_store_path=str(tmp_path / "settings.json"),
        automation_poll_seconds=30,
        log_level="WARNING",
        _env_file=None,
    )
    runtime = Runtime(settings)
    called = threading.Event()

    async def fake_process_due(*args, **kwargs):
        called.set()
        return None

    runtime.automation_service.process_due = fake_process_due  # type: ignore[method-assign]
    app = create_app(runtime=runtime)
    with TestClient(app):
        assert called.wait(timeout=5), "dashboard did not start the poll loop"
        assert runtime.automation_service._poll_task is not None
        assert not runtime.automation_service._poll_task.done()
    assert runtime.automation_service._poll_task is None


def test_claim_scheduled_post_is_exclusive(runtime: Runtime) -> None:
    async def scenario() -> None:
        account = await _connect_account(runtime)
        post = SocialPost(
            id="sp_claim",
            platform="linkedin",
            account_id=account.id,
            status="scheduled",
            caption="Due now",
            scheduled_at=utcnow() - timedelta(seconds=5),
            idempotency_key="claim-key",
        )
        await runtime.social_store.save_post(post)
        first, second = await asyncio.gather(
            runtime.social_store.claim_scheduled_post(post.id),
            runtime.social_store.claim_scheduled_post(post.id),
        )
        assert (first is not None) != (second is not None)
        claimed = first or second
        assert claimed is not None and claimed.status == "publishing"
        await runtime.social_service.aclose()

    asyncio.run(scenario())


def test_process_due_posts_concurrent_calls_publish_once(runtime: Runtime) -> None:
    async def scenario() -> None:
        account = await _connect_account(runtime, "x")
        post = SocialPost(
            id="sp_once",
            platform="x",
            account_id=account.id,
            status="scheduled",
            caption="Publish exactly once.",
            scheduled_at=utcnow() - timedelta(seconds=5),
            idempotency_key="once-key",
        )
        await runtime.social_store.save_post(post)
        first, second = await asyncio.gather(
            runtime.automation_service.process_due_posts(),
            runtime.automation_service.process_due_posts(),
        )
        assert first.published + second.published == 1
        stored = await runtime.social_service.get_post(post.id)
        assert stored.status == "published"
        await runtime.social_service.aclose()

    asyncio.run(scenario())


def test_scheduled_social_post_publishes_through_mocked_x_adapter(
    tmp_path,
) -> None:
    settings = Settings(
        anthropic_api_key="test-key",
        x_client_id="test-client-id",
        x_client_secret="test-client-secret",
        social_mode="live",
        social_store_path=str(tmp_path / "social.json"),
        social_token_key="test-token-key",
        mock_cms_path=str(tmp_path / "mock_cms.json"),
        blog_schedule_store_path=str(tmp_path / "blog_schedules.json"),
        autopilot_store_path=str(tmp_path / "autopilot.json"),
        settings_store_path=str(tmp_path / "settings.json"),
        log_level="WARNING",
        _env_file=None,
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path == "/2/tweets":
            return httpx.Response(201, json={"data": {"id": "tweet-9001"}})
        return httpx.Response(404, json={"detail": "unexpected"})

    runtime = Runtime(settings)
    client = XClient(settings, transport=httpx.MockTransport(handler))
    service = SocialService(
        settings,
        runtime.social_store,
        runtime.cms,
        lambda: None,  # type: ignore[arg-type]
        clients={"x": client},
    )
    runtime._social_service = service

    async def scenario() -> None:
        account = SocialAccount(
            id="sa_x_scheduled",
            platform="x",
            display_name="Fillip X",
            external_id="x-user-1",
            username="fillip",
        )
        await runtime.social_store.save_account(
            account,
            OAuthTokens(
                access_token="x-access",
                refresh_token="x-refresh",
                expires_at=utcnow() + timedelta(hours=1),
            ),
        )
        post = SocialPost(
            id="sp_x_scheduled",
            platform="x",
            account_id=account.id,
            status="scheduled",
            caption="Publish this scheduled post.",
            scheduled_at=utcnow() - timedelta(seconds=5),
            idempotency_key="scheduled-x-key",
        )
        await runtime.social_store.save_post(post)

        result = await runtime.automation_service.process_due()
        assert result.published == 1
        assert result.post_ids == [post.id]
        stored = await service.get_post(post.id)
        assert stored.status == "published"
        assert stored.external_post_id == "tweet-9001"
        assert stored.url == "https://x.com/fillip/status/tweet-9001"
        assert stored.simulated is False
        assert len(requests) == 1

        again = await runtime.automation_service.process_due()
        assert again.published == 0
        assert len(requests) == 1
        assert (await service.get_post(post.id)).status == "published"
        await service.aclose()

    asyncio.run(scenario())


def test_stale_publishing_post_is_failed_not_retried(runtime: Runtime) -> None:
    async def scenario() -> None:
        account = await _connect_account(runtime, "x")
        old = utcnow() - timedelta(minutes=30)
        post = SocialPost(
            id="sp_stale",
            platform="x",
            account_id=account.id,
            status="publishing",
            caption="Interrupted publish.",
            scheduled_at=old,
            updated_at=old,
            created_at=old,
            idempotency_key="stale-key",
        )
        await runtime.social_store.save_post(post)
        result = await runtime.automation_service.process_due_posts()
        assert result.published == 0
        assert result.failed == 1
        stored = await runtime.social_service.get_post(post.id)
        assert stored.status == "failed"
        assert "interrupted" in stored.error.lower()
        await runtime.social_service.aclose()

    asyncio.run(scenario())


def test_analytics_unavailable_vs_zero_and_snapshot_changes(tmp_path) -> None:
    store = SocialStore(str(tmp_path / "social.json"), "test-key")
    account = SocialAccount(
        id="sa_analytics", platform="x", display_name="X", external_id="1"
    )

    class FakeClient:
        def __init__(self, responses: list[dict]) -> None:
            self.responses = list(responses)

        async def fetch_post_metrics(self, **kwargs) -> dict:
            return self.responses.pop(0)

    class FakeSocial:
        def __init__(self, responses: list[dict]) -> None:
            self.client = FakeClient(responses)

        async def fresh_credentials(self, account_id: str):
            return account, OAuthTokens(access_token="t"), self.client

    async def scenario() -> None:
        post = SocialPost(
            id="sp_metrics",
            platform="x",
            account_id=account.id,
            status="published",
            caption="Metrics post",
            external_post_id="ext-1",
            idempotency_key="metrics-key",
        )
        await store.save_post(post)
        fake_social = FakeSocial(
            [
                {"views": 0, "likes": 0},
                {"views": 10, "likes": 0, "broken": float("nan")},
                {},
                {"views": 999, "simulated": 1},
            ]
        )
        service = AnalyticsService(store, fake_social, lambda: None)  # type: ignore[arg-type]

        first = await service.get_post_metrics(post.id)
        assert first.metrics_available is True
        assert first.metrics == {"views": 0, "likes": 0}
        assert first.metric_changes == {}

        second = await service.get_post_metrics(post.id)
        assert second.metrics_available is True
        assert "broken" not in second.metrics
        assert second.previous_metrics == {"views": 0, "likes": 0}
        assert second.metric_changes == {"views": 10, "likes": 0}

        third = await service.get_post_metrics(post.id)
        assert third.metrics_available is False
        assert third.metrics == {}
        assert third.notes

        fourth = await service.get_post_metrics(post.id)
        assert fourth.simulated is True
        assert fourth.metrics_available is True
        assert fourth.previous_metrics == {}

    asyncio.run(scenario())
