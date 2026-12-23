"""Environment-based application settings with startup validation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fillip_content.errors import ConfigurationRequiredError


def _detect_project_root() -> Path:
    """Locate the project home without relying on the process working directory.

    Claude Desktop (and other MCP hosts) start servers from an arbitrary, often
    read-only directory. Relative paths such as `.env` and `data/social.json`
    then point at the wrong place, so resolve them against `FILLIP_HOME`, the
    nearest `pyproject.toml` above the cwd, or the package's own project.
    """
    override = os.environ.get("FILLIP_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    for start in (Path.cwd(), Path(__file__).resolve().parent):
        for candidate in (start, *start.parents):
            if (candidate / "pyproject.toml").is_file():
                return candidate
    return Path.cwd()


_PROJECT_ROOT = _detect_project_root()
_ENV_FILES = (_PROJECT_ROOT / ".env",)


def _base_dir() -> Path:
    """Directory used to resolve relative storage paths at instance creation."""
    override = os.environ.get("FILLIP_HOME", "").strip()
    return Path(override).expanduser() if override else _PROJECT_ROOT


class Settings(BaseSettings):
    """All runtime configuration comes from environment variables / .env."""

    model_config = SettingsConfigDict(
        # Later files take precedence: the project `.env` wins over a `.env` in
        # the (possibly unrelated) process working directory.
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # AI provider selection (one provider per process; no fallback)
    app_env: Literal["development", "test", "production"] = "development"
    ai_provider: Literal["claude", "gemini", "ollama"] = "claude"

    # Claude (production)
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_model: str = "claude-sonnet-4-5"
    anthropic_max_tokens: int = Field(default=4096, ge=256, le=32000)
    anthropic_timeout_seconds: float = Field(default=90.0, gt=0)

    # Gemini (development free tier)
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_timeout_seconds: float = Field(default=60.0, gt=0)

    # Ollama (optional local)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"
    ollama_timeout_seconds: float = Field(default=120.0, gt=0)

    # CMS
    cms_mode: Literal["mock", "live"] = "mock"
    fillip_cms_base_url: str = ""
    fillip_cms_api_key: SecretStr = SecretStr("")
    fillip_cms_timeout_seconds: float = Field(default=30.0, gt=0)
    # Retries on HTTP 429 that include a usable Retry-After header.
    fillip_cms_max_retries: int = Field(default=1, ge=0, le=5)
    mock_cms_path: str = "data/mock_cms.json"
    mock_cms_base_url: str = "https://mock.fillip.local"

    # Research provider (optional)
    research_provider: str = ""
    research_api_url: str = ""
    research_api_key: SecretStr = SecretStr("")
    research_timeout_seconds: float = Field(default=20.0, gt=0)

    # Image provider (optional)
    image_provider: str = ""
    image_provider_api_url: str = ""
    image_provider_api_key: SecretStr = SecretStr("")
    image_timeout_seconds: float = Field(default=60.0, gt=0)
    image_max_bytes: int = Field(default=8 * 1024 * 1024, ge=1024)
    # The codebase historically named these fields `magnificent_*` while the
    # documented environment variables are MAGNIFIC_API_KEY / MAGNIFIC_BASE_URL.
    # Accept both spellings so existing configuration keeps working.
    magnificent_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices(
            "magnificent_api_key", "MAGNIFIC_API_KEY", "MAGNIFICENT_API_KEY"
        ),
    )
    magnificent_base_url: str = Field(
        default="https://api.magnific.ai",
        validation_alias=AliasChoices(
            "magnificent_base_url", "MAGNIFIC_BASE_URL", "MAGNIFICENT_BASE_URL"
        ),
    )

    # OpenAI Images (optional; used when IMAGE_PROVIDER=openai)
    openai_api_key: SecretStr = SecretStr("")
    openai_base_url: str = "https://api.openai.com/v1"
    openai_image_model: str = "gpt-image-1"
    # Optional explicit OpenAI image size (for example 1536x1024). Empty selects
    # the nearest supported landscape/square/portrait size automatically.
    openai_image_size: str = ""

    # Social publishing (official platform APIs; mock by default)
    social_mode: Literal["mock", "live"] = "mock"
    social_store_path: str = "data/social.json"
    social_token_key: SecretStr = SecretStr("")
    social_state_ttl_seconds: int = Field(default=600, ge=60, le=3600)

    # LinkedIn app (live mode)
    linkedin_client_id: str = ""
    linkedin_client_secret: SecretStr = SecretStr("")
    linkedin_redirect_uri: str = "http://127.0.0.1:8765/callback"
    linkedin_api_version: str = "202506"
    linkedin_timeout_seconds: float = Field(default=45.0, gt=0)

    # Meta app (Facebook Pages + Instagram Business; live mode)
    meta_app_id: str = ""
    meta_app_secret: SecretStr = SecretStr("")
    meta_redirect_uri: str = "http://127.0.0.1:8765/callback"
    meta_graph_version: str = "v23.0"
    meta_timeout_seconds: float = Field(default=45.0, gt=0)

    # X app (live mode; OAuth 2.0 with PKCE)
    x_client_id: str = ""
    x_client_secret: SecretStr = SecretStr("")
    x_redirect_uri: str = "http://127.0.0.1:8765/callback"
    x_timeout_seconds: float = Field(default=45.0, gt=0)

    # YouTube / Google app (live mode)
    youtube_client_id: str = ""
    youtube_client_secret: SecretStr = SecretStr("")
    youtube_redirect_uri: str = "http://127.0.0.1:8765/callback"
    youtube_timeout_seconds: float = Field(default=60.0, gt=0)
    youtube_default_category_id: str = "28"

    # Automation scheduler (0 = poll loop off; due jobs still run on demand)
    automation_poll_seconds: int = Field(default=0, ge=0, le=86400)
    automation_max_attempts: int = Field(default=3, ge=1, le=10)
    # Deployment guard: when true this process never runs the background poll
    # loop even if automation_poll_seconds > 0 (used for dashboard/MCP
    # containers where only the dedicated scheduler worker should poll).
    disable_background_polling: bool = False
    # Dedicated scheduler worker healthcheck heartbeat file (written by
    # scripts/run_scheduler.py). Not used by the MCP server or dashboard.
    scheduler_heartbeat_path: str = "/tmp/scheduler_heartbeat"

    # Blog file import and scheduled blog publishing
    blog_import_dir: str = "content/blogs"
    # Empty = use the same data directory as SOCIAL_STORE_PATH (project data/
    # by default, or the temp directory in isolated tests).
    blog_import_store_path: str = ""
    blog_schedule_store_path: str = ""
    # AI Autopilot runs/campaigns state and bounded work per scheduler cycle.
    autopilot_store_path: str = ""
    autopilot_batch_size: int = Field(default=2, ge=1, le=20)
    # Dashboard-managed automation preferences (overridable in Settings).
    autopilot_enabled: bool = True
    autopilot_default_mode: Literal["auto_publish", "review_first"] = "review_first"
    autopilot_default_frequency: Literal[
        "daily", "alternate_days", "weekly", "custom"
    ] = "daily"
    autopilot_default_time: str = "09:00"
    autopilot_max_campaign_posts: int = Field(default=50, ge=1, le=50)
    # Dashboard-managed non-secret preferences live in this JSON store.
    # Credentials are environment-only and are never stored here.
    settings_store_path: str = ""
    # SEO Optimizer history and in-progress optimization records.
    seo_optimizer_store_path: str = ""
    # Default IANA timezone for naive scheduled_at values.
    scheduler_timezone: str = Field(
        default="Asia/Kolkata",
        validation_alias=AliasChoices(
            "scheduler_timezone",
            "blog_schedule_timezone",
            "blog_scheduler_timezone",
            "blog_timezone",
        ),
    )
    # Bounded exponential backoff for temporary scheduled-blog publish errors.
    blog_schedule_retry_base_seconds: int = Field(default=60, ge=0, le=3600)
    blog_schedule_retry_max_seconds: int = Field(default=3600, ge=1, le=86400)

    # App
    default_language: str = "en"
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"
    mcp_transport: Literal["stdio", "streamable-http"] = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: str = ""

    # Dashboard administrator authentication (MySQL-backed). Credentials are
    # server-side only and never sent to browser bundles.
    mysql_host: str = "127.0.0.1"
    mysql_port: int = Field(default=3306, ge=1, le=65535)
    mysql_database: str = ""
    mysql_user: str = ""
    mysql_password: SecretStr = SecretStr("")
    mysql_pool_size: int = Field(default=5, ge=1, le=20)
    mysql_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    # Optional first-time bootstrap only when the admins table is empty.
    initial_admin_email: str = ""
    initial_admin_username: str = ""
    initial_admin_password: SecretStr = SecretStr("")
    initial_admin_display_name: str = ""
    admin_cookie_secure: bool = False
    admin_session_ttl_seconds: int = Field(default=43200, ge=300, le=604800)
    admin_login_max_attempts: int = Field(default=5, ge=1, le=50)
    admin_lockout_seconds: int = Field(default=900, ge=30, le=86400)

    # Content, SEO, research and publishing preferences (non-secret).
    company_name: str = "Fillip Technologies"
    company_description: str = (
        "Fillip Technologies is an IT solutions provider helping businesses through "
        "custom software development, AI automation, digital solutions and "
        "technology-driven strategies."
    )
    company_categories: str = (
        "Artificial Intelligence,AI Automation,Software Development,Web Development,"
        "Digital Transformation,Business Technology,Business Process Automation"
    )
    company_author_name: str = "Fillip Technologies"
    company_website: str = ""
    brand_voice: str = ""
    target_audience: str = ""
    content_guidelines: str = ""
    seo_guidelines: str = ""
    research_guidelines: str = ""
    research_max_sources: int = Field(default=5, ge=1, le=10)
    default_target_word_count: int = Field(default=1200, ge=300, le=5000)
    default_category: str = ""
    default_cms_destination: Literal["website"] = "website"

    @field_validator(
        "anthropic_model",
        "gemini_model",
        "gemini_base_url",
        "ollama_base_url",
        "ollama_model",
        "fillip_cms_base_url",
        "mock_cms_path",
        "mock_cms_base_url",
        "research_provider",
        "research_api_url",
        "image_provider",
        "image_provider_api_url",
        "openai_base_url",
        "openai_image_model",
        "openai_image_size",
        "social_store_path",
        "linkedin_client_id",
        "linkedin_redirect_uri",
        "linkedin_api_version",
        "meta_app_id",
        "meta_redirect_uri",
        "meta_graph_version",
        "x_client_id",
        "x_redirect_uri",
        "youtube_client_id",
        "youtube_redirect_uri",
        "youtube_default_category_id",
        "blog_import_dir",
        "blog_import_store_path",
        "blog_schedule_store_path",
        "autopilot_default_time",
        "settings_store_path",
        "seo_optimizer_store_path",
        "scheduler_timezone",
        "company_name",
        "company_description",
        "company_author_name",
        "company_website",
        "brand_voice",
        "target_audience",
        "content_guidelines",
        "seo_guidelines",
        "research_guidelines",
        "default_category",
        "default_cms_destination",
        "default_language",
        "mysql_host",
        "mysql_database",
        "mysql_user",
        "initial_admin_email",
        "initial_admin_username",
        "initial_admin_display_name",
        "log_level",
        "scheduler_heartbeat_path",
        mode="before",
    )
    @classmethod
    def _strip_strings(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("app_env", "ai_provider", "log_format", mode="before")
    @classmethod
    def _lowercase_choice(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("autopilot_default_time")
    @classmethod
    def _validate_time_of_day(cls, value: str) -> str:
        import re as _re

        text = (value or "").strip()
        if not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text):
            raise ValueError("must use 24-hour HH:MM format, for example 09:00")
        return text

    @model_validator(mode="after")
    def _resolve_storage_paths(self) -> "Settings":
        """Make relative data paths independent of the process working directory."""
        base = _base_dir()
        for name in (
            "mock_cms_path",
            "social_store_path",
            "blog_import_dir",
            "blog_import_store_path",
            "blog_schedule_store_path",
            "autopilot_store_path",
            "settings_store_path",
            "seo_optimizer_store_path",
        ):
            value = getattr(self, name)
            if not value:
                continue
            path = Path(value).expanduser()
            if not path.is_absolute():
                path = base / path
            setattr(self, name, str(path.resolve()))
        data_dir = (
            Path(self.social_store_path).parent
            if self.social_store_path
            else _base_dir() / "data"
        )
        for name, filename in (
            ("blog_import_store_path", "blog_imports.json"),
            ("blog_schedule_store_path", "blog_schedules.json"),
            ("autopilot_store_path", "autopilot.json"),
            ("settings_store_path", "settings.json"),
            ("seo_optimizer_store_path", "seo_optimizer.json"),
        ):
            if not getattr(self, name):
                setattr(self, name, str((data_dir / filename).resolve()))
        return self

    # ------------------------------------------------------------------ helpers

    @property
    def claude_configured(self) -> bool:
        return bool(self.anthropic_api_key.get_secret_value().strip())

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.get_secret_value().strip())

    @property
    def research_configured(self) -> bool:
        return bool(self.research_provider and self.research_api_url)

    @property
    def image_provider_name(self) -> str:
        return (self.image_provider or "").strip().lower()

    @property
    def image_api_key(self) -> str:
        """Image API key: explicit IMAGE_PROVIDER_API_KEY or OPENAI_API_KEY."""
        explicit = self.image_provider_api_key.get_secret_value().strip()
        if explicit:
            return explicit
        if self.image_provider_name == "openai":
            return self.openai_api_key.get_secret_value().strip()
        return ""

    @property
    def image_configured(self) -> bool:
        if not self.image_provider_name:
            return False
        if self.image_provider_name == "openai":
            return bool(self.image_api_key)
        if self.image_provider_name == "magnific":
            return self.magnificent_configured
        return bool(self.image_provider_api_url)

    @property
    def magnificent_configured(self) -> bool:
        return bool(self.magnificent_api_key.get_secret_value().strip())

    @property
    def cms_configured(self) -> bool:
        return self.cms_mode == "mock" or bool(
            self.fillip_cms_base_url
            and self.fillip_cms_api_key.get_secret_value().strip()
        )

    @property
    def linkedin_configured(self) -> bool:
        return bool(
            self.linkedin_client_id.strip()
            and self.linkedin_client_secret.get_secret_value().strip()
        )

    @property
    def meta_configured(self) -> bool:
        return bool(
            self.meta_app_id.strip()
            and self.meta_app_secret.get_secret_value().strip()
        )

    @property
    def x_configured(self) -> bool:
        return bool(
            self.x_client_id.strip()
            and self.x_client_secret.get_secret_value().strip()
        )

    @property
    def youtube_configured(self) -> bool:
        return bool(
            self.youtube_client_id.strip()
            and self.youtube_client_secret.get_secret_value().strip()
        )

    @property
    def social_configured(self) -> bool:
        return (
            self.social_mode == "mock"
            or self.linkedin_configured
            or self.meta_configured
            or self.x_configured
            or self.youtube_configured
        )

    @property
    def category_list(self) -> list[str]:
        return [c.strip() for c in self.company_categories.split(",") if c.strip()]

    def company_profile(self):
        """Return the configured company profile (imported lazily to avoid cycles)."""
        from fillip_content.schemas.common import CompanyProfile

        return CompanyProfile(
            name=self.company_name,
            description=self.company_description,
            categories=self.category_list,
            website=self.company_website or None,
            author_name=self.company_author_name,
            default_language=self.default_language,
        )

    def startup_warnings(self) -> list[str]:
        warnings: list[str] = []
        if self.ai_provider == "claude" and not self.claude_configured:
            warnings.append(
                "AI_PROVIDER=claude but ANTHROPIC_API_KEY is not set: AI tools will "
                "return a configuration-required error. No fallback provider will be used."
            )
        elif self.ai_provider == "gemini" and not self.gemini_configured:
            warnings.append(
                "AI_PROVIDER=gemini but GEMINI_API_KEY is not set: AI tools will "
                "return a configuration-required error. No fallback provider will be used."
            )
        elif self.ai_provider == "ollama":
            warnings.append(
                f"AI_PROVIDER=ollama uses local Ollama at {self.ollama_base_url} "
                f"(model: {self.ollama_model}); no API cost."
            )
        if self.cms_mode == "mock":
            warnings.append(
                "CMS_MODE=mock: drafts and publications are stored locally and are "
                "clearly simulated, not published to the Fillip website."
            )
        if self.cms_mode == "live":
            warnings.append(
                "CMS_MODE=live: the adapter targets the Fillip CMS Blog API "
                "(/api/integrations/blogs, including multipart /upload). The "
                "website API has not been deployed yet, so live calls will fail "
                "until it exists. No mock fallback is used."
            )
        if not self.research_configured:
            warnings.append(
                "No research provider configured: topic research is labelled as "
                "model-generated background knowledge; no source URLs are invented."
            )
        if not self.image_configured:
            warnings.append(
                "No image provider configured: featured images are omitted unless "
                "generate_featured_image is called directly."
            )
        if not self.magnificent_configured:
            warnings.append(
                "No Magnific API key configured: featured image enhancement is "
                "available when MAGNIFIC_API_KEY is set."
            )
        if self.social_mode == "mock":
            warnings.append(
                "SOCIAL_MODE=mock: social connections and publications are simulated "
                "and never sent to real accounts."
            )
        else:
            if not self.linkedin_configured:
                warnings.append(
                    "SOCIAL_MODE=live but LinkedIn app credentials are incomplete: "
                    "LinkedIn tools will return a configuration error."
                )
            if not self.meta_configured:
                warnings.append(
                    "SOCIAL_MODE=live but Meta app credentials are incomplete: "
                    "Facebook and Instagram tools will return a configuration error."
                )
            if not self.x_configured:
                warnings.append(
                    "SOCIAL_MODE=live but X app credentials are incomplete: "
                    "X tools will return a configuration error."
                )
            if not self.youtube_configured:
                warnings.append(
                    "SOCIAL_MODE=live but YouTube/Google app credentials are "
                    "incomplete: YouTube tools will return a configuration error."
                )
            if not self.social_token_key.get_secret_value().strip():
                warnings.append(
                    "SOCIAL_TOKEN_KEY is not set: a local encryption key will be "
                    "generated in data/.social_token_key. Set it explicitly in production."
                )
        return warnings

    def validate_dashboard_database(self) -> None:
        """Validate MySQL settings required by the dashboard authentication layer."""
        missing = []
        if not self.mysql_host.strip():
            missing.append("MYSQL_HOST")
        if not self.mysql_database.strip():
            missing.append("MYSQL_DATABASE")
        if not self.mysql_user.strip():
            missing.append("MYSQL_USER")
        if missing:
            raise ConfigurationRequiredError(
                "Dashboard authentication requires MySQL configuration: "
                + ", ".join(missing)
                + "."
            )

    def validate_startup(self) -> None:
        """Fail fast on genuinely invalid configuration (never on optional keys)."""
        if self.app_env == "production":
            if self.ai_provider != "claude":
                raise ConfigurationRequiredError(
                    "APP_ENV=production requires AI_PROVIDER=claude. Gemini and "
                    "Ollama are development-only; no fallback provider will be used."
                )
            if not self.claude_configured:
                raise ConfigurationRequiredError(
                    "APP_ENV=production requires ANTHROPIC_API_KEY."
                )
            if self.cms_mode != "live":
                raise ConfigurationRequiredError(
                    "APP_ENV=production requires CMS_MODE=live. Mock CMS is "
                    "development/test-only and is never used silently in production."
                )
            if self.social_mode != "live":
                raise ConfigurationRequiredError(
                    "APP_ENV=production requires SOCIAL_MODE=live. Mock social "
                    "publishing is development/test-only and is never used silently "
                    "in production."
                )
            self.validate_dashboard_database()
        if self.cms_mode == "live":
            missing = []
            if not self.fillip_cms_base_url:
                missing.append("FILLIP_CMS_BASE_URL")
            if not self.fillip_cms_api_key.get_secret_value().strip():
                missing.append("FILLIP_CMS_API_KEY")
            if missing:
                raise ConfigurationRequiredError(
                    "CMS_MODE=live requires " + ", ".join(missing) + ". "
                    "Set them in .env or use CMS_MODE=mock."
                )
        if self.research_provider and not self.research_api_url:
            raise ConfigurationRequiredError(
                "RESEARCH_PROVIDER is set but RESEARCH_API_URL is missing."
            )
        if self.image_provider_name == "gemini" and not self.image_api_key:
            raise ConfigurationRequiredError(
                "IMAGE_PROVIDER=openai requires OPENAI_API_KEY "
                "(or IMAGE_PROVIDER_API_KEY)."
            )
        if self.image_provider_name == "openai" and not self.openai_api_key:
            raise ConfigurationRequiredError("OPENAI_API_KEY")
        if self.image_provider_name == "magnific" and not self.magnificent_configured:
            raise ConfigurationRequiredError(
                "IMAGE_PROVIDER=magnific requires MAGNIFIC_API_KEY."
            )
        if (
            self.image_provider_name
            and self.image_provider_name not in {"openai", "magnific", "gemini"}
            and not self.image_provider_api_url
        ):
            raise ConfigurationRequiredError(
                "IMAGE_PROVIDER is set but IMAGE_PROVIDER_API_URL is missing."
            )
        if self.social_mode == "live" and not self.social_configured:
            raise ConfigurationRequiredError(
                "SOCIAL_MODE=live requires at least one platform app: "
                "LINKEDIN_CLIENT_ID + LINKEDIN_CLIENT_SECRET, "
                "META_APP_ID + META_APP_SECRET, "
                "X_CLIENT_ID + X_CLIENT_SECRET, or "
                "YOUTUBE_CLIENT_ID + YOUTUBE_CLIENT_SECRET. "
                "Set them in .env or use SOCIAL_MODE=mock in development."
            )
        if (
            self.app_env == "production"
            and not self.social_token_key.get_secret_value().strip()
        ):
            raise ConfigurationRequiredError(
                "APP_ENV=production requires SOCIAL_TOKEN_KEY (generate a Fernet "
                "key once and keep it secret across restarts)."
            )
