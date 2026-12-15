"""Featured image orchestration: prompt → generate → validate → CMS upload."""

from __future__ import annotations

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.integrations.cms.base import CMSClient
from fillip_content.integrations.images.provider import ImageProvider
from fillip_content.schemas.blog import slugify
from fillip_content.schemas.common import MediaAsset
from fillip_content.utils.text import fit_text


def build_image_prompt(
    *, title: str, category: str = "", focus_keyword: str = ""
) -> str:
    topic = focus_keyword or category or title
    return (
        f"Editorial featured image for a professional B2B technology article titled "
        f"'{title}'. Theme: {topic}. Modern, clean, abstract technology illustration "
        "with a restrained corporate palette. No text, no logos, no brand marks, "
        "no identifiable people, 16:9 composition, high detail."
    )


def build_alt_text(*, title: str, category: str = "", focus_keyword: str = "") -> str:
    theme = focus_keyword or category
    if theme:
        alt = f"{title} — featured image about {theme}"
    else:
        alt = f"{title} — featured blog image"
    return fit_text(alt, 125)


class MediaService:
    def __init__(
        self,
        settings: Settings,
        provider: ImageProvider | None,
        cms: CMSClient,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.cms = cms

    async def generate_and_upload(
        self,
        *,
        title: str,
        category: str = "",
        focus_keyword: str = "",
        alt_text: str = "",
        required: bool = False,
        width: int = 1200,
        height: int = 630,
    ) -> MediaAsset | None:
        if self.provider is None:
            if required:
                raise ConfigurationRequiredError(
                    "Image generation is not configured. Set IMAGE_PROVIDER=openai "
                    "with OPENAI_API_KEY, or set IMAGE_PROVIDER plus "
                    "IMAGE_PROVIDER_API_URL for a generic provider."
                )
            return None

        prompt = build_image_prompt(
            title=title, category=category, focus_keyword=focus_keyword
        )
        generated = await self.provider.generate(prompt, width=width, height=height)
        filename = f"{slugify(title) or 'featured-image'}"
        extension = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/webp": ".webp",
        }[generated.mime_type]
        resolved_alt = alt_text.strip() or build_alt_text(
            title=title, category=category, focus_keyword=focus_keyword
        )
        asset = await self.cms.upload_media(
            filename=filename + extension,
            content=generated.content,
            mime_type=generated.mime_type,
            alt_text=resolved_alt,
        )
        return asset.model_copy(
            update={
                "prompt": prompt,
                "alt_text": resolved_alt,
                "provider": generated.provider,
            }
        )
