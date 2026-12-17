"""Runtime wiring: settings → clients/providers → service singletons.

The selected AI provider is created lazily so non-AI tools (company profile,
mock CMS reads) still work without AI credentials. There is no provider fallback.
"""

from __future__ import annotations

from collections.abc import Callable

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
from fillip_content.integrations.storage.blog_imports import BlogImportStore
from fillip_content.integrations.storage.blog_schedules import BlogScheduleStore
from fillip_content.services.analytics_service import AnalyticsService
from fillip_content.services.automation_service import AutomationService
from fillip_content.services.blog_import_service import BlogImportService
from fillip_content.services.blog_schedule_service import BlogScheduleService
from fillip_content.services.blog_service import BlogService
from fillip_content.services.media_service import MediaService
from fillip_content.services.research_service import ResearchService
from fillip_content.services.seo_service import SeoService
from fillip_content.services.social_service import SocialService
from fillip_content.services.validation_service import ValidationService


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
    ) -> None:
        self.settings = settings or Settings()
        self.settings.validate_startup()
        self.cms = cms or build_cms_client(self.settings)
        self.research_provider = research_provider or build_research_provider(
            self.settings
        )
        self.image_provider = image_provider or build_image_provider(self.settings)
        # `claude_factory` is kept for backwards compatibility with existing tests.
        self._ai_factory = ai_factory or claude_factory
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
        self._social_store: SocialStore | None = None
        self._social_service: SocialService | None = None
        self._automation_service: AutomationService | None = None
        self._analytics_service: AnalyticsService | None = None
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
            )
        return self._automation_service

    @property
    def analytics_service(self) -> AnalyticsService:
        if self._analytics_service is None:
            self._analytics_service = AnalyticsService(
                self.social_store, self.social_service, lambda: self.ai
            )
        return self._analytics_service

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._automation_service is not None:
            await self._automation_service.stop_polling()
        await self.cms.aclose()
        if self.research_provider is not None:
            await self.research_provider.aclose()
        if self.image_provider is not None:
            await self.image_provider.aclose()
        if self._social_service is not None:
            await self._social_service.aclose()
        if self._ai is not None:
            await self._ai.aclose()
