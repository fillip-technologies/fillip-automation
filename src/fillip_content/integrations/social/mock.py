"""Deterministic, network-free social adapters for development and tests."""

from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import urlencode

from fillip_content.errors import SocialAuthError
from fillip_content.integrations.social.base import (
    OAuthTokens,
    PublishedPost,
    SocialIdentity,
    SocialPlatformClient,
)
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPlatform,
    SocialPostDraft,
)

_LABEL = {
    "linkedin": "Mock LinkedIn",
    "facebook": "Mock Facebook Page",
    "instagram": "Mock Instagram Business",
    "x": "Mock X Account",
    "youtube": "Mock YouTube Channel",
}


class MockSocialClient(SocialPlatformClient):
    """Simulates OAuth and publishing without contacting any platform."""

    def __init__(self, platform: SocialPlatform) -> None:
        self.platform = platform
        super().__init__()

    def default_scopes(self, account_type: SocialAccountType) -> list[str]:
        return ["mock.read", "mock.write"]

    def authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        code_challenge: str = "",
    ) -> str:
        query = urlencode(
            {
                "response_type": "code",
                "client_id": f"mock-{self.platform}-client",
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": " ".join(scopes or self.default_scopes("person")),
                "simulated": "true",
            }
        )
        return f"https://mock.social.local/{self.platform}/authorize?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str = ""
    ) -> OAuthTokens:
        if not (code or "").strip():
            raise SocialAuthError(
                f"Mock {self.platform} authorization requires a non-empty code."
            )
        return OAuthTokens(
            access_token=f"mock-{self.platform}-access-token",
            refresh_token=f"mock-{self.platform}-refresh-token",
            scopes=self.default_scopes("person"),
        )

    async def refresh_tokens(self, tokens: OAuthTokens) -> OAuthTokens:
        return OAuthTokens(
            access_token=f"mock-{self.platform}-access-token-refreshed",
            refresh_token=tokens.refresh_token,
            scopes=tokens.scopes,
        )

    async def fetch_identities(
        self, tokens: OAuthTokens, *, account_type: SocialAccountType = "person"
    ) -> list[SocialIdentity]:
        prefix = {
            "person": "person",
            "page": "organization",
            "channel": "channel",
        }[account_type]
        return [
            SocialIdentity(
                external_id=f"urn:mock:{prefix}:{self.platform}",
                display_name=_LABEL[self.platform],
                username=f"mock_{self.platform}",
                account_type=account_type,
                metadata={"simulated": True},
            )
        ]

    async def publish(
        self,
        *,
        account: SocialAccount,
        tokens: OAuthTokens,
        draft: SocialPostDraft,
    ) -> PublishedPost:
        post_id = f"mock_{self.platform}_{uuid.uuid4().hex[:12]}"
        return PublishedPost(
            external_post_id=post_id,
            url=f"https://mock.social.local/{self.platform}/posts/{post_id}",
            simulated=True,
        )

    async def get_post(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        return {
            "id": external_post_id,
            "status": "PUBLISHED",
            "simulated": True,
        }

    async def fetch_post_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        return {
            "impressions": 1200,
            "reach": 900,
            "likes": 48,
            "comments": 6,
            "shares": 3,
            "simulated": 1,
        }

    async def fetch_account_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> dict[str, Any]:
        return {
            "followers": 250,
            "following": 80,
            "posts": 12,
            "simulated": 1,
        }
