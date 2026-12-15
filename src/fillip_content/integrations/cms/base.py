"""Replaceable CMS interface. The CMS is the source of truth for website blogs."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

from fillip_content.config.settings import Settings
from fillip_content.schemas.blog import Blog, BlogList, BlogStatus, PublishResult
from fillip_content.schemas.common import MediaAsset


class CMSClient(ABC):
    """Minimal CMS operations required by the blog workflow."""

    mode: Literal["mock", "live"] = "mock"

    @abstractmethod
    async def create_blog(
        self, blog: Blog, idempotency_key: str | None = None
    ) -> Blog: ...

    @abstractmethod
    async def get_blog(self, blog_id: str) -> Blog: ...

    @abstractmethod
    async def list_blogs(
        self,
        *,
        status: BlogStatus | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> BlogList: ...

    @abstractmethod
    async def update_blog(self, blog_id: str, fields: dict) -> Blog: ...

    @abstractmethod
    async def publish_blog(
        self, blog_id: str, *, published: bool = True
    ) -> PublishResult: ...

    @abstractmethod
    async def delete_blog(self, blog_id: str) -> str:
        """Permanently delete a blog. Returns the deleted slug."""

    @abstractmethod
    async def upload_media(
        self,
        *,
        filename: str,
        content: bytes,
        mime_type: str,
        alt_text: str = "",
    ) -> MediaAsset: ...

    async def aclose(self) -> None:  # pragma: no cover - optional cleanup
        return None

    async def __aenter__(self) -> "CMSClient":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()


def build_cms_client(settings: Settings) -> CMSClient:
    if settings.cms_mode == "live":
        from fillip_content.integrations.cms.fillip_nextjs.client import (
            FillipNextjsCMSClient,
        )

        return FillipNextjsCMSClient(settings)

    from fillip_content.integrations.cms.mock.client import MockCMSClient

    return MockCMSClient(settings)
