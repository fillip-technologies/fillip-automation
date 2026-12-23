"""Runtime wiring: settings → clients/providers → service singletons.

The selected AI provider is created lazily so non-AI tools (company profile,
mock CMS reads) still work without AI credentials. There is no provider fallback.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fillip_content.ai.base import AIProvider
from fillip_content.ai.factory import build_ai_provider
from fillip_content.config.settings import Settings
from fillip_content.integrations.cms.base import CMSClient, build_cms_client
from fillip_content.integrations.images.provider import ImageProvider, build_image_provider
from fillip_content.integrations.research.provider import (
    ResearchProvider,
    build_research_provider,
)
from fillip_content.integrations.social.store import SocialStore
from fillip_content.integrations.storage.autopilot import AutopilotStore
from fillip_content.integrations.storage.blog_imports import BlogImportStore
from fillip_content.integrations.storage.blog_schedules import BlogScheduleStore
from fillip_content.errors import FillipError
from fillip_content.integrations.storage.seo_optimizer import SeoOptimizerStore
from fillip_content.integrations.storage.settings import SettingsStore
from fillip_content.services.analytics_service import AnalyticsService
from fillip_content.services.automation_service import AutomationService
from fillip_content.services.autopilot_service import AutopilotService
from fillip_content.services.blog_import_service import BlogImportService
from fillip_content.services.blog_schedule_service import BlogScheduleService
from fillip_content.services.blog_service import BlogService
from fillip_content.services.media_service import MediaService
from fillip_content.services.research_service import ResearchService
from fillip_content.services.seo_optimizer_service import SeoOptimizerService
from fillip_content.services.seo_service import SeoService
from fillip_content.services.settings_service import (
    SettingsService,
    load_merged_settings,
)
from fillip_content.services.social_service import SocialService
from fillip_content.services.validation_service import ValidationService
from fillip_content.utils.logging import get_logger

log = get_logger("runtime")


class Runtime:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        cms: CMSClient | None = None,
        research_provider: ResearchProvider | None = None,
        image_provider: ImageProvider | None = None,
        ai_factory: Callable[[], AIProvider] | None = None,
        claude_factory: Callable[[], AIProvider] | None = None,
        auth_service: Any | None = None,
    ) -> None:
        self.base_settings = settings or Settings()
        # Persisted dashboard-managed non-secret preferences override the .env
        # defaults at startup. Credentials remain environment-only; legacy
        # secret entries in older store files are ignored. The .env file itself
        # is never modified.
        self._settings_store = SettingsStore(
            self.base_settings.settings_store_path
        )
        # Keep base_settings immutable as the environment/.env defaults so reset
        # actions and restart-required comparisons always use the original values.
        effective = self.base_settings.model_copy(deep=True)
        try:
            state = self._settings_store.load_state_sync()
            if state.get("settings"):
                effective = load_merged_settings(self.base_settings, state)
        except FillipError as exc:
            log.warning(
                "Saved dashboard settings could not be loaded at startup: %s",
                exc,
            )
        self.settings = effective
        self.settings.validate_startup()
        # Dashboard authentication service is attached by the dashboard
        # lifespan or injected by tests; MCP/scheduler runtimes do not need it.
        self.auth_service = auth_service
        self.cms = cms or build_cms_client(self.settings)
        self.research_provider = research_provider or build_research_provider(
            self.settings
        )
        self.image_provider = image_provider or build_image_provider(self.settings)
        # `claude_factory` is kept for backwards compatibility with existing tests.
        self._ai_factory = ai_factory or claude_factory
        self._injected_ai = self._ai_factory is not None
        self._injected_cms = cms is not None
        self._injected_image = image_provider is not None
        self._injected_research = research_provider is not None
        self._ai: AIProvider | None = None
        self._research_service: ResearchService | None = None
        self._seo_service: SeoService | None = None
        self._validation_service: ValidationService | None = None
        self._media_service: MediaService | None = None
        self._blog_service: BlogService | None = None
        self._blog_import_service: BlogImportService | None = None
        self._blog_schedule_service: BlogScheduleService | None = None
        self._blog_import_store: BlogImportStore | None = None
        self._blog_schedule_store: BlogScheduleStore | None = None
        self._autopilot_store: AutopilotStore | None = None
        self._autopilot_service: AutopilotService | None = None
        self._social_store: SocialStore | None = None
        self._social_service: SocialService | None = None
        self._automation_service: AutomationService | None = None
        self._analytics_service: AnalyticsService | None = None
        self._settings_service: SettingsService | None = None
        self._seo_optimizer_store: SeoOptimizerStore | None = None
        self._seo_optimizer_service: SeoOptimizerService | None = None
        self._closed = False

    # ------------------------------------------------------------------ clients

    @property
    def ai(self) -> AIProvider:
        if self._ai is None:
            factory = self._ai_factory
            self._ai = factory() if factory else build_ai_provider(self.settings)
        return self._ai

    @property
    def claude(self) -> AIProvider:
        """Deprecated alias kept for existing callers."""
        return self.ai

    # ----------------------------------------------------------------- services

    @property
    def research_service(self) -> ResearchService:
        if self._research_service is None:
            self._research_service = ResearchService(
                self.settings, lambda: self.ai, self.research_provider
            )
        return self._research_service

    @property
    def seo_service(self) -> SeoService:
        if self._seo_service is None:
            self._seo_service = SeoService(self.settings, lambda: self.ai)
        return self._seo_service

    @property
    def validation_service(self) -> ValidationService:
        if self._validation_service is None:
            self._validation_service = ValidationService(
                self.settings, lambda: self.ai
            )
        return self._validation_service

    @property
    def media_service(self) -> MediaService:
        if self._media_service is None:
            self._media_service = MediaService(
                self.settings, self.image_provider, self.cms
            )
        return self._media_service

    @property
    def blog_service(self) -> BlogService:
        if self._blog_service is None:
            self._blog_service = BlogService(
                self.settings,
                self.cms,
                self.research_service,
                self.seo_service,
                self.validation_service,
                self.media_service,
                lambda: self.ai,
            )
        return self._blog_service

    @property
    def blog_import_store(self) -> BlogImportStore:
        if self._blog_import_store is None:
            self._blog_import_store = BlogImportStore(
                self.settings.blog_import_store_path
            )
        return self._blog_import_store

    @property
    def blog_import_service(self) -> BlogImportService:
        if self._blog_import_service is None:
            self._blog_import_service = BlogImportService(
                self.settings, self.blog_service, self.blog_import_store
            )
        return self._blog_import_service

    @property
    def blog_schedule_store(self) -> BlogScheduleStore:
        if self._blog_schedule_store is None:
            self._blog_schedule_store = BlogScheduleStore(
                self.settings.blog_schedule_store_path
            )
        return self._blog_schedule_store

    @property
    def blog_schedule_service(self) -> BlogScheduleService:
        if self._blog_schedule_service is None:
            self._blog_schedule_service = BlogScheduleService(
                self.settings, self.blog_schedule_store, self.blog_service
            )
        return self._blog_schedule_service

    @property
    def autopilot_store(self) -> AutopilotStore:
        if self._autopilot_store is None:
            self._autopilot_store = AutopilotStore(
                self.settings.autopilot_store_path
            )
        return self._autopilot_store

    @property
    def autopilot_service(self) -> AutopilotService:
        if self._autopilot_service is None:
            self._autopilot_service = AutopilotService(
                self.settings,
                self.autopilot_store,
                self.blog_service,
                self.blog_schedule_service,
                lambda: self.ai,
            )
        return self._autopilot_service

    @property
    def seo_optimizer_store(self) -> SeoOptimizerStore:
        if self._seo_optimizer_store is None:
            self._seo_optimizer_store = SeoOptimizerStore(
                self.settings.seo_optimizer_store_path
            )
        return self._seo_optimizer_store

    @property
    def seo_optimizer_service(self) -> SeoOptimizerService:
        if self._seo_optimizer_service is None:
            self._seo_optimizer_service = SeoOptimizerService(
                self.settings,
                self.seo_optimizer_store,
                self.blog_service,
                self.seo_service,
                lambda: self.ai,
            )
        return self._seo_optimizer_service

    @property
    def social_store(self) -> SocialStore:
        if self._social_store is None:
            self._social_store = SocialStore(
                self.settings.social_store_path,
                self.settings.social_token_key.get_secret_value(),
            )
        return self._social_store

    @property
    def social_service(self) -> SocialService:
        if self._social_service is None:
            self._social_service = SocialService(
                self.settings, self.social_store, self.cms, lambda: self.ai
            )
        return self._social_service

    @property
    def automation_service(self) -> AutomationService:
        if self._automation_service is None:
            self._automation_service = AutomationService(
                self.settings,
                self.social_store,
                self.social_service,
                self.cms,
                blog_schedules=self.blog_schedule_service,
                autopilot=self.autopilot_service,
            )
        return self._automation_service

    @property
    def analytics_service(self) -> AnalyticsService:
        if self._analytics_service is None:
            self._analytics_service = AnalyticsService(
                self.social_store, self.social_service, lambda: self.ai
            )
        return self._analytics_service

    # ------------------------------------------------- dashboard settings

    @property
    def settings_store(self) -> SettingsStore:
        return self._settings_store

    @property
    def settings_service(self) -> SettingsService:
        if self._settings_service is None:
            self._settings_service = SettingsService(self)
        return self._settings_service

    async def refresh_ai_provider(self) -> None:
        """Rebuild the lazily created AI provider after settings changed."""
        if self._injected_ai:
            return
        old = self._ai
        self._ai = None
        if self._seo_service is not None:
            self._seo_service._keyword_cache.clear()
        if old is not None:
            try:
                await old.aclose()
            except Exception:  # noqa: BLE001 - best effort cleanup
                pass

    async def refresh_image_provider(self) -> None:
        """Rebuild the image provider after settings changed."""
        if self._injected_image:
            return
        old = self.image_provider
        self.image_provider = build_image_provider(self.settings)
        if self._media_service is not None:
            self._media_service.provider = self.image_provider
        if old is not None and old is not self.image_provider:
            try:
                await old.aclose()
            except Exception:  # noqa: BLE001 - best effort cleanup
                pass

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._automation_service is not None:
            await self._automation_service.stop_polling()
        if self._autopilot_service is not None:
            await self._autopilot_service.aclose()
        if self._seo_optimizer_service is not None:
            await self._seo_optimizer_service.aclose()
        await self.cms.aclose()
        if self.research_provider is not None:
            await self.research_provider.aclose()
        if self.image_provider is not None:
            await self.image_provider.aclose()
        if self._social_service is not None:
            await self._social_service.aclose()
        if self._ai is not None:
            await self._ai.aclose()
        auth_service = getattr(self, "auth_service", None)
        aclose = getattr(auth_service, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:  # noqa: BLE001 - best effort shutdown
                pass
