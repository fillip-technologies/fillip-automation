"""Settings & integrations REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fillip_content.config.settings import _ENV_FILES, _PROJECT_ROOT, Settings
from fillip_content.container import Runtime
from fillip_content.services.settings_service import (
    CREDENTIALS_ENV_ONLY_MESSAGE,
    SECRET_FIELDS,
    PROVIDER_NOT_CONFIGURED_MESSAGE,
)

from .deps import get_runtime

router = APIRouter(tags=["settings"])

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


def _get_settings(runtime: Runtime) -> Settings:
    return runtime.settings


def _ai_model(settings: Settings) -> str:
    if settings.ai_provider == "claude":
        return settings.anthropic_model
    if settings.ai_provider == "gemini":
        return settings.gemini_model
    return settings.ollama_model


def _ai_configured(settings: Settings) -> bool:
    if settings.ai_provider == "claude":
        return settings.claude_configured
    if settings.ai_provider == "gemini":
        return settings.gemini_configured
    return bool(settings.ollama_base_url.strip())


def _social_safe(settings: Settings) -> dict:
    return {
        "mode": settings.social_mode,
        "configured": settings.social_configured,
        "token_key_configured": bool(
            settings.social_token_key.get_secret_value().strip()
        ),
        "redirect_uris": {
            "linkedin": settings.linkedin_redirect_uri,
            "facebook": settings.meta_redirect_uri,
            "instagram": settings.meta_redirect_uri,
            "x": settings.x_redirect_uri,
            "youtube": settings.youtube_redirect_uri,
        },
        "platforms_configured": {
            "linkedin": settings.linkedin_configured,
            "meta": settings.meta_configured,
            "x": settings.x_configured,
            "youtube": settings.youtube_configured,
            "facebook": settings.meta_configured,
            "instagram": settings.meta_configured,
        },
    }


def _cms_safe(settings: Settings) -> dict:
    return {
        "mode": settings.cms_mode,
        "configured": settings.cms_configured,
        "base_url_configured": bool(settings.fillip_cms_base_url.strip()),
        "api_key_configured": bool(
            settings.fillip_cms_api_key.get_secret_value().strip()
        ),
        "mode_warning": (
            "Mock CMS stores posts locally; nothing is published to the website."
            if settings.cms_mode == "mock"
            else "Live CMS targets the Fillip website Blog API; the API must be deployed and reachable."
        ),
    }


def _image_safe(settings: Settings) -> dict:
    return {
        "provider": settings.image_provider_name or "none",
        "provider_name": settings.image_provider_name,
        "configured": settings.image_configured,
        "magnificent_configured": settings.magnificent_configured,
        "api_key_configured": bool(settings.image_api_key),
        "note": (
            "Featured images are optional; generation is skipped when no image "
            "provider is configured."
            if not settings.image_configured
            else "Featured image generation is configured."
        ),
    }


def _env_reference(settings: Settings) -> list[dict]:
    """Safe env reference: names, plain-language purpose, configured flags only."""
    return [
        {
            "name": "AI_PROVIDER",
            "description": "AI provider: claude, gemini or ollama (no silent fallback)",
            "value": settings.ai_provider,
            "configured": True,
            "secret": False,
        },
        {
            "name": "ANTHROPIC_API_KEY",
            "description": "Claude API key (production provider)",
            "configured": settings.claude_configured,
            "secret": True,
        },
        {
            "name": "GEMINI_API_KEY",
            "description": "Gemini API key (development provider)",
            "configured": settings.gemini_configured,
            "secret": True,
        },
        {
            "name": "OLLAMA_BASE_URL",
            "description": "Local Ollama server URL",
            "value": settings.ollama_base_url,
            "configured": bool(settings.ollama_base_url.strip()),
            "secret": False,
        },
        {
            "name": "CMS_MODE",
            "description": "mock (local simulated) or live (Fillip CMS API)",
            "value": settings.cms_mode,
            "configured": True,
            "secret": False,
        },
        {
            "name": "FILLIP_CMS_BASE_URL",
            "description": "CMS API base URL when CMS_MODE=live",
            "value": settings.fillip_cms_base_url,
            "configured": bool(settings.fillip_cms_base_url.strip()),
            "secret": False,
        },
        {
            "name": "FILLIP_CMS_API_KEY",
            "description": "CMS API key when CMS_MODE=live",
            "configured": bool(settings.fillip_cms_api_key.get_secret_value().strip()),
            "secret": True,
        },
        {
            "name": "SOCIAL_MODE",
            "description": "mock (simulated) or live (real platform APIs)",
            "value": settings.social_mode,
            "configured": True,
            "secret": False,
        },
        {
            "name": "SOCIAL_TOKEN_KEY",
            "description": "Encryption key for stored OAuth tokens",
            "configured": bool(settings.social_token_key.get_secret_value().strip()),
            "secret": True,
        },
        {
            "name": "LINKEDIN_CLIENT_ID / SECRET",
            "description": "LinkedIn OAuth app credentials (live mode)",
            "configured": settings.linkedin_configured,
            "secret": True,
        },
        {
            "name": "META_APP_ID / SECRET",
            "description": "Meta app credentials for Facebook Pages and Instagram (live mode)",
            "configured": settings.meta_configured,
            "secret": True,
        },
        {
            "name": "X_CLIENT_ID / SECRET",
            "description": "X OAuth 2.0 app credentials (live mode)",
            "configured": settings.x_configured,
            "secret": True,
        },
        {
            "name": "YOUTUBE_CLIENT_ID / SECRET",
            "description": "Google/YouTube OAuth app credentials (live mode)",
            "configured": settings.youtube_configured,
            "secret": True,
        },
        {
            "name": "IMAGE_PROVIDER",
            "description": "Optional image provider (for example openai or generic)",
            "value": settings.image_provider_name,
            "configured": settings.image_configured,
            "secret": False,
        },
        {
            "name": "OPENAI_API_KEY / IMAGE_PROVIDER_API_KEY",
            "description": "Image provider API credentials",
            "configured": bool(settings.image_api_key),
            "secret": True,
        },
        {
            "name": "RESEARCH_PROVIDER / RESEARCH_API_URL",
            "description": "Optional external topic research source",
            "configured": settings.research_configured,
            "secret": False,
        },
        {
            "name": "SCHEDULER_TIMEZONE",
            "description": "Default timezone for scheduled publication",
            "value": settings.scheduler_timezone,
            "configured": True,
            "secret": False,
        },
        {
            "name": "AUTOMATION_POLL_SECONDS",
            "description": "Background scheduler poll interval (0 = manual/due processing only)",
            "value": settings.automation_poll_seconds,
            "configured": True,
            "secret": False,
        },
        {
            "name": "AUTOMATION_MAX_ATTEMPTS",
            "description": "Maximum retries for temporary publishing failures",
            "value": settings.automation_max_attempts,
            "configured": True,
            "secret": False,
        },
        {
            "name": "BLOG_IMPORT_DIR",
            "description": "Server folder used for Markdown/TXT import",
            "value": settings.blog_import_dir,
            "configured": True,
            "secret": False,
        },
    ]


@router.get("", summary="Get dashboard settings overview (safe, no secrets)")
async def settings_overview(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Get grouped settings for non-technical and advanced views."""
    settings = _get_settings(runtime)
    social = _social_safe(settings)
    cms = _cms_safe(settings)
    image = _image_safe(settings)
    return {
        "app_env": settings.app_env,
        "ai_provider": settings.ai_provider,
        "ai_model": _ai_model(settings),
        "ai_configured": _ai_configured(settings),
        "cms_mode": settings.cms_mode,
        "cms_configured": settings.cms_configured,
        "social_mode": settings.social_mode,
        "social_configured": settings.social_configured,
        "research_configured": settings.research_configured,
        "image_configured": settings.image_configured,
        "image_provider_name": settings.image_provider_name,
        "magnificent_configured": settings.magnificent_configured,
        "category_list": settings.category_list,
        "default_language": settings.default_language,
        "company_name": settings.company_name,
        "company_author_name": settings.company_author_name,
        "scheduler_timezone": settings.scheduler_timezone,
        "timezone": {
            "default": settings.scheduler_timezone,
            "options": (
                COMMON_TIMEZONES
                if settings.scheduler_timezone in COMMON_TIMEZONES
                else [settings.scheduler_timezone, *COMMON_TIMEZONES]
            ),
        },
        "automation_poll_seconds": settings.automation_poll_seconds,
        "automation_max_attempts": settings.automation_max_attempts,
        "blog_import_dir": settings.blog_import_dir,
        "blog_schedule_retry_base_seconds": settings.blog_schedule_retry_base_seconds,
        "blog_schedule_retry_max_seconds": settings.blog_schedule_retry_max_seconds,
        "startup_warnings": settings.startup_warnings(),
        "ai": {
            "provider": settings.ai_provider,
            "model": _ai_model(settings),
            "configured": _ai_configured(settings),
            "message": (
                ""
                if _ai_configured(settings)
                else PROVIDER_NOT_CONFIGURED_MESSAGE
            ),
        },
        "image": image,
        "cms": cms,
        "social": social,
        "automation": {
            "poll_seconds": settings.automation_poll_seconds,
            "max_attempts": settings.automation_max_attempts,
            "timezone": settings.scheduler_timezone,
            "polling_enabled": settings.automation_poll_seconds > 0,
            "retry_base_seconds": settings.blog_schedule_retry_base_seconds,
            "retry_max_seconds": settings.blog_schedule_retry_max_seconds,
        },
        "advanced": {
            "project_root": str(_PROJECT_ROOT),
            "env_files": [str(path) for path in _ENV_FILES],
            "settings": {
                "app_env": settings.app_env,
                "ai_provider": settings.ai_provider,
                "ai_model": _ai_model(settings),
                "cms_mode": settings.cms_mode,
                "social_mode": settings.social_mode,
                "default_language": settings.default_language,
                "scheduler_timezone": settings.scheduler_timezone,
                "automation_poll_seconds": settings.automation_poll_seconds,
                "automation_max_attempts": settings.automation_max_attempts,
                "blog_import_dir": settings.blog_import_dir,
                "mock_cms_path": settings.mock_cms_path,
                "social_store_path": settings.social_store_path,
                "blog_import_store_path": settings.blog_import_store_path,
                "blog_schedule_store_path": settings.blog_schedule_store_path,
            },
            "env_reference": _env_reference(settings),
        },
    }


