"""Shared social-platform contract and provider factory.

Each platform implements this interface separately. There is no cross-platform
fallback: live mode requires the selected platform's own app credentials, and any
platform without a real implementation fails with a clear configuration error.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.integrations.social.limits import PLATFORMS, PlatformLimits, get_limits
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPlatform,
    SocialPostDraft,
    utcnow,
)


def generate_pkce_pair() -> tuple[str, str]:
    """Return (verifier, S256 challenge) for OAuth 2.0 PKCE (RFC 7636)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


@dataclass
class OAuthTokens:
    access_token: str
    refresh_token: str = ""
    expires_at: datetime | None = None
    scopes: list[str] = field(default_factory=list)
    token_type: str = "Bearer"

    def is_expired(self, skew_seconds: int = 60) -> bool:
        if self.expires_at is None:
            return False
        return (self.expires_at - utcnow()).total_seconds() <= skew_seconds

    def to_dict(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "scopes": list(self.scopes),
            "token_type": self.token_type,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "OAuthTokens":
        expires = value.get("expires_at")
        return cls(
            access_token=str(value.get("access_token") or ""),
            refresh_token=str(value.get("refresh_token") or ""),
            expires_at=datetime.fromisoformat(expires) if expires else None,
            scopes=[str(item) for item in value.get("scopes") or []],
            token_type=str(value.get("token_type") or "Bearer"),
        )

    @classmethod
    def from_response(cls, payload: dict[str, Any]) -> "OAuthTokens":
        expires_in = payload.get("expires_in")
        expires_at = None
        if expires_in is not None:
            try:
                expires_at = datetime.fromtimestamp(
                    datetime.now(timezone.utc).timestamp() + float(expires_in),
                    tz=timezone.utc,
                )
            except (TypeError, ValueError):
                expires_at = None
        scope = payload.get("scope") or ""
        return cls(
            access_token=str(payload.get("access_token") or ""),
            refresh_token=str(payload.get("refresh_token") or ""),
            expires_at=expires_at,
            scopes=[item for item in str(scope).replace(",", " ").split() if item],
            token_type=str(payload.get("token_type") or "Bearer"),
        )


@dataclass
class SocialIdentity:
    """A person/page/channel discovered after OAuth."""

    external_id: str
    display_name: str
    username: str = ""
    account_type: SocialAccountType = "person"
    metadata: dict[str, Any] = field(default_factory=dict)
    # Page/channel-specific token to store instead of the user token (Meta pages).
    tokens: OAuthTokens | None = None


@dataclass
class PublishedPost:
    external_post_id: str
    url: str = ""
    simulated: bool = False


class SocialPlatformClient(ABC):
    """Minimal contract required to connect and publish to one platform."""

    platform: SocialPlatform
    capabilities: PlatformLimits

    def __init__(self) -> None:
        self.platform_limits = get_limits(self.platform)

    def default_scopes(self, account_type: SocialAccountType) -> list[str]:
        return []

    def pkce_pair(self, state: str) -> tuple[str, str]:
        """Return (code_verifier, code_challenge) for PKCE platforms.

        The verifier is persisted with the OAuth state by `SocialService` and
        handed back to `exchange_code`; non-PKCE platforms return empty strings.
        """
        return ("", "")

    @abstractmethod
    def authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        code_challenge: str = "",
    ) -> str: ...

    @abstractmethod
    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str = ""
    ) -> OAuthTokens: ...

    async def refresh_tokens(self, tokens: OAuthTokens) -> OAuthTokens:
        return tokens

    async def revoke(self, tokens: OAuthTokens) -> None:
        return None

    async def fetch_linked_accounts(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> list[SocialIdentity]:
        """Discover accounts linked to an already-connected account.

        Meta uses this to find the Instagram Professional account linked to a
        Facebook Page. Platforms without linked accounts return an empty list.
        """
        return []

    @abstractmethod
    async def fetch_identities(
        self, tokens: OAuthTokens, *, account_type: SocialAccountType = "person"
    ) -> list[SocialIdentity]: ...

    @abstractmethod
    async def publish(
        self,
        *,
        account: SocialAccount,
        tokens: OAuthTokens,
        draft: SocialPostDraft,
    ) -> PublishedPost: ...

    @abstractmethod
    async def get_post(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]: ...

    async def fetch_post_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        """Return only metrics the platform API actually provides for one post."""
        return {}

    async def fetch_account_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> dict[str, Any]:
        """Return only metrics the platform API actually provides for an account."""
        return {}

    async def aclose(self) -> None:
        return None


def build_social_client(
    platform: SocialPlatform, settings: Settings
) -> SocialPlatformClient:
    """Build one platform client. Mock mode is network-free and deterministic."""
    if platform not in PLATFORMS:
        raise ConfigurationRequiredError(
            f"Unsupported social platform '{platform}'. Supported: "
            + ", ".join(PLATFORMS)
        )
    if settings.social_mode == "mock":
        from fillip_content.integrations.social.mock import MockSocialClient

        return MockSocialClient(platform)

    if platform == "linkedin":
        missing = []
        if not settings.linkedin_client_id.strip():
            missing.append("LINKEDIN_CLIENT_ID")
        if not settings.linkedin_client_secret.get_secret_value().strip():
            missing.append("LINKEDIN_CLIENT_SECRET")
        if missing:
            raise ConfigurationRequiredError(
                "SOCIAL_MODE=live requires LinkedIn app credentials: "
                + ", ".join(missing)
                + ". Set them in .env or use SOCIAL_MODE=mock."
            )
        from fillip_content.integrations.social.linkedin import LinkedInClient

        return LinkedInClient(settings)

    if platform in ("facebook", "instagram"):
        missing = []
        if not settings.meta_app_id.strip():
            missing.append("META_APP_ID")
        if not settings.meta_app_secret.get_secret_value().strip():
            missing.append("META_APP_SECRET")
        if missing:
            raise ConfigurationRequiredError(
                "SOCIAL_MODE=live requires Meta app credentials for "
                f"{platform}: " + ", ".join(missing)
                + ". Set them in .env or use SOCIAL_MODE=mock."
            )
        from fillip_content.integrations.social.meta import MetaGraphClient

        return MetaGraphClient(platform, settings)

    if platform == "x":
        missing = []
        if not settings.x_client_id.strip():
            missing.append("X_CLIENT_ID")
        if not settings.x_client_secret.get_secret_value().strip():
            missing.append("X_CLIENT_SECRET")
        if missing:
            raise ConfigurationRequiredError(
                "SOCIAL_MODE=live requires X app credentials: "
                + ", ".join(missing)
                + ". Set them in .env or use SOCIAL_MODE=mock."
            )
        from fillip_content.integrations.social.x import XClient

        return XClient(settings)

    if platform == "youtube":
        missing = []
        if not settings.youtube_client_id.strip():
            missing.append("YOUTUBE_CLIENT_ID")
        if not settings.youtube_client_secret.get_secret_value().strip():
            missing.append("YOUTUBE_CLIENT_SECRET")
        if missing:
            raise ConfigurationRequiredError(
                "SOCIAL_MODE=live requires YouTube/Google app credentials: "
                + ", ".join(missing)
                + ". Set them in .env or use SOCIAL_MODE=mock."
            )
        from fillip_content.integrations.social.youtube import YouTubeClient

        return YouTubeClient(settings)

    raise ConfigurationRequiredError(
        f"{platform} live publishing is not implemented yet. Implement and test it "
        "before enabling it; SOCIAL_MODE=mock is available for development."
    )
