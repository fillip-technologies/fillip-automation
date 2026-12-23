"""Production hardening, secret policy and deployment configuration tests.

These tests are network-free and never publish to real services.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from conftest import FakeClaude
from dashboard.backend.api.server import create_app
from fillip_content.config.settings import _PROJECT_ROOT, Settings
from fillip_content.container import Runtime
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.utils.redaction import redact_text

ADMIN_TOKEN = "test-admin-token-value-123"
AI_KEY = "test-ai-key-not-real"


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


def _runtime(tmp_path, **overrides: Any) -> Runtime:
    return Runtime(_settings(tmp_path, **overrides), claude_factory=lambda: FakeClaude())


def test_admin_session_cookie_auth_security_headers_and_readiness(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    runtime = _runtime(tmp_path)
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "DENY"
        assert health.headers["referrer-policy"] == "no-referrer"
        assert "strict-transport-security" not in health.headers

        ready = client.get("/api/ready")
        assert ready.status_code == 200, ready.text
        assert ready.json()["status"] == "ready"
        assert ready.json()["checks"]["runtime"] == "ok"
        assert ready.json()["checks"]["storage"] == "ok"
        assert AI_KEY not in ready.text

        status = client.get("/api/auth/status")
        assert status.status_code == 200
        data = status.json()
        assert data["auth_required"] is True
        assert data["authenticated"] is False

        assert client.get("/api/settings").status_code == 401
        wrong = client.post("/api/auth/login", json={"identifier": "wrong", "password": "wrong"})
        assert wrong.status_code == 401
        assert "x-content-type-options" in wrong.headers

        login = client.post("/api/auth/login", json={"token": ADMIN_TOKEN})
        assert login.status_code == 200, login.text
        cookie = login.headers.get("set-cookie", "")
        assert "fillip_admin_session=" in cookie
        assert "HttpOnly" in cookie
        assert "SameSite=lax" in cookie
        assert ADMIN_TOKEN not in login.text
        assert client.get("/api/auth/status").json()["authenticated"] is True
        # Session cookie authorizes protected API requests without a header.
        ok = client.get("/api/settings")
        assert ok.status_code == 200, ok.text
        assert AI_KEY not in ok.text

        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert client.get("/api/settings").status_code == 401

        # Existing API-client header compatibility remains.
        headers = {"X-Admin-Token": ADMIN_TOKEN}
        assert client.get("/api/settings", headers=headers).status_code == 200


def test_rate_limit_sensitive_endpoints(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("RATE_LIMIT_AUTH_REQUESTS", "2")
    runtime = _runtime(tmp_path)
    app = create_app(runtime=runtime)
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"token": "bad"}).status_code == 401
        assert client.post("/api/auth/login", json={"token": "bad"}).status_code == 401
        limited = client.post("/api/auth/login", json={"token": "bad"})
        assert limited.status_code == 429
        assert limited.headers.get("retry-after")
        assert limited.json()["error"]["code"] == "rate_limited"
        # Health stays available.
        assert client.get("/api/health").status_code == 200


def test_production_requires_live_cms_social_and_token_key() -> None:
    base: dict[str, Any] = dict(
        app_env="production",
        ai_provider="claude",
        anthropic_api_key="claude-key-not-real",
        cms_mode="live",
        fillip_cms_base_url="https://cms.example/api/integrations/blogs",
        fillip_cms_api_key="cms-key-not-real",
        social_mode="live",
        social_token_key="fernet-key-placeholder",
        linkedin_client_id="client-id",
        linkedin_client_secret="client-secret-not-real",
        settings_store_path="",
        social_store_path="C:/tmp/social.json",
        mock_cms_path="C:/tmp/mock_cms.json",
        _env_file=None,
    )
    Settings(**base).validate_startup()

    with pytest.raises(ConfigurationRequiredError, match="CMS_MODE=live"):
        Settings(**{**base, "cms_mode": "mock"}).validate_startup()
    with pytest.raises(ConfigurationRequiredError, match="SOCIAL_MODE=live"):
        Settings(**{**base, "social_mode": "mock"}).validate_startup()
    with pytest.raises(ConfigurationRequiredError, match="SOCIAL_TOKEN_KEY"):
        Settings(**{**base, "social_token_key": ""}).validate_startup()


def test_disable_background_polling_guard(tmp_path) -> None:
    runtime = _runtime(
        tmp_path, automation_poll_seconds=30, disable_background_polling=True
    )

    async def run() -> None:
        runtime.automation_service.start_polling()
        assert runtime.automation_service._poll_task is None
        await runtime.aclose()

    asyncio.run(run())


def test_secret_redaction_removes_configured_values(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-super-secret-value")
    text = "Provider failed using key sk-ant-super-secret-value in request"
    cleaned = redact_text(text)
    assert "sk-ant-super-secret-value" not in cleaned
    assert "[redacted]" in cleaned


# ---------------------------------------------------------------------------
# Deployment configuration checks (no Docker daemon required)
# ---------------------------------------------------------------------------


def test_dockerfile_defines_frontend_backend_mcp_and_scheduler_targets() -> None:
    dockerfile = (Path(_PROJECT_ROOT) / "Dockerfile").read_text(encoding="utf-8")
    assert "AS frontend-build" in dockerfile
    assert "AS frontend" in dockerfile
    assert "AS backend" in dockerfile
    assert "AS dashboard" in dockerfile
    assert "AS scheduler" in dockerfile
    assert "AS mcp" in dockerfile
    assert "npm run build" in dockerfile
    assert 'pip install ".[dashboard]"' in dockerfile
    assert "USER fillip" in dockerfile
    assert "FILLIP_HOME=/app" in dockerfile


def test_nginx_config_serves_spa_and_proxies_api_internally() -> None:
    nginx = (
        Path(_PROJECT_ROOT) / "dashboard" / "frontend" / "nginx.conf"
    ).read_text(encoding="utf-8")
    assert "try_files $uri $uri/ /index.html;" in nginx
    assert "http://dashboard:8100" in nginx
    assert "proxy_pass $dashboard_upstream;" in nginx
    assert "resolver 127.0.0.11" in nginx
    assert 'add_header X-Content-Type-Options "nosniff" always;' in nginx
    assert "location = /healthz" in nginx
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in nginx
    # Security headers must not be overridden by per-location add_header rules.
    header_lines = [
        line.strip()
        for line in nginx.splitlines()
        if line.strip().startswith("add_header ")
    ]
    assert len(header_lines) == 6


def test_compose_services_healthchecks_persistence_and_single_scheduler() -> None:
    compose = yaml.safe_load(
        (Path(_PROJECT_ROOT) / "docker-compose.yml").read_text(encoding="utf-8")
    )
    services = compose["services"]
    assert set(services) == {"dashboard", "mcp", "scheduler", "frontend"}

    for name in services:
        assert services[name].get("restart") == "unless-stopped"
        assert services[name].get("healthcheck")
        assert services[name].get("logging")

    assert services["dashboard"]["build"]["target"] == "dashboard"
    assert services["mcp"]["build"]["target"] == "mcp"
    assert services["scheduler"]["build"]["target"] == "scheduler"
    assert services["frontend"]["build"]["target"] == "frontend"

    # Only the scheduler service may run background polling.
    for name in ("dashboard", "mcp"):
        env = services[name]["environment"]
        assert env["DISABLE_BACKGROUND_POLLING"] == "1"
        assert env["AUTOMATION_POLL_SECONDS"] == "0"
        assert env["APP_ENV"] == "production"
    scheduler_env = services["scheduler"]["environment"]
    assert scheduler_env["APP_ENV"] == "production"
    assert scheduler_env["DISABLE_BACKGROUND_POLLING"] == "0"
    assert "SCHEDULER_POLL_SECONDS" in scheduler_env["AUTOMATION_POLL_SECONDS"]

    # Internal services are not published; only frontend and localhost MCP.
    assert "ports" not in services["dashboard"]
    assert "ports" not in services["scheduler"]
    assert "ports" in services["frontend"]
    assert "${FRONTEND_PORT" in services["frontend"]["ports"][0]
    assert "127.0.0.1" in services["mcp"]["ports"][0]

    # Persistent storage is shared across the API, MCP and scheduler.
    for name in ("dashboard", "mcp", "scheduler"):
        volumes = services[name]["volumes"]
        assert any("fillip_data:/app/data" in volume for volume in volumes)
    assert "fillip_data" in compose["volumes"]

    # Frontend waits for a healthy dashboard backend.
    assert services["frontend"]["depends_on"]["dashboard"]["condition"] == (
        "service_healthy"
    )

    dev = yaml.safe_load(
        (Path(_PROJECT_ROOT) / "docker-compose.dev.yml").read_text(encoding="utf-8")
    )
    for name in ("dashboard", "mcp", "scheduler"):
        env = dev["services"][name]["environment"]
        assert env["APP_ENV"] == "development"
        assert env["CMS_MODE"] == "mock"
        assert env["SOCIAL_MODE"] == "mock"


def test_env_example_lists_all_config_and_has_no_real_credentials() -> None:
    text = (Path(_PROJECT_ROOT) / ".env.example").read_text(encoding="utf-8")
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip()

    # No frontend-baked admin credential and no known local secret values.
    assert "VITE_ADMIN_TOKEN" not in values
    assert "fillip_dashboard_admin_2024" not in text
    assert "dev-admin-token" not in text

    # Production-safe non-secret modes; all credentials are blank placeholders.
    assert values["APP_ENV"] == "production"
    assert values["AI_PROVIDER"] == "claude"
    assert values["CMS_MODE"] == "live"
    assert values["SOCIAL_MODE"] == "live"
    for secret_name in (
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "IMAGE_PROVIDER_API_KEY",
        "MAGNIFIC_API_KEY",
        "FILLIP_CMS_API_KEY",
        "RESEARCH_API_KEY",
        "SOCIAL_TOKEN_KEY",
        "LINKEDIN_CLIENT_SECRET",
        "META_APP_SECRET",
        "X_CLIENT_SECRET",
        "YOUTUBE_CLIENT_SECRET",
        "ADMIN_TOKEN",
    ):
        assert secret_name in values
        assert values[secret_name] == "", f"{secret_name} must be empty in example"

    # Every Settings field has a corresponding environment variable template.
    settings_fields = set(Settings.model_fields)
    alias_only = {
        "magnificent_api_key": "MAGNIFIC_API_KEY",
        "magnificent_base_url": "MAGNIFIC_BASE_URL",
    }
    missing = []
    for field in sorted(settings_fields):
        env_name = alias_only.get(field, field.upper())
        if env_name not in values:
            missing.append(env_name)
    assert not missing, f"Missing from .env.example: {missing}"

    for deployment_var in (
        "FRONTEND_PORT",
        "MCP_HTTP_BIND",
        "MCP_HTTP_PORT",
        "SCHEDULER_POLL_SECONDS",
        "DASHBOARD_HOST",
        "DASHBOARD_PORT",
        "ADMIN_SESSION_TTL_SECONDS",
        "ADMIN_COOKIE_SECURE",
        "RATE_LIMIT_ENABLED",
        "RATE_LIMIT_WINDOW_SECONDS",
        "RATE_LIMIT_AUTH_REQUESTS",
        "RATE_LIMIT_TEST_CONNECTION_REQUESTS",
        "RATE_LIMIT_EXPENSIVE_REQUESTS",
    ):
        assert deployment_var in values

    # No obvious real-secret shapes slipped into the template.
    assert not re.search(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,})", text)
    assert "SECRET" in text and "server-side" in text.lower()


def test_env_example_json_compatible_log_format_and_optional_store_defaults() -> None:
    text = (Path(_PROJECT_ROOT) / ".env.example").read_text(encoding="utf-8")
    assert "LOG_FORMAT=json" in text
    assert "AUTOMATION_POLL_SECONDS=60" in text
    assert "SCHEDULER_POLL_SECONDS=60" in text
    assert json.loads('{"ok": true}') == {"ok": True}
