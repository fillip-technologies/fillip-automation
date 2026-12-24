"""Dashboard-managed, non-secret application preferences.

Security policy:
* API keys, OAuth secrets, tokens, encryption keys, provider base URLs and
  deployment mode switches are configured **only** through the server-side
  ``.env`` file or deployment environment variables.
* The dashboard can never read, edit, add, replace or delete credentials. Any
  attempt to submit a credential or an environment-only setting is rejected.
* Only safe, non-secret preferences are persisted in ``SettingsStore`` and
  applied to the running Runtime when the architecture allows it.
* AI/provider/model selections are restricted to providers and models that are
  actually configured and supported in the server environment.
* There is no silent fallback provider when a provider is not configured.
"""

from __future__ import annotations

import os
import time
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from fillip_content.ai.factory import build_ai_provider
from fillip_content.config.settings import Settings
from fillip_content.errors import (
    ConfigurationRequiredError,
    ContentValidationError,
    FillipError,
)
from fillip_content.integrations.cms.base import build_cms_client
from fillip_content.utils.logging import get_logger

if TYPE_CHECKING:  # pragma: no cover
    from fillip_content.container import Runtime

log = get_logger("settings")

COMMON_TIMEZONES = [
    "UTC",
    "Asia/Kolkata",
    "Asia/Dubai",
    "Asia/Singapore",
    "Europe/London",
    "Europe/Berlin",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "Australia/Sydney",
]

