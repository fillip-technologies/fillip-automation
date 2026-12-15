"""X (Twitter) integration using OAuth 2.0 PKCE and the v2 API.

Authorization uses PKCE (S256) with scopes `tweet.read tweet.write users.read
media.write offline.access`. Text posts use `POST /2/tweets`; media uploads use
the chunked `POST /2/media/upload` INIT/APPEND/FINALIZE flow. Tweet length is
the free-tier 280 characters (Premium allows more via the API, but the declared
limit stays conservative and documented in `limits.py`).
"""

from __future__ import annotations

import asyncio
import base64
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
    generate_pkce_pair,
)
from fillip_content.integrations.social.limits import LIMITS, compose_text
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPostDraft,
)

_API = "https://api.twitter.com/2"
_AUTH_URL = "https://twitter.com/i/oauth2/authorize"
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_MAX_VIDEO_BYTES = 512 * 1024 * 1024
_SEGMENT_SIZE = 1024 * 1024

_SCOPES = ["tweet.read", "tweet.write", "users.read", "media.write", "offline.access"]

_IMAGE_CATEGORY = {"image/png": "tweet_image", "image/jpeg": "tweet_image",
                   "image/gif": "tweet_gif", "image/webp": "tweet_image"}
_VIDEO_CATEGORY = {"video/mp4": "tweet_video", "video/quicktime": "tweet_video"}


def _guess_mime(url: str, fallback: str = "") -> str:
    path = urlparse(url).path.lower()
    guessed, _ = mimetypes.guess_type(path)
    return (guessed or fallback or "").split(";")[0].strip().lower()


