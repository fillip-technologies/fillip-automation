"""Platform capabilities and deterministic content limits."""

from __future__ import annotations

from dataclasses import dataclass

from fillip_content.schemas.social import SocialPlatform, SocialPostDraft

PLATFORMS: tuple[SocialPlatform, ...] = (
    "linkedin",
    "facebook",
    "instagram",
    "x",
    "youtube",
)


@dataclass(frozen=True)
class PlatformLimits:
    platform: SocialPlatform
    label: str
    caption_limit: int
    hashtag_limit: int
    supports_image: bool
    supports_video: bool
    supports_title: bool
    supports_link: bool
    requires_media: bool
    title_limit: int = 0
    description_limit: int = 0
    # Image/video dimensions (in pixels) — for reference when generating or validating media
    image_width: int | None = None
    image_height: int | None = None
    thumbnail_width: int | None = None  # YouTube thumbnail specifically
    thumbnail_height: int | None = None
    video_max_duration: int | None = None  # seconds, None if unknown
    video_max_size: int | None = None  # bytes, None if unknown
    notes: str = ""


LIMITS: dict[SocialPlatform, PlatformLimits] = {
    "linkedin": PlatformLimits(
        platform="linkedin",
        label="LinkedIn",
        caption_limit=3000,
        hashtag_limit=30,
        supports_image=True,
        supports_video=False,
        supports_title=False,
        supports_link=True,
        requires_media=False,
        image_width=1200,
        image_height=627,
        notes="Member posting uses w_member_social; page posting needs the "
        "Community Management API and w_organization_social. "
        "Recommended share image: 1200 × 627 px.",
    ),
    "facebook": PlatformLimits(
        platform="facebook",
        label="Facebook",
        caption_limit=63206,
        hashtag_limit=30,
        supports_image=True,
        supports_video=False,
        supports_title=False,
        supports_link=True,
        requires_media=False,
        image_width=1200,
        image_height=630,
        notes="Page publishing requires a Page access token and pages_manage_posts; "
        "video publishing is not implemented yet. "
        "Recommended share image: 1200 × 630 px.",
    ),
    "instagram": PlatformLimits(
        platform="instagram",
        label="Instagram",
        caption_limit=2200,
        hashtag_limit=30,
        supports_image=True,
        supports_video=False,
        supports_title=False,
        supports_link=False,
        requires_media=True,
        image_width=1080,
        image_height=1080,
        notes="A media container (image) is required; links are not clickable in "
        "captions; video/Reels publishing is not implemented yet. "
        "Recommended post image: 1080 × 1080 px (square) or 1080 × 566 px (portrait).",
    ),
    "x": PlatformLimits(
        platform="x",
        label="X",
        caption_limit=280,
        hashtag_limit=10,
        supports_image=True,
        supports_video=True,
        supports_title=False,
        supports_link=True,
        requires_media=False,
        image_width=1200,
        image_height=675,
        notes="OAuth 2.0 PKCE; Free tier write limits apply. "
        "Recommended shared image: 1200 × 675 px (16:9).",
    ),
    "youtube": PlatformLimits(
        platform="youtube",
        label="YouTube",
        caption_limit=5000,
        hashtag_limit=15,
        supports_image=True,
        supports_video=True,
        supports_title=True,
        supports_link=True,
        requires_media=True,
        title_limit=100,
        description_limit=5000,
        thumbnail_width=1280,
        thumbnail_height=720,
        video_max_duration=60 * 60 * 2,  # 2 hours (default limit)
        video_max_size=256 * 1024 * 1024,  # 256MB
        notes="Video upload and channel authorization are required. "
        "Recommended thumbnail: 1280 × 720 px (16:9). "
        "Max video duration: 2 hours; Max file size: 256MB.",
    ),
}


def get_limits(platform: SocialPlatform) -> PlatformLimits:
    return LIMITS[platform]


def compose_text(draft: SocialPostDraft) -> str:
    """Build the final caption/description, adding link and hashtags once."""
    limits = get_limits(draft.platform)
    parts: list[str] = []
    caption = (draft.caption or "").strip()
    if caption:
        parts.append(caption)

    link = (draft.link or "").strip()
    if link and limits.supports_link and link not in caption:
        parts.append(link)

    hashtags = [f"#{tag.lstrip('#')}" for tag in draft.hashtags]
    if hashtags:
        existing = caption.lower()
        missing = [tag for tag in hashtags if tag.lower() not in existing]
        if missing:
            parts.append(" ".join(missing))

    return "\n\n".join(parts).strip()


def compose_description(draft: SocialPostDraft) -> str:
    """YouTube-style description: description or caption, plus link/hashtags."""
    base = (draft.description or draft.caption or "").strip()
    parts = [base] if base else []
    link = (draft.link or "").strip()
    if link and link not in base:
        parts.append(link)
    hashtags = [f"#{tag.lstrip('#')}" for tag in draft.hashtags]
    if hashtags:
        existing = base.lower()
        missing = [tag for tag in hashtags if tag.lower() not in existing]
        if missing:
            parts.append(" ".join(missing))
    return "\n\n".join(parts).strip()


def draft_warnings(draft: SocialPostDraft) -> list[str]:
    """Return human-readable platform limit problems (empty means publishable)."""
    limits = get_limits(draft.platform)
    warnings: list[str] = []
    text = compose_text(draft)
    description = compose_description(draft)

    caption_length = len(description) if limits.supports_title else len(text)
    caption_limit = (
        limits.description_limit if limits.supports_title else limits.caption_limit
    )
    if caption_length > caption_limit:
        warnings.append(
            f"Caption is {caption_length} characters; {limits.label} allows "
            f"{caption_limit}."
        )

    if len(draft.hashtags) > limits.hashtag_limit:
        warnings.append(
            f"{len(draft.hashtags)} hashtags supplied; {limits.label} allows "
            f"{limits.hashtag_limit}."
        )

    if limits.supports_title:
        if not draft.title.strip():
            warnings.append(f"{limits.label} requires a title.")
        elif len(draft.title) > limits.title_limit:
            warnings.append(
                f"Title is {len(draft.title)} characters; {limits.label} allows "
                f"{limits.title_limit}."
            )

    if limits.requires_media and not (draft.image_url or draft.video_url):
        warnings.append(f"{limits.label} requires an image or video URL.")

    if draft.video_url and not limits.supports_video:
        warnings.append(f"{limits.label} video publishing is not implemented yet.")

    if draft.image_url and not limits.supports_image:
        warnings.append(f"{limits.label} image publishing is not supported.")

    return warnings
