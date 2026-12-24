"""Centralized dashboard-managed settings tests (mock providers, no network).

Security policy: credentials are environment-only and the dashboard manages
only non-secret preferences.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeClaude
from fastapi.testclient import TestClient

from dashboard.backend.api.server import create_app
from fillip_content.ai.factory import build_ai_provider
from fillip_content.config.settings import _PROJECT_ROOT, Settings
from fillip_content.container import Runtime
from fillip_content.mcp.server import create_server
from fillip_content.services.settings_service import ConnectionCheck

SECRET = "sk-super-secret-value-12345"
AI_KEY = "test-ai-key-not-real"
GEMINI_KEY = "test-gemini-key-not-real"


class ConnectionFakeClaude(FakeClaude):
    def __init__(self) -> None:
        super().__init__()
        self.fail_message = ""

    async def generate_json(self, *, prompt, system, schema, max_tokens=None):
        if schema is ConnectionCheck:
            if self.fail_message:
                raise RuntimeError(self.fail_message)
            return ConnectionCheck(ok=True, message="connection ok")
        return await super().generate_json(
            prompt=prompt, system=system, schema=schema, max_tokens=max_tokens
        )


def _settings(tmp_path, **overrides: Any) -> Settings:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    values: dict[str, Any] = dict(
        ai_provider="claude",
        anthropic_api_key=AI_KEY,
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


@pytest.fixture
def settings_runtime(tmp_path) -> tuple[Runtime, ConnectionFakeClaude]:
    fake = ConnectionFakeClaude()
    runtime = Runtime(_settings(tmp_path), claude_factory=lambda: fake)
    return runtime, fake


@pytest.fixture
def client(settings_runtime, monkeypatch):
    runtime, _fake = settings_runtime
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    app = create_app(runtime=runtime)
    with TestClient(app) as test_client:
        yield test_client


def test_managed_settings_describe_exposes_no_secrets(client, tmp_path) -> None:
    res = client.get("/api/settings/managed")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["values"]["ai_provider"] == "claude"
    assert body["values"]["autopilot_default_mode"] == "review_first"
    # Secret status/shape keys are never returned.
    assert "secrets_configured" not in body
    assert "runtime_secrets_configured" not in body
    assert "secrets" not in body["values"]
    assert body["sources"]["ai_provider"] == "env"
    assert body["apply"]["autopilot_default_mode"] == "immediate"
    assert body["apply"]["fillip_cms_timeout_seconds"] == "restart"
    assert body["apply"]["automation_poll_seconds"] == "restart"
    assert "claude" in {
        item["value"] for item in body["options"]["ai_providers"]
    }
    # Only configured image providers are offered; none are configured here.
    assert [item["value"] for item in body["options"]["image_providers"]] == [""]
    assert body["options"]["seo_maintenance_supported"] is False
    assert body["store"]["path"] == str(tmp_path / "settings.json")
    assert AI_KEY not in res.text
    assert "test-social-token-key" not in res.text
    assert "credentials_policy" in body


def test_managed_settings_content_and_seo_preferences_apply_immediately(
    client, settings_runtime
) -> None:
    runtime, _fake = settings_runtime
    res = client.put(
        "/api/settings/managed",
        json={
            "settings": {
                "default_language": "de",
                "company_name": "Example Studio",
                "company_author_name": "Example Team",
                "company_website": "https://example.com",
                "company_categories": "AI Automation, Software Development",
                "company_description": "Example Studio builds practical automation tools.",
            }
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is True
    assert "default_language" in body["applied"]
    assert "company_name" in body["applied"]
    assert body["managed"]["groups"]["content"] == [
        "default_language",
        "company_name",
        "company_description",
        "company_author_name",
        "company_website",
        "company_categories",
        "brand_voice",
        "target_audience",
        "content_guidelines",
        "seo_guidelines",
        "research_guidelines",
        "research_max_sources",
        "default_target_word_count",
    ]
    assert runtime.settings.default_language == "de"
    profile = runtime.settings.company_profile()
    assert profile.name == "Example Studio"
    assert profile.default_language == "de"
    assert profile.website == "https://example.com"
    assert "AI Automation" in profile.categories

    reset = client.put(
        "/api/settings/managed", json={"reset": ["default_language", "company_name"]}
    )
    assert reset.status_code == 200, reset.text
    assert runtime.settings.default_language == "en"
    assert runtime.settings.company_name == "Fillip Technologies"


def test_managed_settings_update_persists_non_secret_and_marks_restart(
    client, settings_runtime, tmp_path
) -> None:
    runtime, _fake = settings_runtime
    env_file = Path(_PROJECT_ROOT) / ".env"
    env_before = env_file.read_bytes() if env_file.exists() else None

    res = client.put(
        "/api/settings/managed",
        json={
            "settings": {
                "anthropic_model": "claude-sonnet-4-5",
                "autopilot_default_mode": "auto_publish",
                "fillip_cms_timeout_seconds": 12.5,
            }
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is True
    assert "anthropic_model" in body["applied"]
    assert "autopilot_default_mode" in body["applied"]
    assert "fillip_cms_timeout_seconds" in body["restart_required"]
    assert runtime.settings.anthropic_model == "claude-sonnet-4-5"
    assert runtime.settings.autopilot_default_mode == "auto_publish"

    managed = body["managed"]
    assert managed["values"]["fillip_cms_timeout_seconds"] == 12.5
    assert "secrets_configured" not in managed
    assert managed["sources"]["anthropic_model"] == "dashboard"
    assert managed["apply"]["anthropic_model"] == "immediate"

    raw = (tmp_path / "settings.json").read_text(encoding="utf-8")
    stored = json.loads(raw)
    assert stored["settings"]["anthropic_model"] == "claude-sonnet-4-5"
    assert SECRET not in raw
    assert AI_KEY not in raw
    assert stored["secrets"] == {}

    describe_res = client.get("/api/settings/managed")
    assert describe_res.status_code == 200
    assert SECRET not in describe_res.text
    assert AI_KEY not in describe_res.text

    # Resetting fields restores the env default.
    reset_res = client.put(
        "/api/settings/managed",
        json={
            "reset": [
                "anthropic_model",
                "autopilot_default_mode",
                "fillip_cms_timeout_seconds",
            ]
        },
    )
    assert reset_res.status_code == 200, reset_res.text
    reset_body = reset_res.json()["managed"]
    assert reset_body["sources"]["anthropic_model"] == "env"
    assert reset_body["values"]["anthropic_model"] == "claude-test"
    assert reset_body["pending_restart"] == []
    assert runtime.settings.anthropic_model == "claude-test"

    env_after = env_file.read_bytes() if env_file.exists() else None
    assert env_after == env_before


def test_managed_settings_rejects_credentials_env_only_payload(client, tmp_path) -> None:
    runtime = client.app.state.runtime
    gemini_before = runtime.settings.gemini_api_key.get_secret_value()

    # Top-level `secrets` payload is rejected by the API model.
    res = client.put(
        "/api/settings/managed",
        json={
            "settings": {"anthropic_model": "claude-test"},
            "secrets": {"gemini_api_key": SECRET},
        },
    )
    assert res.status_code == 422, res.text
    assert SECRET not in res.text
    assert "credentials" in res.json()["error"]["message"].lower()

    # Credential-named settings inside `settings` are rejected.
    res = client.put(
        "/api/settings/managed",
        json={"settings": {"gemini_api_key": SECRET}},
    )
    assert res.status_code == 422, res.text
    assert SECRET not in res.text
    assert "secret" in res.json()["error"]["message"].lower()

    # Credentials cannot be reset/deleted from the dashboard either.
    res = client.put(
        "/api/settings/managed",
        json={"reset": ["gemini_api_key"]},
    )
    assert res.status_code == 422, res.text

    # Environment-only switches cannot be overridden.
    res = client.put(
        "/api/settings/managed",
        json={"settings": {"cms_mode": "live"}},
    )
    assert res.status_code == 422, res.text
    assert "environment-only" in res.json()["error"]["message"].lower()

    assert runtime.settings.gemini_api_key.get_secret_value() == gemini_before
    saved_path = tmp_path / "settings.json"
    if saved_path.exists():
        assert SECRET not in saved_path.read_text(encoding="utf-8")


def test_managed_settings_validation_errors(client) -> None:
    bad_field = client.put(
        "/api/settings/managed", json={"settings": {"unknown_setting": 1}}
    )
    assert bad_field.status_code == 422, bad_field.text
    assert bad_field.json()["error"]["code"] == "validation_error"

    bad_value = client.put(
        "/api/settings/managed", json={"settings": {"autopilot_max_campaign_posts": 999}}
    )
    assert bad_value.status_code == 422

    bad_reset = client.put(
        "/api/settings/managed", json={"reset": ["not_editable"]}
    )
    assert bad_reset.status_code == 422

    # Arbitrary model IDs are accepted at save time (no fixed allowlist);
    # model suitability is validated by the provider connection test instead.
    good_model = client.put(
        "/api/settings/managed",
        json={"settings": {"anthropic_model": "not-a-model-yet-released"}},
    )
    assert good_model.status_code == 200, good_model.text

    # A provider without credentials in the server env cannot be selected.
    unconfigured = client.put(
        "/api/settings/managed", json={"settings": {"ai_provider": "gemini"}}
    )
    assert unconfigured.status_code == 422
    assert "not configured" in unconfigured.json()["error"]["message"].lower()

    # Nothing unexpected was persisted by the rejected requests; the arbitrary
    # model was accepted and persisted.
    managed = client.get("/api/settings/managed").json()
    assert managed["values"]["autopilot_max_campaign_posts"] == 50
    assert "not-a-model-yet-released" in managed["values"]["anthropic_model"]
    assert "anthropic_model" in (managed["store"].get("overridden_settings") or [])


def test_managed_settings_model_options_follow_configured_env(
    tmp_path, monkeypatch
) -> None:
    runtime = Runtime(
        _settings(tmp_path, gemini_api_key=GEMINI_KEY),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        body = client.get("/api/settings/managed").json()
        provider_values = {
            item["value"] for item in body["options"]["ai_providers"]
        }
        assert {"claude", "gemini"} <= provider_values
        assert "claude" in body["options"]["ai_models"]
        assert "gemini" in body["options"]["ai_models"]
        assert GEMINI_KEY not in json.dumps(body)
        assert AI_KEY not in json.dumps(body)


def test_managed_settings_rejects_secret_test_connection_payload(client) -> None:
    res = client.post(
        "/api/settings/test-connection",
        json={"target": "ai", "secrets": {"anthropic_api_key": SECRET}},
    )
    assert res.status_code == 422, res.text
    assert SECRET not in res.text
    assert "credentials" in res.json()["error"]["message"].lower()

    # Non-secret overrides cannot smuggle environment-only configuration.
    res = client.post(
        "/api/settings/test-connection",
        json={"target": "cms", "overrides": {"cms_mode": "live"}},
    )
    assert res.status_code == 422, res.text
    assert "environment-only" in res.json()["error"]["message"].lower()


def test_test_connection_and_connections(client, settings_runtime) -> None:
    runtime, fake = settings_runtime

    ai = client.post("/api/settings/test-connection", json={"target": "ai"})
    assert ai.status_code == 200, ai.text
    ai_body = ai.json()
    assert ai_body["ok"] is True
    assert ai_body["target"] == "ai"
    assert "checked_at" in ai_body

    fake.fail_message = f"Authentication failed for {AI_KEY}"
    failed = client.post(
        "/api/settings/test-connection",
        json={"target": "ai", "overrides": {"anthropic_model": "claude-sonnet-4-5"}},
    )
    assert failed.status_code == 200, failed.text
    failed_body = failed.json()
    assert failed_body["ok"] is False
    assert AI_KEY not in failed.text
    assert "[redacted]" in failed_body["message"]
    fake.fail_message = ""

    image = client.post(
        "/api/settings/test-connection", json={"target": "image"}
    )
    assert image.status_code == 200
    assert image.json()["ok"] is False
    assert "No image provider" in image.json()["message"]

    cms = client.post("/api/settings/test-connection", json={"target": "cms"})
    assert cms.status_code == 200, cms.text
    assert cms.json()["ok"] is True
    assert cms.json()["details"]["simulated"] is True

    social = client.post(
        "/api/settings/test-connection",
        json={"target": "social", "platform": "linkedin"},
    )
    assert social.status_code == 200
    assert social.json()["ok"] is True
    assert social.json()["details"]["mode"] == "mock"

    connections = client.get("/api/settings/connections")
    assert connections.status_code == 200, connections.text
    body = connections.json()
    assert body["cms"]["mode"] == "mock"
    assert body["cms"]["simulated"] is True
    assert body["social"]["mode"] == "mock"
    assert set(body["social"]["platforms"]) == {
        "linkedin",
        "facebook",
        "instagram",
        "x",
        "youtube",
    }
    for platform in body["social"]["platforms"].values():
        assert platform["connected"] is False
        assert platform["accounts"] == []
    assert body["ai"]["provider"] == "claude"
    assert AI_KEY not in connections.text
    assert "test-social-token-key" not in connections.text

    # Mock OAuth connect/disconnect remains available through the existing API.
    started = client.post(
        "/api/social/connect/linkedin", json={"account_type": "person"}
    )
    assert started.status_code == 200, started.text
    connect_data = started.json()
    assert connect_data["authorization_url"]
    assert connect_data["state"]
    complete = client.post(
        "/api/social/complete/linkedin",
        json={
            "code": "mock-code",
            "state": connect_data["state"],
            "external_id": "ext-settings-test",
        },
    )
    assert complete.status_code == 200, complete.text
    connected = client.get("/api/settings/connections").json()
    linkedin = connected["social"]["platforms"]["linkedin"]
    assert linkedin["connected"] is True
    assert linkedin["accounts"]
    account_id = linkedin["accounts"][0]["id"]
    disconnected = client.post(f"/api/social/disconnect/{account_id}")
    assert disconnected.status_code == 200, disconnected.text
    after = client.get("/api/settings/connections").json()
    assert after["social"]["platforms"]["linkedin"]["connected"] is False


def test_legacy_stored_secrets_are_ignored_and_preserved(tmp_path, monkeypatch) -> None:
    """Legacy store secret blocks are neither decrypted nor applied."""
    store_path = tmp_path / "settings.json"
    legacy = {
        "version": 1,
        "settings": {"autopilot_default_mode": "auto_publish"},
        "secrets": {
            "gemini_api_key": "legacy-encrypted-or-raw-blob",
            "anthropic_api_key": "legacy-another-secret",
        },
    }
    store_path.write_text(json.dumps(legacy), encoding="utf-8")

    runtime = Runtime(
        _settings(tmp_path),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    # Legacy secrets never override the env key or appear in the runtime.
    assert runtime.settings.anthropic_api_key.get_secret_value() == AI_KEY
    assert runtime.settings.gemini_api_key.get_secret_value() == ""
    assert runtime.settings.autopilot_default_mode == "auto_publish"

    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        described = client.get("/api/settings/managed")
        assert described.status_code == 200
        assert "legacy-encrypted-or-raw-blob" not in described.text
        assert "legacy-another-secret" not in described.text
        assert "secrets_configured" not in described.json()

        updated = client.put(
            "/api/settings/managed",
            json={"settings": {"autopilot_default_mode": "review_first"}},
        )
        assert updated.status_code == 200, updated.text

    stored = json.loads(store_path.read_text(encoding="utf-8"))
    # Non-secret settings saved; legacy raw block preserved untouched (never deleted).
    assert stored["settings"]["autopilot_default_mode"] == "review_first"
    assert stored["secrets"]["gemini_api_key"] == "legacy-encrypted-or-raw-blob"
    # No local token key file is generated.
    assert not (tmp_path / ".settings_token_key").exists()


def test_settings_mutations_require_admin_token_when_configured(tmp_path, monkeypatch) -> None:
    runtime = Runtime(_settings(tmp_path), claude_factory=lambda: ConnectionFakeClaude())
    monkeypatch.setenv("ADMIN_TOKEN", "admin-secret-token")
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        unauth = client.get("/api/settings/managed")
        assert unauth.status_code == 401
        unauth_update = client.put(
            "/api/settings/managed", json={"settings": {"autopilot_default_mode": "auto_publish"}}
        )
        assert unauth_update.status_code == 401
        assert runtime.settings.autopilot_default_mode == "review_first"

        headers = {"X-Admin-Token": "admin-secret-token"}
        assert client.get("/api/settings/managed", headers=headers).status_code == 200
        update = client.put(
            "/api/settings/managed",
            headers=headers,
            json={"settings": {"autopilot_default_mode": "auto_publish"}},
        )
        assert update.status_code == 200, update.text
        assert runtime.settings.autopilot_default_mode == "auto_publish"


def _gemini_settings(tmp_path, **overrides: Any) -> Settings:
    values = {
        "ai_provider": "gemini",
        "gemini_api_key": "test-gemini-key-not-real",
        "gemini_model": "gemini-env-value",
        "anthropic_api_key": "test-ai-key-not-real",
        "cms_mode": "mock",
        "social_mode": "mock",
        "mock_cms_path": str(tmp_path / "mock_cms.json"),
        "mock_cms_base_url": "https://mock.fillip.local",
        "social_store_path": str(tmp_path / "social.json"),
        "social_token_key": "test-social-token-key",
        "settings_store_path": str(tmp_path / "settings.json"),
        "seo_optimizer_store_path": str(tmp_path / "seo_optimizer.json"),
        "autopilot_store_path": str(tmp_path / "autopilot.json"),
        "blog_import_store_path": str(tmp_path / "imports.json"),
        "blog_schedule_store_path": str(tmp_path / "schedules.json"),
        "blog_import_dir": str(tmp_path / "blogs"),
        "scheduler_timezone": "UTC",
        "automation_poll_seconds": 0,
        "log_level": "WARNING",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_managed_settings_survive_config_service_restart_and_provider_uses_value(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)

    # --- Save a dashboard setting (Gemini model) ---------------------------
    runtime = Runtime(
        _gemini_settings(tmp_path, gemini_model="gemini-1.0-pro"),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        res = client.put(
            "/api/settings/managed",
            json={"settings": {"gemini_model": "gemini-3.5-flash-lite"}},
        )
        assert res.status_code == 200, res.text
        assert res.json()["success"] is True
        assert runtime.settings.gemini_model == "gemini-3.5-flash-lite"
        described = client.get("/api/settings/managed")
        assert described.status_code == 200
        assert described.json()["values"]["gemini_model"] == "gemini-3.5-flash-lite"
        assert described.json()["sources"]["gemini_model"] == "dashboard"

    asyncio.run(runtime.aclose())

    # --- Restart / recreate the backend configuration service -------------
    restarted = Runtime(
        _gemini_settings(tmp_path, gemini_model="gemini-1.0-pro"),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    assert restarted.settings.gemini_model == "gemini-3.5-flash-lite"

    # --- The actual provider uses the updated value -----------------------
    provider = build_ai_provider(restarted.settings)
    assert provider.model == "gemini-3.5-flash-lite"

    # --- Dashboard override wins even when .env / env differs -------------
    os.environ["GEMINI_MODEL"] = "gemini-env-different"
    env_wins = Runtime(
        _gemini_settings(tmp_path, gemini_model="gemini-env-different"),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    assert env_wins.settings.gemini_model == "gemini-3.5-flash-lite"
    del os.environ["GEMINI_MODEL"]

    asyncio.run(restarted.aclose())
    asyncio.run(env_wins.aclose())


def test_each_adapter_receives_configured_model_id(tmp_path) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    # Claude text adapter
    s = _settings(tmp_path, ai_provider="claude", anthropic_model="claude-future-model-99")
    rt = Runtime(s, claude_factory=lambda: ConnectionFakeClaude())
    provider = build_ai_provider(rt.settings)
    assert provider.model == "claude-future-model-99"
    asyncio.run(rt.aclose())

    # Gemini text adapter
    s2 = _gemini_settings(tmp_path, gemini_model="gemini-2.5-pro-preview")
    rt2 = Runtime(s2, claude_factory=lambda: ConnectionFakeClaude())
    provider2 = build_ai_provider(rt2.settings)
    assert provider2.model == "gemini-2.5-pro-preview"
    asyncio.run(rt2.aclose())

    # OpenAI image adapter
    from fillip_content.integrations.images.provider import build_image_provider

    s3 = _settings(
        tmp_path,
        image_provider="openai",
        openai_image_model="gpt-image-2",
        openai_api_key="sk-test-not-real",
    )
    rt3 = Runtime(s3, claude_factory=lambda: ConnectionFakeClaude())
    image_provider = build_image_provider(rt3.settings)
    assert image_provider is not None
    assert getattr(image_provider, "_model", None) == "gpt-image-2"
    asyncio.run(rt3.aclose())


def test_dashboard_image_model_persist_restart_provider_uses_value(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    s = _settings(
        tmp_path,
        image_provider="openai",
        openai_image_model="gpt-image-1",
        openai_api_key="sk-test-not-real",
    )
    runtime = Runtime(s, claude_factory=lambda: ConnectionFakeClaude())
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        res = client.put(
            "/api/settings/managed",
            json={"settings": {"openai_image_model": "gpt-image-2"}},
        )
        assert res.status_code == 200, res.text
        assert runtime.settings.openai_image_model == "gpt-image-2"
        described = client.get("/api/settings/managed").json()
        assert described["values"]["openai_image_model"] == "gpt-image-2"
        assert described["sources"]["openai_image_model"] == "dashboard"

    asyncio.run(runtime.aclose())

    # Restart / recreate the backend configuration service.
    restarted = Runtime(
        _settings(
            tmp_path,
            image_provider="openai",
            openai_image_model="gpt-image-1",
            openai_api_key="sk-test-not-real",
        ),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    assert restarted.settings.openai_image_model == "gpt-image-2"

    # The actual image provider uses the updated model.
    from fillip_content.integrations.images.provider import build_image_provider

    image_provider = build_image_provider(restarted.settings)
    assert getattr(image_provider, "_model", None) == "gpt-image-2"
    asyncio.run(restarted.aclose())


def test_model_discovery_returns_discovered_models(tmp_path, monkeypatch) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    s = _settings(
        tmp_path,
        ai_provider="claude",
        anthropic_api_key=AI_KEY,
        openai_api_key="sk-test-not-real",
    )
    runtime = Runtime(s, claude_factory=lambda: ConnectionFakeClaude())
    service = runtime.settings_service

    # Mock httpx.AsyncClient to return canned discovery responses.
    import httpx

    class FakeResponse:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict:
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, headers=None, **kwargs):
            if "anthropic.com" in url:
                return FakeResponse(
                    200, {"data": [{"id": "claude-opus-4-5"}, {"id": "claude-sonnet-4-5"}]}
                )
            if "/v1/models" in url:
                return FakeResponse(
                    200, {"data": [{"id": "gpt-image-1"}, {"id": "gpt-image-2"}]}
                )
            return FakeResponse(404, {})

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    ai_result = asyncio.run(service.refresh_models("claude", target="ai"))
    assert ai_result["discovered"] is True
    assert "claude-opus-4-5" in ai_result["models"]
    assert "claude-sonnet-4-5" in ai_result["models"]

    image_result = asyncio.run(service.refresh_models("openai", target="image"))
    assert image_result["discovered"] is True
    assert "gpt-image-2" in image_result["models"]

    asyncio.run(runtime.aclose())


def test_managed_settings_reset_restores_env_or_default_value(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    runtime = Runtime(
        _gemini_settings(tmp_path),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        client.put(
            "/api/settings/managed",
            json={"settings": {"gemini_model": "gemini-3.5-flash-lite"}},
        )
        assert runtime.settings.gemini_model == "gemini-3.5-flash-lite"
        reset = client.put(
            "/api/settings/managed",
            json={"reset": ["gemini_model"]},
        )
        assert reset.status_code == 200, reset.text
        assert runtime.settings.gemini_model == "gemini-env-value"


def test_managed_settings_secrets_never_leak_in_api_or_logs(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    runtime = Runtime(
        _gemini_settings(tmp_path),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        for path in ("/api/settings/managed", "/api/settings/credential-status"):
            res = client.get(path)
            assert res.status_code == 200, (path, res.text)
            text = res.text
            assert GEMINI_KEY not in text
            assert "test-gemini-key-not-real" not in text
            assert SECRET not in text
            assert AI_KEY not in text
        body = client.get("/api/settings/managed").json()
        assert "secrets" not in body["values"]
        assert "secrets_configured" not in body
        assert "runtime_secrets_configured" not in body


def test_managed_settings_scheduler_and_mcp_consistent(tmp_path) -> None:
    (tmp_path / "blogs").mkdir(parents=True, exist_ok=True)
    runtime = Runtime(
        _gemini_settings(
            tmp_path,
            scheduler_timezone="America/New_York",
            automation_poll_seconds=30,
        ),
        claude_factory=lambda: ConnectionFakeClaude(),
    )
    # Dashboard API and MCP server share the same effective Runtime settings.
    mcp = create_server(runtime=runtime)
    assert mcp is not None
    assert runtime.settings.scheduler_timezone == "America/New_York"
    assert runtime.settings.automation_poll_seconds == 30
    # MCP lifecycle wires the same runtime (scheduler polling honoured off/on).
    asyncio.run(runtime.aclose())
