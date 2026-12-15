"""YouTube integration using Google OAuth 2.0 and the YouTube Data API v3.

Publishing requires a video: the client opens a resumable upload session
(`uploadType=resumable`), PUTs the video bytes to the returned session URI and
optionally sets a thumbnail from `image_url`. Unverified Google OAuth apps are
restricted to private videos by Google until the `youtube.upload` scope passes
verification; that restriction is surfaced, never hidden.
"""

from __future__ import annotations

import mimetypes
from typing import Any
from urllib.parse import urlencode, urlparse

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
from fillip_content.integrations.social.limits import LIMITS, compose_description
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPostDraft,
)

_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_API = "https://www.googleapis.com/youtube/v3"
_UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3"

_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

_PRIVACY = {"public": "public", "connections": "unlisted", "private": "private"}


def _guess_mime(url: str) -> str:
    guessed, _ = mimetypes.guess_type(urlparse(url).path.lower())
    return (guessed or "video/mp4").split(";")[0].strip().lower()


class YouTubeClient(SocialPlatformClient):
    platform = "youtube"
    capabilities = LIMITS["youtube"]

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__()
        self._client_id = settings.youtube_client_id.strip()
        self._client_secret = settings.youtube_client_secret.get_secret_value().strip()
        self._category_id = (settings.youtube_default_category_id or "28").strip() or "28"
        self._client = httpx.AsyncClient(
            timeout=settings.youtube_timeout_seconds, transport=transport
        )

    # ------------------------------------------------------------------ oauth

    def default_scopes(self, account_type: SocialAccountType) -> list[str]:
        return list(_SCOPES)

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
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes or _SCOPES),
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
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
                f"YouTube token request failed: {type(exc).__name__}. Check network."
            ) from exc
        self._check(response, "token request")
        try:
            body = response.json()
        except ValueError as exc:
            raise SocialRequestError(
                "YouTube returned a non-JSON token response."
            ) from exc
        tokens = OAuthTokens.from_response(body if isinstance(body, dict) else {})
        if not tokens.access_token:
            raise SocialAuthError(
                "YouTube token response did not include an access token."
            )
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
                "YouTube did not return a refresh token; reconnect the channel. "
                "The consent prompt must return one on first authorization."
            )
        return await self._token_request(
            {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token}
        )

    async def revoke(self, tokens: OAuthTokens) -> None:
        if not tokens.access_token:
            return
        try:
            await self._client.post(
                "https://oauth2.googleapis.com/revoke",
                data={"token": tokens.access_token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError:
            return

    # ------------------------------------------------------------------ errors

    def _check(self, response: httpx.Response, action: str) -> None:
        if response.status_code < 400:
            return
        message = ""
        reason = ""
        try:
            body = response.json()
            err = (body or {}).get("error") or {}
            if isinstance(err, dict):
                message = str(err.get("message") or "")
                errors = err.get("errors") or []
                if errors and isinstance(errors[0], dict):
                    reason = str(errors[0].get("reason") or "")
        except ValueError:
            message = response.text[:200]
        detail = f": {message}" if message else ""
        if reason in ("quotaExceeded", "dailyLimitExceeded", "userRateLimitExceeded"):
            raise SocialRateLimitError(
                f"YouTube quota/rate limit reached during {action} ({reason}){detail}"
            )
        if response.status_code == 429:
            raise SocialRateLimitError(
                f"YouTube rate limit reached during {action}{detail}"
            )
        if response.status_code == 401:
            raise SocialAuthError(
                f"YouTube authorization failed during {action}{detail}. "
                "The token may have expired; reconnect the channel."
            )
        if response.status_code == 403:
            raise SocialPermissionError(
                f"YouTube denied {action}{detail}. Check the channel owner, the "
                "youtube.upload scope verification status and API quota."
            )
        if response.status_code >= 500:
            raise SocialRequestError(
                f"YouTube service error during {action} "
                f"(HTTP {response.status_code}). Retry later."
            )
        raise SocialRequestError(
            f"YouTube rejected {action} (HTTP {response.status_code}){detail}"
        )

    def _headers(self, tokens: OAuthTokens) -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens.access_token}"}

    async def _get_json(
        self,
        path: str,
        *,
        tokens: OAuthTokens,
        action: str,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._client.get(
                f"{_API}{path}", params=params, headers=self._headers(tokens)
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"YouTube {action} failed: {type(exc).__name__}. Check network."
            ) from exc
        self._check(response, action)
        try:
            payload = response.json()
        except ValueError as exc:
            raise SocialRequestError(
                f"YouTube returned a non-JSON response during {action}."
            ) from exc
        return payload if isinstance(payload, dict) else {}

    # --------------------------------------------------------------- identities

    async def fetch_identities(
        self, tokens: OAuthTokens, *, account_type: SocialAccountType = "person"
    ) -> list[SocialIdentity]:
        if account_type != "channel":
            raise SocialRequestError(
                "YouTube connects channels; use account_type 'channel'."
            )
        payload = await self._get_json(
            "/channels",
            tokens=tokens,
            action="channel lookup",
            params={"part": "snippet", "mine": "true"},
        )
        identities: list[SocialIdentity] = []
        for item in payload.get("items") or []:
            if not isinstance(item, dict):
                continue
            channel_id = str(item.get("id") or "").strip()
            if not channel_id:
                continue
            snippet = item.get("snippet") or {}
            identities.append(
                SocialIdentity(
                    external_id=channel_id,
                    display_name=str(snippet.get("title") or f"YouTube channel {channel_id}"),
                    username=str(snippet.get("customUrl") or ""),
                    account_type="channel",
                    metadata={"custom_url": snippet.get("customUrl") or ""},
                )
            )
        return identities

    # ---------------------------------------------------------------- publishing

    async def _download_video(self, url: str) -> tuple[bytes, str]:
        try:
            response = await self._client.get(url)
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"YouTube video download failed: {type(exc).__name__}."
            ) from exc
        if response.status_code >= 400:
            raise SocialRequestError(
                f"YouTube video URL returned HTTP {response.status_code}."
            )
        if not response.content:
            raise SocialRequestError("YouTube video download returned no data.")
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if not mime or mime == "application/octet-stream":
            mime = _guess_mime(url)
        return response.content, mime

    async def _set_thumbnail(
        self, *, tokens: OAuthTokens, video_id: str, image_url: str
    ) -> None:
        """Best-effort thumbnail upload; never fails the publish."""
        try:
            response = await self._client.get(image_url)
            if response.status_code >= 400 or not response.content:
                return
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if not mime or mime == "application/octet-stream":
                mime = _guess_mime(image_url)
            upload = await self._client.post(
                f"{_API}/thumbnails/set",
                params={"videoId": video_id},
                files={"thumbnail": ("thumbnail", response.content, mime)},
                headers=self._headers(tokens),
            )
            if upload.status_code >= 400:
                return
        except httpx.HTTPError:
            return

    async def publish(
        self,
        *,
        account: SocialAccount,
        tokens: OAuthTokens,
        draft: SocialPostDraft,
    ) -> PublishedPost:
        if not draft.video_url:
            raise SocialRequestError(
                "YouTube publishing requires a video_url; an image alone cannot "
                "be published as a video. Use image_url for the thumbnail."
            )
        title = (draft.title or "").strip()
        if not title:
            raise SocialRequestError("YouTube publishing requires a title.")
        video_bytes, mime = await self._download_video(draft.video_url)

        metadata: dict[str, Any] = {
            "snippet": {
                "title": title[:100],
                "description": compose_description(draft)[:5000],
                "tags": list(draft.hashtags)[:15],
                "categoryId": self._category_id,
            },
            "status": {
                "privacyStatus": _PRIVACY.get(draft.visibility, "public"),
                "selfDeclaredMadeForKids": False,
            },
        }
        try:
            init = await self._client.post(
                f"{_UPLOAD_API}/videos",
                params={"uploadType": "resumable", "part": "snippet,status"},
                json=metadata,
                headers={
                    **self._headers(tokens),
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Type": mime,
                    "X-Upload-Content-Length": str(len(video_bytes)),
                },
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"YouTube upload initiation failed: {type(exc).__name__}."
            ) from exc
        self._check(init, "video upload initiation")

        session_uri = init.headers.get("Location", "").strip()
        if not session_uri:
            raise SocialRequestError(
                "YouTube did not return a resumable upload session URI."
            )
        try:
            upload = await self._client.put(
                session_uri,
                content=video_bytes,
                headers={"Content-Type": mime},
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"YouTube video upload failed: {type(exc).__name__}."
            ) from exc
        self._check(upload, "video upload")
        try:
            body = upload.json()
        except ValueError as exc:
            raise SocialRequestError(
                "YouTube returned a non-JSON response for the completed upload."
            ) from exc
        video_id = str((body or {}).get("id") or "").strip()
        if not video_id:
            raise SocialRequestError(
                "YouTube completed the upload but did not return a video id."
            )

        if draft.image_url:
            await self._set_thumbnail(
                tokens=tokens, video_id=video_id, image_url=draft.image_url
            )
        return PublishedPost(
            external_post_id=video_id,
            url=f"https://www.youtube.com/watch?v={video_id}",
        )

    async def get_post(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        payload = await self._get_json(
            "/videos",
            tokens=tokens,
            action="video lookup",
            params={"part": "snippet,status", "id": external_post_id},
        )
        items = payload.get("items") or []
        return items[0] if items and isinstance(items[0], dict) else {}

    # ---------------------------------------------------------------- analytics

    async def fetch_post_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        payload = await self._get_json(
            "/videos",
            tokens=tokens,
            action="video statistics lookup",
            params={"part": "statistics", "id": external_post_id},
        )
        items = payload.get("items") or []
        stats = (items[0].get("statistics") or {}) if items else {}
        result: dict[str, Any] = {}
        for key, value in stats.items():
            try:
                result[str(key)] = int(value)
            except (TypeError, ValueError):
                continue
        return result

    async def fetch_account_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> dict[str, Any]:
        payload = await self._get_json(
            "/channels",
            tokens=tokens,
            action="channel statistics lookup",
            params={"part": "statistics", "mine": "true"},
        )
        items = payload.get("items") or []
        stats = (items[0].get("statistics") or {}) if items else {}
        result: dict[str, Any] = {}
        for key, value in stats.items():
            if isinstance(value, bool):
                continue
            try:
                result[str(key)] = int(value)
            except (TypeError, ValueError):
                continue
        return result

    async def aclose(self) -> None:
        await self._client.aclose()