@router.get("/ai", summary="Get AI provider status")
async def ai_status(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Get AI provider configuration status (no secrets)."""
    settings = _get_settings(runtime)
    return {
        "provider": settings.ai_provider,
        "model": _ai_model(settings),
        "configured": _ai_configured(settings),
    }


@router.get("/cms", summary="Get CMS configuration status")
async def cms_status(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Get CMS configuration status (without revealing secrets)."""
    return _cms_safe(_get_settings(runtime))


@router.get("/social", summary="Get social integration status")
async def social_status(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Get social integration configuration status (without revealing secrets)."""
    return _social_safe(_get_settings(runtime))


@router.get("/integrations", summary="Get integration status overview")
async def integrations_status(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Get overall integration status without revealing secrets."""
    settings = _get_settings(runtime)
    return {
        "ai_provider": settings.ai_provider,
        "ai_configured": _ai_configured(settings),
        "cms_mode": settings.cms_mode,
        "cms_configured": settings.cms_configured,
        "social_mode": settings.social_mode,
        "social_configured": settings.social_configured,
        "research_configured": settings.research_configured,
        "image_configured": settings.image_configured,
        "image_provider_name": settings.image_provider_name,
        "autopilot_enabled": settings.autopilot_enabled,
        "startup_warnings": settings.startup_warnings(),
    }


# ------------------------------------------------ editable centralized settings


class ManagedSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Any] = Field(default_factory=dict)
    reset: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def _reject_secret_payloads(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "secrets" in data:
                raise ValueError(CREDENTIALS_ENV_ONLY_MESSAGE)
            for key in data:
                if key in SECRET_FIELDS:
                    raise ValueError(CREDENTIALS_ENV_ONLY_MESSAGE)
        return data


class TestConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = Field(pattern="^(ai|image|cms|social)$")
    platform: str = Field(default="", max_length=40)
    overrides: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _reject_secret_payloads(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "secrets" in data:
                raise ValueError(CREDENTIALS_ENV_ONLY_MESSAGE)
            for key in data:
                if key in SECRET_FIELDS:
                    raise ValueError(CREDENTIALS_ENV_ONLY_MESSAGE)
        return data


class RefreshModelsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(max_length=40)
    target: str = Field(pattern="^(ai|image)$", default="ai")


@router.get(
    "/managed",
    summary="Get editable settings, sources and pending restart state (no secrets)",
)
async def managed_settings(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Safe editable settings state; secret values are never returned."""
    return runtime.settings_service.describe()


@router.put(
    "/managed",
    summary="Validate, persist and apply non-secret dashboard preferences",
)
async def update_managed_settings(
    runtime: Runtime = Depends(get_runtime),
    payload: ManagedSettingsUpdate = Body(...),
) -> dict:
    """Persist non-secret overrides only; credentials are rejected; .env is never edited."""
    return await runtime.settings_service.update(
        settings=payload.settings,
        reset=payload.reset,
    )


@router.post(
    "/test-connection",
    summary="Test an AI/image/CMS/social connection safely",
)
async def test_connection(
    runtime: Runtime = Depends(get_runtime),
    payload: TestConnectionRequest = Body(...),
) -> dict:
    """Run a read-only/credential connection test; never accepts or returns secrets."""
    return await runtime.settings_service.test_connection(
        payload.target,
        overrides=payload.overrides,
        platform=payload.platform,
    )


@router.post(
    "/refresh-models",
    summary="Discover available models from a configured provider API",
)
async def refresh_models(
    runtime: Runtime = Depends(get_runtime),
    payload: RefreshModelsRequest = Body(...),
) -> dict:
    """Discover provider models without exposing credentials.

    Manual model ID entry remains supported when discovery is unavailable.
    """
    return await runtime.settings_service.refresh_models(
        payload.provider, target=payload.target
    )


@router.get(
    "/connections",
    summary="Get CMS and social connection status (no tokens)",
)
async def connections(runtime: Runtime = Depends(get_runtime)) -> dict:
    """Show configured/connected state without exposing OAuth tokens."""
    return await runtime.settings_service.connections()

# ---------------------------------------------------------- encrypted credential management


class CredentialUpdateRequest(BaseModel):
    field: str = Field(pattern="^(" + "|".join(SECRET_FIELDS) + ")$")
    action: str = Field(pattern="^(add|replace|remove)$")
    value: str = Field(default="", max_length=500)


class CredentialStatusResponse(BaseModel):
    field: str
    status: str  # configured, not_configured, corrupted


@router.get(
    "/credential-status",
    summary="Get encrypted credential statuses without exposing values",
)
async def credential_status(runtime: Runtime = Depends(get_runtime)) -> dict[str, Any]:
    """Get status of all configured credentials (configured/not_configured only)."""
    return await runtime.settings_service.credential_status()


@router.post(
    "/credential-update",
    summary="Add, replace, or remove an encrypted credential",
)
async def update_credential(
    request: CredentialUpdateRequest,
    runtime: Runtime = Depends(get_runtime),
) -> dict[str, Any]:
    """Add, replace, or remove an encrypted API key or credential.

    - action: "add", "replace", or "remove"
    - value: new credential value (required for add/replace, ignored for remove)

    Returns success/failure status.
    """
    return await runtime.settings_service.update_credential(
        field=request.field,
        action=request.action,
        value=request.value if request.action in ("add", "replace") else None,
    )


# --------------------------------------------------------- system view
