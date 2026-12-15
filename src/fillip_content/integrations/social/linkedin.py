"""LinkedIn integration using the official OAuth 2.0 and REST APIs.

Member posting uses `w_member_social`. Page posting requires LinkedIn's Community
Management API, `w_organization_social` + `r_organization_admin`, and an approved
app. Image posts use LinkedIn's initialize-upload → binary upload flow.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlencode

import httpx

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    SocialAuthError,
    SocialPermissionError,
    SocialRateLimitError,
    SocialRequestError,
)
from fillip_content.integrations.social.base import (
    OAuthTokens,
    PublishedPost,
    SocialIdentity,
    SocialPlatformClient,
)
from fillip_content.integrations.social.limits import LIMITS, compose_text
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPostDraft,
)

_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
_REVOKE_URL = "https://www.linkedin.com/oauth/v2/revoke"
_API = "https://api.linkedin.com"
_MAX_IMAGE_BYTES = 8 * 1024 * 1024

_MEMBER_SCOPES = ["openid", "profile", "w_member_social"]
_PAGE_SCOPES = ["openid", "profile", "w_organization_social", "r_organization_admin"]

_IMAGE_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
}


class LinkedInClient(SocialPlatformClient):
    platform = "linkedin"
    capabilities = LIMITS["linkedin"]

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__()
        self._client_id = settings.linkedin_client_id.strip()
        self._client_secret = settings.linkedin_client_secret.get_secret_value().strip()
        self._api_version = settings.linkedin_api_version.strip()
        self._client = httpx.AsyncClient(
            timeout=settings.linkedin_timeout_seconds, transport=transport
        )

    # ------------------------------------------------------------------ oauth

    def default_scopes(self, account_type: SocialAccountType) -> list[str]:
        return list(_PAGE_SCOPES if account_type == "page" else _MEMBER_SCOPES)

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
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": " ".join(scopes or _MEMBER_SCOPES),
            }
        )
        return f"{_AUTH_URL}?{query}"

    async def _token_request(self, data: dict[str, str]) -> OAuthTokens:
        payload = {
            **data,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        try:
            response = await self._client.post(
                _TOKEN_URL,
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"LinkedIn token request failed: {type(exc).__name__}. Check network."
            ) from exc
        if response.status_code in (400, 401):
            raise SocialAuthError(
                "LinkedIn rejected the authorization code or app credentials "
                f"(HTTP {response.status_code}): {response.text[:200]}"
            )
        if response.status_code >= 400:
            self._check(response, "token request")
        try:
            body = response.json()
        except ValueError as exc:
            raise SocialRequestError(
                "LinkedIn returned a non-JSON token response."
            ) from exc
        tokens = OAuthTokens.from_response(body)
        if not tokens.access_token:
            raise SocialAuthError("LinkedIn token response did not include an access token.")
        return tokens

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str = ""
    ) -> OAuthTokens:
        return await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            }
        )

    async def refresh_tokens(self, tokens: OAuthTokens) -> OAuthTokens:
        if not tokens.refresh_token:
            raise SocialAuthError(
                "LinkedIn did not return a refresh token; reconnect the account. "
                "Programmatic refresh tokens must be enabled on the LinkedIn app."
            )
        return await self._token_request(
            {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token}
        )

    async def revoke(self, tokens: OAuthTokens) -> None:
        if not tokens.access_token:
            return
        try:
            await self._client.post(
                _REVOKE_URL,
                data={
                    "token": tokens.access_token,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError:
            # Disconnecting locally must still succeed if revoke is unreachable.
            return

    # ------------------------------------------------------------------ errors

    def _check(self, response: httpx.Response, action: str) -> None:
        if response.status_code < 400:
            return
        if response.status_code == 401:
            raise SocialAuthError(
                f"LinkedIn authorization failed during {action}. The token may have "
                "expired; reconnect the account."
            )
        if response.status_code == 403:
            raise SocialPermissionError(
                f"LinkedIn denied {action}. The app or account lacks the required "
                "scope; page posting also needs the Community Management API."
            )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            raise SocialRateLimitError(
                f"LinkedIn rate limit reached during {action}. Retry later.",
                retry_after=int(retry_after) if (retry_after or "").isdigit() else None,
            )
        if response.status_code >= 500:
            raise SocialRequestError(
                f"LinkedIn service error during {action} (HTTP {response.status_code}). "
                "Retry later."
            )
        raise SocialRequestError(
            f"LinkedIn rejected {action} (HTTP {response.status_code}): "
            f"{response.text[:300]}"
        )

    def _headers(self, tokens: OAuthTokens, *, json_body: bool = True) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {tokens.access_token}",
            "LinkedIn-Version": self._api_version,
            "X-Restli-Protocol-Version": "2.0.0",
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    async def _get_json(
        self, path: str, tokens: OAuthTokens, action: str
    ) -> dict[str, Any]:
        try:
            response = await self._client.get(
                f"{_API}{path}", headers=self._headers(tokens, json_body=False)
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"LinkedIn {action} failed: {type(exc).__name__}. Check network."
            ) from exc
        self._check(response, action)
        try:
            payload = response.json()
        except ValueError as exc:
            raise SocialRequestError(
                f"LinkedIn returned a non-JSON response during {action}."
            ) from exc
        return payload if isinstance(payload, dict) else {}

    # --------------------------------------------------------------- identities

    async def fetch_identities(
        self, tokens: OAuthTokens, *, account_type: SocialAccountType = "person"
    ) -> list[SocialIdentity]:
        if account_type == "channel":
            raise SocialRequestError(
                "LinkedIn does not have channels; use account_type 'person' or 'page'."
            )
        if account_type == "page":
            return await self._fetch_pages(tokens)
        payload = await self._get_json("/v2/userinfo", tokens, "userinfo")
        sub = str(payload.get("sub") or "").strip()
        if not sub:
            raise SocialAuthError("LinkedIn userinfo did not return a member id.")
        name = str(payload.get("name") or "").strip()
        if not name:
            name = " ".join(
                part
                for part in (
                    str(payload.get("given_name") or "").strip(),
                    str(payload.get("family_name") or "").strip(),
                )
                if part
            )
        return [
            SocialIdentity(
                external_id=f"urn:li:person:{sub}",
                display_name=name or "LinkedIn member",
                username=str(payload.get("email") or sub),
                account_type="person",
                metadata={"picture": payload.get("picture") or ""},
            )
        ]

    async def _fetch_pages(self, tokens: OAuthTokens) -> list[SocialIdentity]:
        payload = await self._get_json(
            "/rest/organizationAcls?q=roleAssignee&role=ADMINISTRATOR&state=APPROVED",
            tokens,
            "page lookup",
        )
        identities: list[SocialIdentity] = []
        for element in payload.get("elements") or []:
            if not isinstance(element, dict):
                continue
            urn = str(element.get("organization") or "").strip()
            if not urn:
                continue
            org_id = urn.rsplit(":", 1)[-1]
            name = ""
            try:
                org = await self._get_json(
                    f"/rest/organizations/{quote(org_id, safe='')}",
                    tokens,
                    "organization lookup",
                )
                name = str(org.get("localizedName") or "").strip()
            except SocialRequestError:
                name = ""
            identities.append(
                SocialIdentity(
                    external_id=urn,
                    display_name=name or f"LinkedIn Page {org_id}",
                    username=org_id,
                    account_type="page",
                )
            )
        return identities

    # ---------------------------------------------------------------- publishing

    async def _download_image(self, url: str) -> tuple[bytes, str]:
        try:
            response = await self._client.get(url)
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"LinkedIn image download failed: {type(exc).__name__}."
            ) from exc
        if response.status_code >= 400:
            raise SocialRequestError(
                f"LinkedIn image URL returned HTTP {response.status_code}."
            )
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        content = response.content
        if not content:
            raise SocialRequestError("LinkedIn image download returned no data.")
        if len(content) > _MAX_IMAGE_BYTES:
            raise SocialRequestError("LinkedIn image exceeds the 8 MiB limit.")
        if mime and mime not in _IMAGE_TYPES:
            raise SocialRequestError(
                f"LinkedIn image type '{mime}' is not supported; use PNG/JPEG/GIF/WebP."
            )
        return content, mime or "application/octet-stream"

    async def _upload_image(
        self, *, owner: str, image_url: str, tokens: OAuthTokens
    ) -> str:
        content, mime = await self._download_image(image_url)
        try:
            response = await self._client.post(
                f"{_API}/rest/images?action=initializeUpload",
                json={"initializeUploadRequest": {"owner": owner}},
                headers=self._headers(tokens),
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"LinkedIn image upload initialization failed: {type(exc).__name__}."
            ) from exc
        self._check(response, "image upload initialization")
        payload = response.json() if response.content else {}
        value = payload.get("value") if isinstance(payload, dict) else {}
        upload_url = str((value or {}).get("uploadUrl") or "")
        image_urn = str((value or {}).get("image") or "")
        if not upload_url or not image_urn:
            raise SocialRequestError(
                "LinkedIn did not return an upload URL and image URN."
            )

        try:
            upload = await self._client.put(
                upload_url, content=content, headers={"Content-Type": mime}
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"LinkedIn image upload failed: {type(exc).__name__}."
            ) from exc
        if upload.status_code >= 400:
            raise SocialRequestError(
                f"LinkedIn image upload returned HTTP {upload.status_code}."
            )
        return image_urn

    async def publish(
        self,
        *,
        account: SocialAccount,
        tokens: OAuthTokens,
        draft: SocialPostDraft,
    ) -> PublishedPost:
        if draft.video_url:
            raise SocialRequestError(
                "LinkedIn video publishing is not implemented yet; publish text or an "
                "image, or use another platform for video."
            )
        if not account.external_id:
            raise SocialAuthError(
                "LinkedIn account is missing its author URN; reconnect the account."
            )

        visibility = {
            "public": "PUBLIC",
            "connections": "CONNECTIONS",
            "private": "LOGGED_IN",
        }[draft.visibility]
        body: dict[str, Any] = {
            "author": account.external_id,
            "commentary": compose_text(draft),
            "visibility": visibility,
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }

        if draft.image_url:
            image_urn = await self._upload_image(
                owner=account.external_id,
                image_url=draft.image_url,
                tokens=tokens,
            )
            body["content"] = {
                "media": {
                    "id": image_urn,
                    "altText": (draft.title or "Article illustration")[:120],
                }
            }

        try:
            response = await self._client.post(
                f"{_API}/rest/posts",
                json=body,
                headers=self._headers(tokens),
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"LinkedIn publish request failed: {type(exc).__name__}. Check network."
            ) from exc
        self._check(response, "post creation")

        external_id = response.headers.get("x-restli-id", "").strip()
        if not external_id:
            try:
                payload = response.json()
                external_id = str((payload or {}).get("id") or "").strip()
            except ValueError:
                external_id = ""
        if not external_id:
            raise SocialRequestError(
                "LinkedIn accepted the post but did not return a post id."
            )
        return PublishedPost(
            external_post_id=external_id,
            url=f"https://www.linkedin.com/feed/update/{external_id}",
        )

    async def get_post(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        payload = await self._get_json(
            f"/rest/posts/{quote(external_post_id, safe='')}",
            tokens,
            "post lookup",
        )
        return payload

    async def aclose(self) -> None:
        await self._client.aclose()