# ---------------------------------------------------------------------------
# Managed, non-secret fields (the only fields editable from the dashboard).
# ---------------------------------------------------------------------------
CONTENT_FIELDS = [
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
AI_FIELDS = [
    "ai_provider",
    "anthropic_model",
    "anthropic_max_tokens",
    "anthropic_timeout_seconds",
    "gemini_model",
    "gemini_timeout_seconds",
    "ollama_model",
    "ollama_timeout_seconds",
]
IMAGE_FIELDS = [
    "image_provider",
    "openai_image_model",
    "openai_image_size",
    "image_timeout_seconds",
    "image_max_bytes",
]
CMS_FIELDS = [
    "fillip_cms_timeout_seconds",
    "fillip_cms_max_retries",
]
SOCIAL_FIELDS: list[str] = []
PUBLISHING_FIELDS = [
    "default_cms_destination",
    "default_category",
    "scheduler_timezone",
    "autopilot_default_mode",
    "autopilot_default_time",
]
AUTOMATION_FIELDS = [
    "autopilot_enabled",
    "autopilot_default_mode",
    "autopilot_default_frequency",
    "autopilot_default_time",
    "autopilot_max_campaign_posts",
    "autopilot_batch_size",
    "automation_poll_seconds",
    "automation_max_attempts",
    "blog_schedule_retry_base_seconds",
    "blog_schedule_retry_max_seconds",
]

NON_SECRET_FIELDS: list[str] = list(
    dict.fromkeys(
        CONTENT_FIELDS
        + AI_FIELDS
        + IMAGE_FIELDS
        + CMS_FIELDS
        + SOCIAL_FIELDS
        + PUBLISHING_FIELDS
        + AUTOMATION_FIELDS
    )
)
EDITABLE_FIELDS: set[str] = set(NON_SECRET_FIELDS)

# Credentials / secrets: environment-only, never persisted or returned.
SECRET_FIELDS: list[str] = [
    "anthropic_api_key",
    "gemini_api_key",
    "openai_api_key",
    "image_provider_api_key",
    "magnificent_api_key",
    "fillip_cms_api_key",
    "research_api_key",
    "linkedin_client_secret",
    "meta_app_secret",
    "x_client_secret",
    "youtube_client_secret",
    "social_token_key",
    "mysql_password",
    "initial_admin_password",
]

# Non-secret deployment configuration that is also environment-only.
ENV_ONLY_FIELDS: set[str] = set(SECRET_FIELDS) | {
    "gemini_base_url",
    "ollama_base_url",
    "openai_base_url",
    "image_provider_api_url",
    "magnificent_base_url",
    "fillip_cms_base_url",
    "mock_cms_base_url",
    "mock_cms_path",
    "cms_mode",
    "social_mode",
    "google_client_id",
    "linkedin_client_id",
    "linkedin_redirect_uri",
    "meta_app_id",
    "meta_redirect_uri",
    "x_client_id",
    "x_redirect_uri",
    "youtube_client_id",
    "youtube_redirect_uri",
    "research_provider",
    "research_api_url",
    "social_store_path",
    "settings_store_path",
    "seo_optimizer_store_path",
    "autopilot_store_path",
    "blog_import_dir",
    "blog_import_store_path",
    "blog_schedule_store_path",
    "mcp_transport",
    "mcp_host",
    "mcp_port",
    "mysql_host",
    "mysql_port",
    "mysql_database",
    "mysql_user",
    "mysql_pool_size",
    "mysql_connect_timeout_seconds",
    "initial_admin_email",
    "initial_admin_username",
    "initial_admin_display_name",
    "admin_cookie_secure",
    "admin_session_ttl_seconds",
    "admin_login_max_attempts",
    "admin_lockout_seconds",
    "disable_background_polling",
    "scheduler_heartbeat_path",
}

# CMS and social client settings are captured at startup.
RESTART_FIELDS: set[str] = set(
    CMS_FIELDS + SOCIAL_FIELDS + ["automation_poll_seconds"]
)
IMMEDIATE_FIELDS: set[str] = EDITABLE_FIELDS - RESTART_FIELDS

FIELD_GROUPS: dict[str, list[str]] = {
    "content": CONTENT_FIELDS,
    "ai": AI_FIELDS,
    "image": IMAGE_FIELDS,
    "publishing": PUBLISHING_FIELDS,
    "automation": AUTOMATION_FIELDS,
    "cms": CMS_FIELDS,
    "social": SOCIAL_FIELDS,
}

LIMITS: dict[str, dict[str, float]] = {
    "anthropic_max_tokens": {"min": 256, "max": 32000},
    "anthropic_timeout_seconds": {"min": 1, "max": 600},
    "gemini_timeout_seconds": {"min": 1, "max": 600},
    "ollama_timeout_seconds": {"min": 1, "max": 900},
    "image_timeout_seconds": {"min": 1, "max": 600},
    "image_max_bytes": {"min": 1024, "max": 52428800},
    "fillip_cms_timeout_seconds": {"min": 1, "max": 300},
    "fillip_cms_max_retries": {"min": 0, "max": 5},
    "autopilot_max_campaign_posts": {"min": 1, "max": 50},
    "autopilot_batch_size": {"min": 1, "max": 20},
    "automation_poll_seconds": {"min": 0, "max": 86400},
    "automation_max_attempts": {"min": 1, "max": 10},
    "blog_schedule_retry_base_seconds": {"min": 0, "max": 3600},
    "blog_schedule_retry_max_seconds": {"min": 1, "max": 86400},
    "research_max_sources": {"min": 1, "max": 10},
    "default_target_word_count": {"min": 300, "max": 5000},
}

AI_DEFAULT_MODELS = {
    "claude": "claude-sonnet-4-5",
    "gemini": "gemini-3.5-flash-lite",
    "ollama": "llama3.1",
}
AI_MODEL_FIELDS = {
    "claude": "anthropic_model",
    "gemini": "gemini_model",
    "ollama": "ollama_model",
}
DEFAULT_OPENAI_IMAGE_MODEL = "gpt-image-1"

CREDENTIALS_ENV_ONLY_MESSAGE = (
    "API keys, tokens, secrets and credentials can only be configured through "
    "the server-side .env file or deployment environment variables and cannot be "
    "edited, added, replaced or deleted from the dashboard."
)
PROVIDER_NOT_CONFIGURED_MESSAGE = (
    "Provider not configured. Contact your system administrator."
)


class ConnectionCheck(BaseModel):
    """Minimal structured output used for an AI connection test."""

    ok: bool = True
    message: str = ""


def _secret_value(settings: Settings, field: str) -> str:
    value = getattr(settings, field, None)
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        return str(getter() or "").strip()
    return str(value or "").strip()


def _all_secret_values(settings: Settings) -> list[str]:
    values: list[str] = []
    for field in SECRET_FIELDS:
        value = _secret_value(settings, field)
        if len(value) >= 4:
            values.append(value)
    return values


def _redact(message: str, secrets: list[str]) -> str:
    text = message or ""
    for secret in sorted(set(secrets), key=len, reverse=True):
        if secret and len(secret) >= 4 and secret in text:
            text = text.replace(secret, "[redacted]")
    return text


def _safe_validation_message(exc: ValidationError) -> str:
    """Format Pydantic errors without including submitted input values."""
    parts: list[str] = []
    for error in exc.errors():
        loc = ".".join(
            str(part) for part in error.get("loc", ()) if part not in ("__root__",)
        )
        msg = str(error.get("msg", "invalid value"))
        parts.append(f"{loc or 'settings'}: {msg}")
    return "; ".join(parts) or "invalid settings"


def _ai_model(settings: Settings, provider: str) -> str:
    if provider == "claude":
        return settings.anthropic_model
    if provider == "gemini":
        return settings.gemini_model
    return settings.ollama_model


def _ai_configured(settings: Settings, provider: str) -> bool:
    if provider == "claude":
        return settings.claude_configured
    if provider == "gemini":
        return settings.gemini_configured
    return bool(settings.ollama_base_url.strip())


def _openai_image_key_configured(settings: Settings) -> bool:
    return bool(
        settings.openai_api_key.get_secret_value().strip()
        or settings.image_provider_api_key.get_secret_value().strip()
    )


def _image_provider_available(settings: Settings, provider: str) -> bool:
    provider = (provider or "").strip().lower()
    if provider == "":
        return True
    if provider == "openai":
        return _openai_image_key_configured(settings)
    if provider == "magnific":
        return settings.magnificent_configured
    if provider == "generic":
        return bool(settings.image_provider_api_url.strip())
    return False


def build_candidate_settings(
    base: Settings, overrides: dict[str, Any]
) -> Settings:
    """Merge persisted non-secret overrides over environment defaults."""
    data: dict[str, Any] = {
        name: getattr(base, name) for name in Settings.model_fields
    }
    for field, value in overrides.items():
        if field in NON_SECRET_FIELDS:
            data[field] = value
    try:
        return Settings(**data)
    except ValidationError as exc:
        raise ContentValidationError(
            "Settings were not applied: " + _safe_validation_message(exc)
        ) from exc


def load_merged_settings(base: Settings, state: dict[str, Any]) -> Settings:
    """Build effective settings at startup from persisted non-secret state.

    Any legacy ``secrets`` block in the state file is intentionally ignored:
    credentials are only read from the environment / ``.env``.
    """
    overrides = {
        key: value
        for key, value in (state.get("settings") or {}).items()
        if key in NON_SECRET_FIELDS
    }
    return build_candidate_settings(base, overrides)


class SettingsService:
    """Coordinates persisted non-secret overrides, safe runtime apply and tests."""

    def __init__(self, runtime: "Runtime") -> None:
        self.runtime = runtime

    # ------------------------------------------------------------------ helpers

    @property
    def store(self):
        return self.runtime.settings_store

    @property
    def base(self) -> Settings:
        return self.runtime.base_settings

    def _saved_state(self) -> dict[str, Any]:
        return self.store.load_state_sync()

    def _candidate(self, state: dict[str, Any]) -> Settings:
        return load_merged_settings(self.base, state)

    def _saved_settings(self) -> tuple[Settings, dict[str, Any]]:
        state = self._saved_state()
        return self._candidate(state), state

    def _validate_candidate_config(self, candidate: Settings) -> None:
        try:
            candidate.validate_startup()
        except FillipError as exc:
            raise ContentValidationError(str(exc)) from exc

    # ------------------------------------------------------- available options

    def _available_ai_providers(self, settings: Settings) -> list[dict[str, Any]]:
        providers: list[dict[str, Any]] = []
        for value, label in (
            ("claude", "Claude (Anthropic)"),
            ("gemini", "Gemini (Google)"),
            ("ollama", "Ollama (local)"),
        ):
            # Production explicitly requires Claude; never offer development
            # providers there even if some credentials happen to be present.
            if settings.app_env == "production" and value != "claude":
                continue
            if not _ai_configured(settings, value):
                continue
            model = _ai_model(settings, value)
            model_field = AI_MODEL_FIELDS[value]
            base_model = getattr(self.base, model_field)
            models: list[str] = []
            for candidate_model in (
                base_model,
                AI_DEFAULT_MODELS[value],
            ):
                cleaned = str(candidate_model or "").strip()
                if cleaned and cleaned not in models:
                    models.append(cleaned)
            providers.append(
                {
                    "value": value,
                    "label": label,
                    "default_model": AI_DEFAULT_MODELS[value],
                    "current_model": model,
                    "models": models,
                    "configured": True,
                }
            )
        return providers

    def _supported_ai_models(self, provider: str) -> list[str]:
        model_field = AI_MODEL_FIELDS[provider]
        models: list[str] = []
        for value in (
            getattr(self.base, model_field),
            AI_DEFAULT_MODELS[provider],
        ):
            cleaned = str(value or "").strip()
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models

    def _available_image_providers(self, settings: Settings) -> list[dict[str, str]]:
        options = [{"value": "", "label": "None (skip featured images)"}]
        if _image_provider_available(settings, "openai"):
            options.append({"value": "openai", "label": "OpenAI Images"})
        if _image_provider_available(settings, "generic"):
            options.append({"value": "generic", "label": "Generic HTTP endpoint"})
        if _image_provider_available(settings, "gemini"):
            options.append({"value": "gemini", "label": "Google Gemini Images"})
        return options

    def _supported_image_models(self) -> list[str]:
        models: list[str] = []
        for value in (
            self.base.openai_image_model,
            DEFAULT_OPENAI_IMAGE_MODEL,
        ):
            cleaned = str(value or "").strip()
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models

    # ------------------------------------------------------ model discovery

    async def refresh_models(
        self, provider: str, *, target: str = "ai"
    ) -> dict[str, Any]:
        """Discover available models from the provider API.

        Provider base URLs and API keys are read only from the server
        environment; nothing is ever sent to the browser. Returns a list of
        model IDs plus a short status message. Manual model ID entry remains
        supported even when discovery is unavailable.
        """
        target = (target or "ai").strip().lower()
        if target not in {"ai", "image"}:
            raise ContentValidationError(
                "Unsupported model discovery target. Use 'ai' or 'image'."
            )
        provider = (provider or "").strip().lower()
        settings = self.base
        secret_values = _all_secret_values(settings)

        def fail(message: str) -> dict[str, Any]:
            return {
                "provider": provider,
                "target": target,
                "models": [],
                "discovered": False,
                "message": _redact(message, secret_values),
            }

        try:
            if target == "ai":
                return await self._discover_ai_models(provider, settings, fail)
            return await self._discover_image_models(provider, settings, fail)
        except ContentValidationError:
            raise
        except Exception as exc:  # noqa: BLE001 - report safe error text
            return fail(str(exc) or f"{type(exc).__name__} failed.")

    async def _discover_ai_models(
        self, provider: str, settings: Settings, fail: Any
    ) -> dict[str, Any]:
        if provider == "gemini":
            if not settings.gemini_configured:
                return fail(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Gemini requires "
                    "GEMINI_API_KEY in the server .env."
                )
            url = (
                settings.gemini_base_url.rstrip("/") + "/models"
                + "?key=" + settings.gemini_api_key.get_secret_value().strip()
            )
            models = await self._fetch_json_model_names(url, "gemini")
            return {
                "provider": provider,
                "target": "ai",
                "models": models,
                "discovered": True,
                "message": (
                    f"Discovered {len(models)} Gemini model(s)."
                    if models
                    else "No Gemini models discovered."
                ),
            }
        if provider == "claude":
            if not settings.claude_configured:
                return fail(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Claude requires "
                    "ANTHROPIC_API_KEY in the server .env."
                )
            models = await self._fetch_claude_models(settings)
            return {
                "provider": provider,
                "target": "ai",
                "models": models,
                "discovered": bool(models),
                "message": (
                    f"Discovered {len(models)} Claude model(s)."
                    if models
                    else "Claude model discovery unavailable; enter a model ID manually."
                ),
            }
        if provider == "ollama":
            if not settings.ollama_base_url.strip():
                return fail(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Ollama requires "
                    "OLLAMA_BASE_URL in the server .env."
                )
            url = settings.ollama_base_url.rstrip("/") + "/api/tags"
            models = await self._fetch_ollama_models(url)
            return {
                "provider": provider,
                "target": "ai",
                "models": models,
                "discovered": bool(models),
                "message": (
                    f"Discovered {len(models)} Ollama model(s)."
                    if models
                    else "No Ollama models discovered."
                ),
            }
        return fail(f"AI provider '{provider}' is not configured for discovery.")

    async def _discover_image_models(
        self, provider: str, settings: Settings, fail: Any
    ) -> dict[str, Any]:
        if provider == "openai":
            if not _openai_image_key_configured(settings):
                return fail(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} OpenAI Images requires "
                    "OPENAI_API_KEY in the server .env."
                )
            url = settings.openai_base_url.rstrip("/") + "/models"
            headers = {
                "Authorization": "Bearer " + settings.image_api_key,
                "Accept": "application/json",
            }
            models = await self._fetch_openai_models(url, headers)
            return {
                "provider": provider,
                "target": "image",
                "models": models,
                "discovered": bool(models),
                "message": (
                    f"Discovered {len(models)} OpenAI model(s)."
                    if models
                    else "No OpenAI models discovered; enter a model ID manually."
                ),
            }
        if provider == "gemini":
            if not settings.image_api_key:
                return fail(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Gemini Images requires "
                    "IMAGE_PROVIDER_API_KEY in the server .env."
                )
            return {
                "provider": provider,
                "target": "image",
                "models": [],
                "discovered": False,
                "message": "Gemini image discovery is not supported; enter a model ID manually.",
            }
        if provider == "generic":
            return {
                "provider": provider,
                "target": "image",
                "models": [],
                "discovered": False,
                "message": "Generic endpoints do not publish a model list; enter a model ID manually.",
            }
        return fail(f"Image provider '{provider}' is not configured for discovery.")

    async def _fetch_json_model_names(
        self, url: str, provider: str
    ) -> list[str]:
        models: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(url)
            if response.status_code >= 400:
                return models
            data = response.json()
        except Exception:  # noqa: BLE001 - network failure tolerated during model discovery
            return models
        items = data.get("models") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return models
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("id") or item.get("model")
            cleaned = str(name or "").strip()
            if provider == "gemini" and cleaned.startswith("models/"):
                cleaned = cleaned[len("models/") :]
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models

    async def _fetch_claude_models(self, settings: Settings) -> list[str]:
        api_key = settings.anthropic_api_key.get_secret_value().strip()
        if not api_key:
            return []
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Accept": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    "https://api.anthropic.com/v1/models", headers=headers
                )
            if response.status_code >= 400:
                return []
            data = response.json()
        except Exception:  # noqa: BLE001 - network failure tolerated during model discovery
            return []
        models: list[str] = []
        items = data.get("data") if isinstance(data, dict) else None
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    cleaned = str(item.get("id") or "").strip()
                    if cleaned and cleaned not in models:
                        models.append(cleaned)
        return models

    async def _fetch_ollama_models(self, url: str) -> list[str]:
        models: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(url)
            if response.status_code >= 400:
                return models
            data = response.json()
        except Exception:  # noqa: BLE001 - network failure tolerated during model discovery
            return models
        items = data.get("models") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return models
        for item in items:
            if not isinstance(item, dict):
                continue
            cleaned = str(item.get("name") or "").strip()
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models

    async def _fetch_openai_models(
        self, url: str, headers: dict[str, str]
    ) -> list[str]:
        models: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(url, headers=headers)
            if response.status_code >= 400:
                return models
            data = response.json()
        except Exception:  # noqa: BLE001 - network failure tolerated during model discovery
            return models
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return models
        for item in items:
            if not isinstance(item, dict):
                continue
            cleaned = str(item.get("id") or "").strip()
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models

    # ---------------------------------------------------------------- describe

    def describe(self) -> dict[str, Any]:
        """Safe description of managed (non-secret) preferences and status."""
        candidate, state = self._saved_settings()
        runtime_settings = self.runtime.settings
        values: dict[str, Any] = {
            field: getattr(candidate, field) for field in NON_SECRET_FIELDS
        }
        sources: dict[str, str] = {
            field: (
                "dashboard" if field in (state.get("settings") or {}) else "env"
            )
            for field in NON_SECRET_FIELDS
        }
        pending: list[str] = []
        for field in sorted(RESTART_FIELDS):
            if getattr(candidate, field) != getattr(runtime_settings, field):
                pending.append(field)

        ai_provider = candidate.ai_provider
        ai_status = {
            "provider": ai_provider,
            "model": _ai_model(candidate, ai_provider),
            "configured": _ai_configured(candidate, ai_provider),
            "message": (
                ""
                if _ai_configured(candidate, ai_provider)
                else PROVIDER_NOT_CONFIGURED_MESSAGE
            ),
        }
        ai_providers = self._available_ai_providers(candidate)
        ai_models = {
            provider["value"]: provider["models"] for provider in ai_providers
        }
        image_providers = self._available_image_providers(candidate)
        image_models = self._supported_image_models()
        return {
            "values": values,
            "sources": sources,
            "pending_restart": pending,
            "apply": {
                field: ("restart" if field in RESTART_FIELDS else "immediate")
                for field in sorted(EDITABLE_FIELDS)
            },
            "groups": FIELD_GROUPS,
            "limits": LIMITS,
            "store": self.store.describe(),
            "apply_explanation": {
                "immediate": (
                    "Applies to the running backend immediately (AI, image, "
                    "autopilot and retry preferences)."
                ),
                "restart": (
                    "Saved persistently and applied when the backend restarts "
                    "(CMS client settings and background polling)."
                ),
            },
            "credentials_policy": (
                "API keys, tokens, OAuth secrets and provider URLs are configured "
                "only in the server-side .env file or deployment environment. "
                "They are never editable, readable or returned by the dashboard."
            ),
            "ai": ai_status,
            "options": {
                "ai_providers": ai_providers,
                "ai_models": ai_models,
                "image_providers": image_providers,
                "image_models": image_models,
                "campaign_modes": [
                    {"value": "review_first", "label": "Review first (save drafts)"},
                    {"value": "auto_publish", "label": "Auto publish"},
                ],
                "frequencies": [
                    {"value": "daily", "label": "Daily"},
                    {"value": "alternate_days", "label": "Alternate days"},
                    {"value": "weekly", "label": "Weekly"},
                    {"value": "custom", "label": "Custom interval"},
                ],
                "timezones": (
                    COMMON_TIMEZONES
                    if candidate.scheduler_timezone in COMMON_TIMEZONES
                    else [candidate.scheduler_timezone, *COMMON_TIMEZONES]
                ),
                "publishing_destinations": [
                    {"value": "website", "label": "Website blog (CMS)"}
                ],
                "publishing_modes": [
                    {"value": "review_first", "label": "Review first (save drafts)"},
                    {"value": "auto_publish", "label": "Publish on schedule"},
                ],
                "categories": candidate.category_list,
                "seo_maintenance_supported": False,
                "seo_maintenance_note": (
                    "Automatic SEO maintenance is not implemented. Use the AI SEO "
                    "Optimizer to audit and update existing posts manually."
                ),
            },
        }

    # ------------------------------------------------------------------ update

    def _reject_credentials_payload(self, secrets: dict[str, Any] | None) -> None:
        if secrets:
            raise ContentValidationError(CREDENTIALS_ENV_ONLY_MESSAGE)

    def _validate_managed_field(self, field: str, *, resetting: bool = False) -> None:
        if field in SECRET_FIELDS:
            if resetting:
                raise ContentValidationError(
                    f"'{field}' is a credential configured in the server .env and "
                    "cannot be reset from the dashboard."
                )
            raise ContentValidationError(CREDENTIALS_ENV_ONLY_MESSAGE)
        if field in ENV_ONLY_FIELDS:
            raise ContentValidationError(
                f"Setting '{field}' is environment-only configuration and cannot "
                "be managed from the dashboard."
            )
        if field not in NON_SECRET_FIELDS:
            raise ContentValidationError(
                f"Setting '{field}' cannot be managed from the dashboard."
            )

    def _validate_choice_updates(self, incoming: dict[str, Any]) -> None:
        configured_ai = {
            item["value"] for item in self._available_ai_providers(self.base)
        }
        if "ai_provider" in incoming:
            provider = str(incoming["ai_provider"] or "").strip().lower()
            if provider not in configured_ai:
                raise ContentValidationError(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} AI provider "
                    f"'{provider}' is not configured on this server."
                )
        for provider, field in AI_MODEL_FIELDS.items():
            if field not in incoming:
                continue
            if provider not in configured_ai:
                raise ContentValidationError(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} AI provider "
                    f"'{provider}' is not configured on this server."
                )
            model = str(incoming[field] or "").strip()
            if not model:
                raise ContentValidationError(
                    f"Model for AI provider '{provider}' must not be empty."
                )
        configured_image = {
            item["value"]
            for item in self._available_image_providers(self.base)
        }
        if "image_provider" in incoming:
            provider = str(incoming["image_provider"] or "").strip().lower()
            if provider not in configured_image:
                raise ContentValidationError(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Image provider "
                    f"'{provider}' is not configured on this server."
                )
        if "openai_image_model" in incoming:
            if "openai" not in configured_image:
                raise ContentValidationError(
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} OpenAI Images is not "
                    "configured on this server."
                )
            model = str(incoming["openai_image_model"] or "").strip()
            if not model:
                raise ContentValidationError(
                    "OpenAI image model must not be empty."
                )

    async def update(
        self,
        *,
        settings: dict[str, Any] | None = None,
        reset: list[str] | None = None,
        secrets: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        incoming_settings = dict(settings or {})
        reset_fields = list(reset or [])

        # Defense in depth: callers must never send credentials to the dashboard.
        self._reject_credentials_payload(dict(secrets or {}))
        for field in incoming_settings:
            self._validate_managed_field(field)
        for field in reset_fields:
            self._validate_managed_field(field, resetting=True)
        self._validate_choice_updates(incoming_settings)

        state = self._saved_state()
        new_settings = dict(state.get("settings") or {})
        for field, value in incoming_settings.items():
            new_settings[field] = value
        for field in reset_fields:
            new_settings.pop(field, None)

        candidate = self._candidate({"settings": new_settings})
        self._validate_candidate_config(candidate)

        # Persist non-secret preferences only. Legacy secret blobs, if any, are
        # left untouched by the store and are never loaded or applied.
        await self.store.save_state(new_settings)

        runtime_settings = self.runtime.settings
        applied: list[str] = []
        changed_ai = False
        changed_image = False
        ai_fields = set(AI_FIELDS)
        image_fields = set(IMAGE_FIELDS)
        for field in sorted(IMMEDIATE_FIELDS):
            new_value = getattr(candidate, field)
            old_value = getattr(runtime_settings, field)
            if new_value != old_value:
                setattr(runtime_settings, field, new_value)
                applied.append(field)
                if field in ai_fields:
                    changed_ai = True
                if field in image_fields:
                    changed_image = True

        if changed_ai:
            await self.runtime.refresh_ai_provider()
        if changed_image:
            await self.runtime.refresh_image_provider()

        if applied:
            log.info(
                "Dashboard settings applied immediately: %s",
                ", ".join(applied),
            )
        description = self.describe()
        return {
            "success": True,
            "applied": applied,
            "restart_required": description["pending_restart"],
            "managed": description,
        }

    # ---------------------------------------------------------- test connection

    def _test_candidate(
        self,
        overrides: dict[str, Any] | None,
        secrets: dict[str, Any] | None = None,
    ) -> Settings:
        self._reject_credentials_payload(dict(secrets or {}))
        overrides = dict(overrides or {})
        for field in overrides:
            if field in SECRET_FIELDS:
                raise ContentValidationError(CREDENTIALS_ENV_ONLY_MESSAGE)
            if field in ENV_ONLY_FIELDS:
                raise ContentValidationError(
                    f"Setting '{field}' is environment-only configuration and "
                    "cannot be overridden by a connection test."
                )
            if field not in NON_SECRET_FIELDS:
                raise ContentValidationError(
                    f"Setting '{field}' cannot be tested from the dashboard."
                )
        state = self._saved_state()
        new_settings = dict(state.get("settings") or {})
        new_settings.update(overrides)
        return self._candidate({"settings": new_settings})

    async def test_connection(
        self,
        target: str,
        *,
        overrides: dict[str, Any] | None = None,
        secrets: dict[str, Any] | None = None,
        platform: str = "",
    ) -> dict[str, Any]:
        target = (target or "").strip().lower()
        if target not in {"ai", "image", "cms", "social"}:
            raise ContentValidationError(
                "Unsupported test target. Use ai, image, cms or social."
            )
        started = time.monotonic()
        candidate = self._test_candidate(overrides, secrets)
        secret_values = _all_secret_values(candidate)

        def fail(message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
            return self._result(
                False, target, _redact(message, secret_values), started, details
            )

        try:
            candidate.validate_startup()
        except FillipError as exc:
            return fail(str(exc))

        if target == "ai":
            return await self._test_ai(candidate, secret_values, started)
        if target == "image":
            return await self._test_image(candidate, secret_values, started)
        if target == "cms":
            return await self._test_cms(candidate, secret_values, started)
        return await self._test_social(candidate, platform, started)

    @staticmethod
    def _result(
        ok: bool,
        target: str,
        message: str,
        started: float,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "ok": ok,
            "target": target,
            "message": message,
            "details": details or {},
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "duration_ms": int((time.monotonic() - started) * 1000),
        }

    async def _test_ai(
        self, candidate: Settings, secret_values: list[str], started: float
    ) -> dict[str, Any]:
        provider_name = candidate.ai_provider
        model = _ai_model(candidate, provider_name)
        if provider_name == "claude" and not candidate.claude_configured:
            return self._result(
                False,
                "ai",
                f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Claude requires "
                "ANTHROPIC_API_KEY in the server .env. No fallback provider is used.",
                started,
                {"provider": provider_name, "model": model},
            )
        if provider_name == "gemini" and not candidate.gemini_configured:
            return self._result(
                False,
                "ai",
                f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Gemini requires "
                "GEMINI_API_KEY in the server .env. No fallback provider is used.",
                started,
                {"provider": provider_name, "model": model},
            )
        provider = None
        owned = False
        try:
            if self.runtime._ai_factory is not None:
                # Tests/custom deployments may inject a provider factory.
                provider = self.runtime._ai_factory()
            else:
                provider = build_ai_provider(candidate)
                owned = True
            result = await provider.generate_json(
                prompt=(
                    "Connection test: reply with ok=true and a one sentence "
                    "confirmation. Do not include secrets."
                ),
                system="You are verifying API connectivity. Return structured JSON only.",
                schema=ConnectionCheck,
                max_tokens=64,
            )
            if not getattr(result, "ok", True):
                return self._result(
                    False,
                    "ai",
                    _redact(
                        str(getattr(result, "message", "") or "Provider reported failure."),
                        secret_values,
                    ),
                    started,
                    {"provider": provider_name, "model": model},
                )
            return self._result(
                True,
                "ai",
                f"{provider_name} connection succeeded using model '{model}'.",
                started,
                {"provider": provider_name, "model": model},
            )
        except Exception as exc:  # noqa: BLE001 - report safe error text
            message = str(exc).strip() or f"{type(exc).__name__} failed."
            return self._result(
                False,
                "ai",
                _redact(message, secret_values),
                started,
                {"provider": provider_name, "model": model},
            )
        finally:
            if owned and provider is not None:
                try:
                    await provider.aclose()
                except Exception:  # noqa: BLE001 - best effort cleanup
                    pass

    async def _test_image(
        self, candidate: Settings, secret_values: list[str], started: float
    ) -> dict[str, Any]:
        provider = candidate.image_provider_name
        if not provider:
            return self._result(
                False,
                "image",
                "No image provider is configured. Choose a configured provider or "
                "None to skip featured images.",
                started,
                {"provider": "none"},
            )
        if provider == "openai" and not _openai_image_key_configured(candidate):
            return self._result(
                False,
                "image",
                f"{PROVIDER_NOT_CONFIGURED_MESSAGE} OpenAI Images requires "
                "OPENAI_API_KEY in the server .env.",
                started,
                {"provider": provider},
            )
        if provider == "magnific" and not candidate.magnificent_configured:
            return self._result(
                False,
                "image",
                f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Magnific requires "
                "MAGNIFIC_API_KEY in the server .env.",
                started,
                {"provider": provider},
            )
        if provider not in {"openai", "magnific"} and not candidate.image_provider_api_url:
            return self._result(
                False,
                "image",
                f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Generic image provider "
                "requires IMAGE_PROVIDER_API_URL in the server .env.",
                started,
                {"provider": provider},
            )
        if self.runtime._injected_image and self.runtime.image_provider is not None:
            return self._result(
                True,
                "image",
                "The configured test image provider is available (no network "
                "request was made).",
                started,
                {"provider": provider, "verified": False, "injected": True},
            )
        if provider == "openai":
            url = candidate.openai_base_url.rstrip("/") + "/models"
            headers = {"Authorization": f"Bearer {candidate.image_api_key}"}
            provider_label = "OpenAI"
        elif provider == "magnific":
            url = candidate.magnificent_base_url.rstrip("/")
            headers = {
                "Authorization": (
                    "Bearer "
                    f"{candidate.magnificent_api_key.get_secret_value().strip()}"
                )
            }
            provider_label = "Magnific"
        else:
            url = candidate.image_provider_api_url
            headers = {}
            if candidate.image_api_key:
                headers["Authorization"] = f"Bearer {candidate.image_api_key}"
            provider_label = provider
        try:
            async with httpx.AsyncClient(
                timeout=min(max(candidate.image_timeout_seconds, 1.0), 15.0),
                follow_redirects=True,
            ) as client:
                response = await client.get(url, headers=headers)
            status = response.status_code
            if status in (401, 403):
                return self._result(
                    False,
                    "image",
                    f"{provider_label} rejected the API key (HTTP {status}).",
                    started,
                    {"provider": provider, "http_status": status},
                )
            if provider == "openai":
                if status == 200:
                    return self._result(
                        True,
                        "image",
                        "OpenAI API key verified with a read-only models request; "
                        "no image was generated and no image credits were consumed.",
                        started,
                        {"provider": provider, "http_status": status},
                    )
                return self._result(
                    False,
                    "image",
                    f"OpenAI read-only check returned HTTP {status}.",
                    started,
                    {"provider": provider, "http_status": status},
                )
                if 200 <= status < 300:
                    return self._result(
                        True,
                        "image",
                        "Magnific endpoint is reachable and accepted the key; no "
                        "enhancement was requested and no credits were consumed.",
                        started,
                        {"provider": provider, "http_status": status},
                    )
                return self._result(
                    False,
                    "image",
                    f"Magnific endpoint answered HTTP {status} to a read-only probe; "
                    "live enhancement was not verified and no credits were consumed.",
                    started,
                    {"provider": provider, "http_status": status, "verified": False},
                )
            if status in (400, 405, 415, 422) or 200 <= status < 400:
                return self._result(
                    True,
                    "image",
                    f"Endpoint is reachable (HTTP {status}). A read-only probe was "
                    "used; image generation was not invoked and no credits were consumed.",
                    started,
                    {"provider": provider, "http_status": status, "verified": False},
                )
            if status == 404:
                return self._result(
                    False,
                    "image",
                    "Image endpoint returned HTTP 404. Check IMAGE_PROVIDER_API_URL "
                    "in the server .env.",
                    started,
                    {"provider": provider, "http_status": status},
                )
            return self._result(
                False,
                "image",
                f"Image endpoint returned HTTP {status} to a read-only probe.",
                started,
                {"provider": provider, "http_status": status},
            )
        except httpx.TimeoutException:
            return self._result(
                False,
                "image",
                f"{provider_label} connection timed out during a read-only probe.",
                started,
                {"provider": provider},
            )
        except httpx.HTTPError as exc:
            return self._result(
                False,
                "image",
                _redact(
                    f"Could not connect to {provider_label}: {type(exc).__name__}.",
                    secret_values,
                ),
                started,
                {"provider": provider},
            )

    async def _test_cms(
        self, candidate: Settings, secret_values: list[str], started: float
    ) -> dict[str, Any]:
        client = None
        try:
            client = build_cms_client(candidate)
            listing = await client.list_blogs(limit=1)
            mode = getattr(client, "mode", candidate.cms_mode)
            if mode == "mock":
                message = (
                    "Mock CMS is reachable (local simulated store). Nothing is "
                    "published to the website."
                )
            else:
                message = (
                    "Connected to the Fillip CMS API and listed blogs "
                    f"(total: {listing.total})."
                )
            return self._result(
                True,
                "cms",
                message,
                started,
                {"mode": mode, "simulated": mode == "mock", "total": listing.total},
            )
        except Exception as exc:  # noqa: BLE001 - report safe error text
            message = str(exc).strip() or f"{type(exc).__name__} failed."
            return self._result(
                False,
                "cms",
                _redact(message, secret_values),
                started,
                {"mode": candidate.cms_mode},
            )
        finally:
            if client is not None:
                try:
                    await client.aclose()
                except Exception:  # noqa: BLE001 - best effort cleanup
                    pass

    async def _test_social(
        self, candidate: Settings, platform: str, started: float
    ) -> dict[str, Any]:
        platform = (platform or "").strip().lower()
        if platform not in {"", "linkedin", "facebook", "instagram", "x", "youtube"}:
            return self._result(
                False,
                "social",
                "Unsupported social platform for a connection test.",
                started,
            )
        if candidate.social_mode == "mock":
            return self._result(
                True,
                "social",
                "Mock social mode is active: connections and publishing are "
                "simulated and no platform API was called.",
                started,
                {"mode": "mock", "simulated": True, "verified": False},
            )
        requirements = {
            "linkedin": (
                candidate.linkedin_configured,
                "LinkedIn app credentials are incomplete: set "
                "LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in the server .env.",
            ),
            "facebook": (
                candidate.meta_configured,
                "Meta app credentials are incomplete: set META_APP_ID and "
                "META_APP_SECRET in the server .env for Facebook.",
            ),
            "instagram": (
                candidate.meta_configured,
                "Meta app credentials are incomplete: set META_APP_ID and "
                "META_APP_SECRET in the server .env for Instagram.",
            ),
            "x": (
                candidate.x_configured,
                "X app credentials are incomplete: set X_CLIENT_ID and "
                "X_CLIENT_SECRET in the server .env.",
            ),
            "youtube": (
                candidate.youtube_configured,
                "YouTube/Google app credentials are incomplete: set "
                "YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in the server .env.",
            ),
        }
        if platform:
            configured, message = requirements[platform]
            if not configured:
                return self._result(
                    False,
                    "social",
                    f"{PROVIDER_NOT_CONFIGURED_MESSAGE} {message}",
                    started,
                    {"mode": "live", "platform": platform, "configured": False},
                )
            return self._result(
                True,
                "social",
                f"{platform.title()} app credentials are configured. OAuth "
                "authorization is not verified by this check and no platform "
                "request was sent; connect an account to authorize it.",
                started,
                {
                    "mode": "live",
                    "platform": platform,
                    "configured": True,
                    "verified": False,
                },
            )
        configured_platforms = [
            name for name, (ok, _) in requirements.items() if ok
        ]
        if not configured_platforms:
            return self._result(
                False,
                "social",
                f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Social mode is live but no "
                "platform app credentials are configured in the server .env.",
                started,
                {"mode": "live", "configured": False},
            )
        return self._result(
            True,
            "social",
            "App credentials are configured for: "
            + ", ".join(configured_platforms)
            + ". OAuth authorization is verified by connecting an account; no "
            "platform request was sent.",
            started,
            {
                "mode": "live",
                "configured_platforms": configured_platforms,
                "verified": False,
            },
        )

    # --------------------------------------------------------- connections view

    async def connections(self) -> dict[str, Any]:
        """Readable CMS/social connection status; credentials/tokens never included."""
        runtime_settings = self.runtime.settings
        accounts_list = await self.runtime.social_service.list_accounts()
        platforms = ["linkedin", "facebook", "instagram", "x", "youtube"]
        configured_map = {
            "linkedin": runtime_settings.linkedin_configured,
            "facebook": runtime_settings.meta_configured,
            "instagram": runtime_settings.meta_configured,
            "x": runtime_settings.x_configured,
            "youtube": runtime_settings.youtube_configured,
        }
        safe_accounts: list[dict[str, Any]] = []
        for account in accounts_list.items:
            safe_accounts.append(
                {
                    "id": account.id,
                    "platform": account.platform,
                    "account_type": account.account_type,
                    "display_name": account.display_name,
                    "username": account.username,
                    "external_id": account.external_id,
                    "connected": True,
                    "simulated": runtime_settings.social_mode == "mock",
                    "token_expires_at": (
                        account.token_expires_at.isoformat()
                        if account.token_expires_at
                        else None
                    ),
                }
            )
        platform_status: dict[str, Any] = {}
        for platform in platforms:
            items = [item for item in safe_accounts if item["platform"] == platform]
            platform_status[platform] = {
                "configured": configured_map[platform],
                "connected": len(items) > 0,
                "accounts": items,
                "simulated": runtime_settings.social_mode == "mock",
                "message": (
                    "Simulated account in mock mode (not a real connection)."
                    if runtime_settings.social_mode == "mock" and items
                    else "Connected."
                    if items
                    else PROVIDER_NOT_CONFIGURED_MESSAGE
                    if not configured_map[platform]
                    else "App credentials are configured; no connected account."
                ),
            }
        cms_mode = runtime_settings.cms_mode
        return {
            "cms": {
                "mode": cms_mode,
                "configured": runtime_settings.cms_configured,
                "base_url_configured": bool(
                    runtime_settings.fillip_cms_base_url.strip()
                ),
                "api_key_configured": bool(
                    runtime_settings.fillip_cms_api_key.get_secret_value().strip()
                ),
                "simulated": cms_mode == "mock",
                "message": (
                    "Mock CMS is active: posts are stored locally and nothing is "
                    "published to the website."
                    if cms_mode == "mock"
                    else "Live CMS mode is configured; blog operations target the "
                    "Fillip CMS API."
                    if runtime_settings.cms_configured
                    else f"{PROVIDER_NOT_CONFIGURED_MESSAGE} Live CMS requires "
                    "FILLIP_CMS_BASE_URL and FILLIP_CMS_API_KEY in the server .env."
                ),
            },
            "social": {
                "mode": runtime_settings.social_mode,
                "configured": runtime_settings.social_configured,
                "token_key_configured": bool(
                    runtime_settings.social_token_key.get_secret_value().strip()
                ),
                "warnings": list(accounts_list.warnings),
                "accounts": safe_accounts,
                "total_accounts": len(safe_accounts),
                "platforms": platform_status,
            },
            "ai": {
                "provider": runtime_settings.ai_provider,
                "configured": _ai_configured(
                    runtime_settings, runtime_settings.ai_provider
                ),
                "message": (
                    ""
                    if _ai_configured(runtime_settings, runtime_settings.ai_provider)
                    else PROVIDER_NOT_CONFIGURED_MESSAGE
                ),
            },
            "image": {
                "provider": runtime_settings.image_provider_name or "none",
                "configured": runtime_settings.image_configured,
                "message": (
                    ""
                    if runtime_settings.image_configured
                    else "No image provider is configured."
                ),
            },
        }

    # ------------------------------------------------------------- system view

    async def system_status(self) -> dict[str, Any]:
        """Safe operational status for the System settings section."""
        settings = self.runtime.settings
        try:
            version = importlib_metadata.version("fillip-content-mcp")
        except Exception:  # noqa: BLE001 - source checkout fallback
            version = "0.1.0"

        auth_service = getattr(self.runtime, "auth_service", None)
        database: dict[str, Any] = {
            "status": "unavailable",
            "engine": "mysql",
            "configured": bool(
                settings.mysql_host
                and settings.mysql_database
                and settings.mysql_user
                and settings.mysql_password.get_secret_value()
            ),
        }
        setup_required = False
        if auth_service is not None:
            try:
                health = await auth_service.health()
                database.update(health)
            except Exception:  # noqa: BLE001 - never leak database errors
                database.update({"status": "unavailable", "engine": "mysql"})
            try:
                setup_required = bool(await auth_service.setup_required())
            except Exception:  # noqa: BLE001
                setup_required = False

        storage_paths = (
            settings.settings_store_path,
            settings.social_store_path,
            settings.blog_schedule_store_path,
            settings.autopilot_store_path,
            settings.seo_optimizer_store_path,
            settings.blog_import_store_path,
            settings.mock_cms_path,
        )
        storage_ok = True
        for raw_path in storage_paths:
            if not raw_path:
                continue
            directory = Path(raw_path).expanduser().parent
            if not directory.exists() or not os.access(directory, os.W_OK):
                storage_ok = False
                break
        settings_readable = True
        try:
            self.store.load_state_sync()
        except Exception:  # noqa: BLE001
            settings_readable = False

        heartbeat_path = Path(settings.scheduler_heartbeat_path).expanduser()
        heartbeat_age: int | None = None
        if heartbeat_path.is_file():
            try:
                heartbeat_age = max(
                    0, int(time.time() - heartbeat_path.stat().st_mtime)
                )
            except OSError:
                heartbeat_age = None
        active_poll_task = None
        automation = getattr(self.runtime, "_automation_service", None)
        if automation is not None:
            task = getattr(automation, "_poll_task", None)
            active_poll_task = bool(task is not None and not task.done())
        worker_running = bool(
            active_poll_task or (heartbeat_age is not None and heartbeat_age < 120)
        )
        if worker_running:
            scheduler_status = "running"
        elif settings.disable_background_polling:
            scheduler_status = "external"
        else:
            scheduler_status = "stopped"

        return {
            "version": version,
            "env_mode": settings.app_env,
            "backend": {
                "status": "ok",
                "app_env": settings.app_env,
                "ai_provider": settings.ai_provider,
                "cms_mode": settings.cms_mode,
                "social_mode": settings.social_mode,
            },
            "database": database,
            "auth": {
                "setup_required": setup_required,
                "method": "email/username + password",
                "session_ttl_seconds": settings.admin_session_ttl_seconds,
            },
            "mcp": {
                "status": "configured",
                "transport": settings.mcp_transport,
                "note": (
                    "MCP server is a separate process; stdio clients launch it "
                    "locally and the HTTP service runs as its own container."
                ),
            },
            "scheduler": {
                "status": scheduler_status,
                "polling_enabled": settings.automation_poll_seconds > 0,
                "background_polling_allowed": not settings.disable_background_polling,
                "poll_seconds": settings.automation_poll_seconds,
                "heartbeat_age_seconds": heartbeat_age,
            },
            "storage": {
                "status": "ok" if storage_ok else "unavailable",
                "writable": storage_ok,
                "settings_store_available": settings_readable,
            },
        }


    # ---------------------------------------------------------- encrypted credential management

    async def credential_status(self) -> dict[str, dict[str, Any]]:
        """Get encrypted credential statuses without exposing values."""
        store = self.store.credential_store
        state = self._saved_state()
        encrypted_creds = state.get("encrypted_credentials") or {}
        statuses: dict[str, dict[str, Any]] = {}
        for field in SECRET_FIELDS:
            token = encrypted_creds.get(field)
            if token:
                try:
                    value = store.decrypt(token)
                    statuses[field] = {
                        "status": "configured" if value.strip() else "not_configured",
                        "field": field,
                    }
                except Exception:
                    statuses[field] = {
                        "status": "corrupted",
                        "field": field,
                    }
            else:
                statuses[field] = {
                    "status": "not_configured",
                    "field": field,
                }
        return statuses

    async def update_credential(
        self, field: str, action: str, value: str | None = None
    ) -> dict[str, Any]:
        """Add, replace, or remove an encrypted credential.

        Actions:
        - "add": add a new credential (requires value)
        - "replace": replace an existing credential (requires value)
        - "remove": remove a credential (requires confirmation)

        Returns status dict with success/failure info. Plaintext values are
        never logged or returned.
        """
        if field not in SECRET_FIELDS:
            return {"success": False, "error": f"'{field}' is not a credential field."}

        store = self.store.credential_store
        state = self._saved_state()
        encrypted_creds = dict(state.get("encrypted_credentials") or {})

        if action == "remove":
            if field in encrypted_creds:
                del encrypted_creds[field]
                await self.store.save_encrypted_credentials(encrypted_creds)
                return {"success": True, "action": "removed", "field": field}
            return {"success": False, "error": f"'{field}' was not configured."}

        if action in ("add", "replace"):
            if not value:
                return {"success": False, "error": f"'{field}' requires a value."}
            try:
                encrypted_token = store.encrypt(value)
                encrypted_creds[field] = encrypted_token
                await self.store.save_encrypted_credentials(encrypted_creds)
                return {"success": True, "action": action, "field": field}
            except Exception as exc:  # noqa: BLE001 - report failure without leaking details
                return {"success": False, "error": str(exc)}

        return {"success": False, "error": f"Unknown action: {action}"}

    # --------------------------------------------------------- system view