class XClient(SocialPlatformClient):
    platform = "x"
    capabilities = LIMITS["x"]

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__()
        self._client_id = settings.x_client_id.strip()
        self._client_secret = settings.x_client_secret.get_secret_value().strip()
        self._client = httpx.AsyncClient(
            timeout=settings.x_timeout_seconds, transport=transport
        )
        self._pending: dict[str, str] = {}

    # ------------------------------------------------------------------ oauth

    def default_scopes(self, account_type: SocialAccountType) -> list[str]:
        return list(_SCOPES)

    def pkce_pair(self, state: str) -> tuple[str, str]:
        verifier, challenge = generate_pkce_pair()
        self._pending[state] = verifier
        return verifier, challenge

    def authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        code_challenge: str = "",
    ) -> str:
        if not code_challenge:
            # Direct calls (tests/scripts) may omit the challenge from
            # SocialService; generate one and remember the verifier in-memory.
            verifier, code_challenge = self.pkce_pair(state)
            self._pending[state] = verifier
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": " ".join(scopes or _SCOPES),
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{_AUTH_URL}?{query}"

    def _basic_auth(self) -> dict[str, str]:
        raw = f"{self._client_id}:{self._client_secret}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}

    async def _token_request(self, data: dict[str, str]) -> OAuthTokens:
        try:
            response = await self._client.post(
                f"{_API}/oauth2/token",
                data=data,
                headers={
                    **self._basic_auth(),
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"X token request failed: {type(exc).__name__}. Check network."
            ) from exc
        self._check(response, "token request")
        try:
            body = response.json()
        except ValueError as exc:
            raise SocialRequestError("X returned a non-JSON token response.") from exc
        tokens = OAuthTokens.from_response(body if isinstance(body, dict) else {})
        if not tokens.access_token:
            raise SocialAuthError("X token response did not include an access token.")
        return tokens

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str = ""
    ) -> OAuthTokens:
        verifier = code_verifier.strip()
        if not verifier and len(self._pending) == 1:
            verifier = next(iter(self._pending.values()))
        if not verifier:
            raise SocialAuthError(
                "X OAuth requires a PKCE code verifier. Start the connection "
                "again with start_social_connection."
            )
        self._pending = {k: v for k, v in self._pending.items() if v != verifier}
        return await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            }
        )

    async def refresh_tokens(self, tokens: OAuthTokens) -> OAuthTokens:
        if not tokens.refresh_token:
            raise SocialAuthError(
                "X did not return a refresh token; reconnect the account. "
                "The offline.access scope is required for refresh tokens."
            )
        return await self._token_request(
            {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token}
        )

    async def revoke(self, tokens: OAuthTokens) -> None:
        if not tokens.access_token:
            return
        try:
            await self._client.post(
                f"{_API}/oauth2/revoke",
                data={"token": tokens.access_token, "token_type_hint": "access_token"},
                headers={
                    **self._basic_auth(),
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        except httpx.HTTPError:
            return

    # ------------------------------------------------------------------ errors

    def _check(self, response: httpx.Response, action: str) -> None:
        if response.status_code < 400:
            return
        detail = ""
        try:
            body = response.json()
            if isinstance(body, dict):
                err = body.get("detail") or body.get("title") or ""
                detail = f" {err}" if err else ""
                if body.get("errors"):
                    detail += f" {body['errors']}"
        except ValueError:
            detail = f" {response.text[:200]}" if response.text else ""
        if response.status_code == 401:
            raise SocialAuthError(
                f"X authorization failed during {action}.{detail} "
                "The token may have expired; reconnect the account."
            )
        if response.status_code == 403:
            raise SocialPermissionError(
                f"X denied {action}.{detail} Check app permissions, account "
                "standing and the developer tier."
            )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            reset = response.headers.get("x-rate-limit-reset")
            seconds: int | None = None
            if (retry_after or "").isdigit():
                seconds = int(retry_after)
            elif (reset or "").isdigit():
                import time

                seconds = max(0, int(reset) - int(time.time()))
            raise SocialRateLimitError(
                f"X rate limit reached during {action}.{detail} Retry later.",
                retry_after=seconds,
            )
        if response.status_code >= 500:
            raise SocialRequestError(
                f"X service error during {action} "
                f"(HTTP {response.status_code}). Retry later."
            )
        raise SocialRequestError(
            f"X rejected {action} (HTTP {response.status_code}).{detail}"
        )

    def _headers(self, tokens: OAuthTokens) -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens.access_token}"}

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        tokens: OAuthTokens,
        action: str,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(
                method,
                f"{_API}{path}",
                params=params,
                json=json_body,
                headers=self._headers(tokens),
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"X {action} failed: {type(exc).__name__}. Check network."
            ) from exc
        self._check(response, action)
        if not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise SocialRequestError(
                f"X returned a non-JSON response during {action}."
            ) from exc
        return payload if isinstance(payload, dict) else {}

    # --------------------------------------------------------------- identities

    async def fetch_identities(
        self, tokens: OAuthTokens, *, account_type: SocialAccountType = "person"
    ) -> list[SocialIdentity]:
        if account_type != "person":
            raise SocialRequestError(
                "X accounts are personal accounts; use account_type 'person'."
            )
        payload = await self._request_json(
            "GET",
            "/users/me",
            tokens=tokens,
            action="userinfo lookup",
            params={"user.fields": "id,name,username,profile_image_url"},
        )
        data = payload.get("data") or {}
        user_id = str(data.get("id") or "").strip()
        if not user_id:
            raise SocialAuthError("X userinfo did not return a user id.")
        username = str(data.get("username") or "").strip()
        return [
            SocialIdentity(
                external_id=user_id,
                display_name=str(data.get("name") or username or "X account"),
                username=username,
                account_type="person",
                metadata={"profile_image_url": data.get("profile_image_url") or ""},
            )
        ]

    # ------------------------------------------------------------------ media

    async def _download(self, url: str) -> tuple[bytes, str]:
        try:
            response = await self._client.get(url)
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"X media download failed: {type(exc).__name__}."
            ) from exc
        if response.status_code >= 400:
            raise SocialRequestError(
                f"X media URL returned HTTP {response.status_code}."
            )
        content = response.content
        if not content:
            raise SocialRequestError("X media download returned no data.")
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if not mime or mime == "application/octet-stream":
            mime = _guess_mime(url, mime)
        return content, mime

    async def _upload_media(
        self, *, tokens: OAuthTokens, url: str, is_video: bool
    ) -> str:
        content, mime = await self._download(url)
        if is_video:
            category = _VIDEO_CATEGORY.get(mime)
            if not category:
                raise SocialRequestError(
                    f"X video type '{mime}' is not supported; use MP4 or MOV."
                )
            if len(content) > _MAX_VIDEO_BYTES:
                raise SocialRequestError("X video exceeds the 512 MiB limit.")
        else:
            category = _IMAGE_CATEGORY.get(mime)
            if not category:
                raise SocialRequestError(
                    f"X image type '{mime}' is not supported; use PNG/JPEG/GIF/WebP."
                )
            if len(content) > _MAX_IMAGE_BYTES:
                raise SocialRequestError("X image exceeds the 5 MiB limit.")

        headers = self._headers(tokens)
        try:
            init = await self._client.post(
                f"{_API}/media/upload",
                data={
                    "command": "INIT",
                    "total_bytes": str(len(content)),
                    "media_type": mime,
                    "media_category": category,
                },
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"X media upload initialization failed: {type(exc).__name__}."
            ) from exc
        self._check(init, "media upload initialization")
        try:
            init_body = init.json()
        except ValueError as exc:
            raise SocialRequestError("X returned a non-JSON media init response.") from exc
        media_id = str((init_body.get("data") or {}).get("media_id_string") or "")
        if not media_id:
            raise SocialRequestError("X did not return a media id.")

        segments = [
            content[i : i + _SEGMENT_SIZE]
            for i in range(0, len(content), _SEGMENT_SIZE)
        ] or [b""]
        for index, segment in enumerate(segments):
            try:
                append = await self._client.post(
                    f"{_API}/media/upload",
                    data={
                        "command": "APPEND",
                        "media_id": media_id,
                        "segment_index": str(index),
                    },
                    files={"media": ("media", segment, mime)},
                    headers=headers,
                )
            except httpx.HTTPError as exc:
                raise SocialRequestError(
                    f"X media upload segment failed: {type(exc).__name__}."
                ) from exc
            self._check(append, "media upload segment")

        try:
            final = await self._client.post(
                f"{_API}/media/upload",
                data={"command": "FINALIZE", "media_id": media_id},
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"X media upload finalize failed: {type(exc).__name__}."
            ) from exc
        self._check(final, "media upload finalize")
        try:
            final_body = final.json()
        except ValueError:
            final_body = {}
        processing = (final_body.get("data") or {}).get("processing_info") or {}
        state = str(processing.get("state") or "")
        if state and state not in ("succeeded",):
            for _ in range(10):
                await asyncio.sleep(2)
                try:
                    status_resp = await self._client.post(
                        f"{_API}/media/upload",
                        data={"command": "STATUS", "media_id": media_id},
                        headers=headers,
                    )
                except httpx.HTTPError as exc:
                    raise SocialRequestError(
                        f"X media status check failed: {type(exc).__name__}."
                    ) from exc
                self._check(status_resp, "media upload status")
                try:
                    body = status_resp.json()
                except ValueError:
                    body = {}
                info = (body.get("data") or {}).get("processing_info") or {}
                check_after = info.get("check_after_secs")
                if check_after:
                    await asyncio.sleep(min(int(check_after), 10))
                state = str(info.get("state") or "")
                if state == "succeeded":
                    break
                if state == "failed":
                    err = info.get("error") or {}
                    raise SocialRequestError(
                        f"X media processing failed: {err.get('message') or 'unknown error'}"
                    )
            if state != "succeeded":
                raise SocialRequestError(
                    "X media processing did not finish in time. Retry later."
                )
        return media_id

    # ---------------------------------------------------------------- publishing

    async def publish(
        self,
        *,
        account: SocialAccount,
        tokens: OAuthTokens,
        draft: SocialPostDraft,
    ) -> PublishedPost:
        if draft.video_url and draft.image_url:
            raise SocialRequestError(
                "X posts accept either an image or a video, not both."
            )
        media_ids: list[str] = []
        if draft.video_url:
            media_ids.append(
                await self._upload_media(tokens=tokens, url=draft.video_url, is_video=True)
            )
        elif draft.image_url:
            media_ids.append(
                await self._upload_media(tokens=tokens, url=draft.image_url, is_video=False)
            )

        body: dict[str, Any] = {"text": compose_text(draft)}
        if media_ids:
            body["media"] = {"media_ids": media_ids}
        payload = await self._request_json(
            "POST", "/tweets", tokens=tokens, action="tweet creation", json_body=body
        )
        tweet_id = str((payload.get("data") or {}).get("id") or "").strip()
        if not tweet_id:
            raise SocialRequestError("X accepted the post but did not return a tweet id.")
        username = (account.username or "").lstrip("@")
        url = f"https://x.com/{username}/status/{tweet_id}" if username else ""
        return PublishedPost(external_post_id=tweet_id, url=url)

    async def get_post(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        return await self._request_json(
            "GET",
            f"/tweets/{external_post_id}",
            tokens=tokens,
            action="tweet lookup",
            params={"tweet.fields": "created_at,public_metrics"},
        )

    # ---------------------------------------------------------------- analytics

    async def fetch_post_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        payload = await self.get_post(
            account=account, tokens=tokens, external_post_id=external_post_id
        )
        metrics = (payload.get("data") or {}).get("public_metrics") or {}
        return {str(k): v for k, v in metrics.items() if isinstance(v, (int, float))}

    async def fetch_account_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> dict[str, Any]:
        payload = await self._request_json(
            "GET",
            "/users/me",
            tokens=tokens,
            action="account metrics lookup",
            params={"user.fields": "public_metrics"},
        )
        metrics = (payload.get("data") or {}).get("public_metrics") or {}
        return {str(k): v for k, v in metrics.items() if isinstance(v, (int, float))}

    async def aclose(self) -> None:
        await self._client.aclose()
