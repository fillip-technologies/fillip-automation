"""Facebook Pages and Instagram Business publishing via the Meta Graph API.

Facebook posting uses a Page access token (`pages_manage_posts`). Instagram
Business publishing uses the linked Page token to create a media container and
then publish it (`instagram_content_publish`). Video/Reels upload is not
implemented yet; image and text posts are supported.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from fillip_content.config.settings import Settings
from fillip_content.errors import (
    ConfigurationRequiredError,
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
from fillip_content.integrations.social.limits import compose_text
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPlatform,
    SocialPostDraft,
)

_FACEBOOK_SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
]
_INSTAGRAM_SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "instagram_basic",
    "instagram_content_publish",
]
_PAGE_FIELDS = (
    "id,name,access_token,instagram_business_account{id,username}"
)


def _normalize_version(value: str) -> str:
    version = (value or "").strip()
    if not version:
        return "v23.0"
    return version if version.startswith("v") else f"v{version}"


class MetaGraphClient(SocialPlatformClient):
    """One client for both Facebook Pages and Instagram Business accounts."""

    def __init__(
        self,
        platform: SocialPlatform,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if platform not in ("facebook", "instagram"):
            raise ConfigurationRequiredError(
                f"MetaGraphClient does not support platform '{platform}'."
            )
        self.platform = platform
        super().__init__()
        self.capabilities = self.platform_limits
        self._version = _normalize_version(settings.meta_graph_version)
        self._base = f"https://graph.facebook.com/{self._version}"
        self._oauth_base = f"https://www.facebook.com/{self._version}"
        self._app_id = settings.meta_app_id.strip()
        self._app_secret = settings.meta_app_secret.get_secret_value().strip()
        self._client = httpx.AsyncClient(
            timeout=settings.meta_timeout_seconds, transport=transport
        )

    # ------------------------------------------------------------------ oauth

    def default_scopes(self, account_type: SocialAccountType) -> list[str]:
        return list(
            _INSTAGRAM_SCOPES if self.platform == "instagram" else _FACEBOOK_SCOPES
        )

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
                "client_id": self._app_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "response_type": "code",
                "scope": ",".join(scopes or self.default_scopes("page")),
            }
        )
        return f"{self._oauth_base}/dialog/oauth?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str = ""
    ) -> OAuthTokens:
        # Send the app secret in the body, never in the query string, so it does
        # not end up in proxy/access logs.
        short_lived = OAuthTokens.from_response(
            await self._request(
                "POST",
                "/oauth/access_token",
                data={
                    "client_id": self._app_id,
                    "client_secret": self._app_secret,
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
                action="token exchange",
            )
        )
        if not short_lived.access_token:
            raise SocialAuthError(
                "Meta token response did not include an access token."
            )

        # Page tokens minted from a short-lived user token are short-lived too.
        # Exchange for a long-lived user token first, then fetch Page tokens.
        tokens = await self._exchange_long_lived(short_lived.access_token)
        tokens.scopes = tokens.scopes or self.default_scopes("page")
        return tokens

    async def _exchange_long_lived(self, access_token: str) -> OAuthTokens:
        payload = await self._request(
            "POST",
            "/oauth/access_token",
            data={
                "grant_type": "fb_exchange_token",
                "client_id": self._app_id,
                "client_secret": self._app_secret,
                "fb_exchange_token": access_token,
            },
            action="long-lived token exchange",
        )
        tokens = OAuthTokens.from_response(payload)
        if not tokens.access_token:
            raise SocialAuthError(
                "Meta did not return a long-lived user access token. "
                "Check the app's Facebook Login settings and try connecting again."
            )
        return tokens

    async def refresh_tokens(self, tokens: OAuthTokens) -> OAuthTokens:
        # Facebook/Instagram publish with a Page access token. A Page token cannot
        # be exchanged for a new token with `fb_exchange_token` (that only accepts
        # a *user* token, which is deliberately never persisted). Page tokens are
        # long-lived, so a fresh one requires the user to reconnect.
        raise SocialAuthError(
            "Meta Page access tokens cannot be refreshed with the stored token. "
            "Reconnect the Facebook/Instagram account to obtain a new Page token."
        )

    # ------------------------------------------------------------------ errors

    def _raise(self, response: httpx.Response, action: str) -> None:
        if response.status_code < 400:
            return
        try:
            body = response.json()
        except ValueError:
            body = {}
        error = body.get("error") if isinstance(body, dict) else {}
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or "").strip()
        if not message:
            message = "no error details were returned"
        code = error.get("code")
        subcode = error.get("error_subcode")
        trace = error.get("fbtrace_id")
        detail = ""
        if code is not None:
            detail = f" (code {code}"
            if subcode is not None:
                detail += f"/{subcode}"
            if trace:
                detail += f", trace {trace}"
            detail += ")"

        if response.status_code == 429 or code in (4, 17, 32, 613):
            retry_after: int | None = None
            raw_retry = response.headers.get("retry-after", "")
            try:
                retry_after = max(0, int(float(raw_retry)))
            except (TypeError, ValueError):
                retry_after = None
            raise SocialRateLimitError(
                f"Meta rate limit reached during {action}{detail}: {message}",
                retry_after=retry_after,
            )
        if response.status_code == 401 or code == 190:
            raise SocialAuthError(
                f"Meta authorization failed during {action}{detail}: {message}. "
                "Reconnect the account."
            )
        if response.status_code == 403 or code in (10, 200, 299):
            raise SocialPermissionError(
                f"Meta denied {action}{detail}: {message}. Check app review, scopes "
                "and the account's Page role."
            )
        if response.status_code >= 500:
            raise SocialRequestError(
                f"Meta service error during {action} (HTTP {response.status_code}). "
                "Retry later."
            )
        raise SocialRequestError(
            f"Meta rejected {action} (HTTP {response.status_code}){detail}: {message}"
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        token: str = "",
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        action: str,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if token and self._app_secret:
            # Required when the Meta app enables "Require App Secret" and a
            # best practice even when it is optional. The proof is derived from
            # the token and never logs the secret or token.
            params = dict(params or {})
            params["appsecret_proof"] = hmac.new(
                self._app_secret.encode("utf-8"),
                token.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
        try:
            response = await self._client.request(
                method,
                f"{self._base}{path}",
                params=params,
                data=data,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"Meta {action} failed: {type(exc).__name__}. Check network."
            ) from exc
        self._raise(response, action)
        if response.status_code == 204 or not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise SocialRequestError(
                f"Meta returned a non-JSON response during {action}."
            ) from exc
        return payload if isinstance(payload, dict) else {"data": payload}

    # --------------------------------------------------------------- identities

    async def fetch_identities(
        self, tokens: OAuthTokens, *, account_type: SocialAccountType = "person"
    ) -> list[SocialIdentity]:
        payload = await self._request(
            "GET",
            "/me/accounts",
            token=tokens.access_token,
            params={"fields": _PAGE_FIELDS, "limit": "100"},
            action="page lookup",
        )
        identities: list[SocialIdentity] = []
        for page in payload.get("data") or []:
            if not isinstance(page, dict):
                continue
            page_id = str(page.get("id") or "").strip()
            page_token = str(page.get("access_token") or "").strip()
            page_name = str(page.get("name") or "").strip()
            if not page_id or not page_token:
                continue
            page_tokens = OAuthTokens(
                access_token=page_token,
                scopes=self.default_scopes("page"),
            )
            if self.platform == "facebook":
                identities.append(
                    SocialIdentity(
                        external_id=page_id,
                        display_name=page_name or f"Facebook Page {page_id}",
                        username=page_id,
                        account_type="page",
                        metadata={"page_id": page_id},
                        tokens=page_tokens,
                    )
                )
                continue

            identity = self._instagram_identity(page, page_tokens)
            if identity is not None:
                identities.append(identity)
        return identities

    @staticmethod
    def _instagram_identity(
        page: dict[str, Any], page_tokens: OAuthTokens
    ) -> SocialIdentity | None:
        instagram = page.get("instagram_business_account") or page.get(
            "connected_instagram_account"
        )
        instagram = instagram if isinstance(instagram, dict) else {}
        ig_id = str(instagram.get("id") or "").strip()
        if not ig_id:
            return None
        username = str(instagram.get("username") or "").strip()
        page_id = str(page.get("id") or "").strip()
        return SocialIdentity(
            external_id=ig_id,
            display_name=username or f"Instagram Business {ig_id}",
            username=username,
            account_type="page",
            metadata={
                "page_id": page_id,
                "instagram_business_account_id": ig_id,
            },
            tokens=page_tokens,
        )

    async def fetch_linked_instagram(
        self, *, page_id: str, tokens: OAuthTokens
    ) -> SocialIdentity | None:
        """Return the Instagram Professional account linked to one Facebook Page."""
        payload = await self._request(
            "GET",
            f"/{page_id}",
            token=tokens.access_token,
            params={
                "fields": (
                    "id,name,instagram_business_account{id,username},"
                    "connected_instagram_account{id,username}"
                )
            },
            action="Instagram account lookup",
        )
        payload = dict(payload)
        payload.setdefault("id", page_id)
        return self._instagram_identity(payload, tokens)

    async def fetch_linked_accounts(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> list[SocialIdentity]:
        if account.platform != "facebook":
            return []
        identity = await self.fetch_linked_instagram(
            page_id=account.external_id, tokens=tokens
        )
        return [identity] if identity is not None else []

    # ---------------------------------------------------------------- publishing

    async def publish(
        self,
        *,
        account: SocialAccount,
        tokens: OAuthTokens,
        draft: SocialPostDraft,
    ) -> PublishedPost:
        if draft.video_url:
            raise SocialRequestError(
                f"{self.platform_limits.label} video publishing is not implemented "
                "yet; publish text or an image."
            )
        if draft.image_url:
            await self._verify_public_image(draft.image_url)
        if self.platform == "facebook":
            return await self._publish_facebook(account, tokens, draft)
        return await self._publish_instagram(account, tokens, draft)

    async def _verify_public_image(self, url: str) -> None:
        """Fail before publishing unless Meta can fetch the image over the internet.

        Instagram (and Facebook photo posts) fetch the URL server-side. Localhost,
        private addresses and non-image responses are rejected with a clear error
        instead of surfacing as an opaque platform failure.
        """
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise SocialRequestError(
                "The image_url must be an absolute http(s) URL that Meta can fetch."
            )
        self._reject_non_public_host(parsed.hostname)
        def content_type(response: httpx.Response) -> str:
            return (
                response.headers.get("content-type", "")
                .split(";")[0]
                .strip()
                .lower()
            )

        try:
            response = await self._client.request(
                "HEAD", url, follow_redirects=True
            )
            # Some CDNs reject HEAD or omit Content-Type on it. Retry with a
            # one-byte ranged GET before rejecting a valid image.
            if response.status_code in (400, 403, 405, 501) or not content_type(
                response
            ).startswith("image/"):
                ranged = await self._client.request(
                    "GET",
                    url,
                    headers={"Range": "bytes=0-0"},
                    follow_redirects=True,
                )
                if ranged.status_code < 400:
                    response = ranged
        except httpx.HTTPError as exc:
            raise SocialRequestError(
                f"The image_url could not be reached before publishing "
                f"({type(exc).__name__}). Use a publicly accessible image URL."
            ) from exc
        if response.status_code >= 400:
            raise SocialRequestError(
                f"The image_url returned HTTP {response.status_code} before "
                "publishing. Use a publicly accessible image URL."
            )
        self._reject_non_public_host(urlparse(str(response.url)).hostname or "")
        mime = content_type(response)
        if not mime.startswith("image/"):
            raise SocialRequestError(
                "The image_url did not return an image content type "
                f"({mime or 'unknown'}). Meta requires a direct image URL."
            )

    @staticmethod
    def _reject_non_public_host(host: str) -> None:
        value = (host or "").strip().lower().strip("[]")
        if not value:
            raise SocialRequestError("The image_url has no hostname.")
        if value in ("localhost", "localhost.localdomain") or value.endswith(
            (".local", ".internal", ".localhost")
        ):
            raise SocialRequestError(
                "The image_url must be publicly accessible; local/internal hosts "
                "cannot be fetched by Meta."
            )
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return
        if not address.is_global:
            raise SocialRequestError(
                "The image_url must be publicly accessible; private or loopback "
                "addresses cannot be fetched by Meta."
            )

    async def _publish_facebook(
        self, account: SocialAccount, tokens: OAuthTokens, draft: SocialPostDraft
    ) -> PublishedPost:
        text = compose_text(draft)
        if draft.image_url:
            payload = await self._request(
                "POST",
                f"/{account.external_id}/photos",
                token=tokens.access_token,
                data={"url": draft.image_url, "caption": text},
                action="Facebook photo post",
            )
            post_id = str(payload.get("post_id") or payload.get("id") or "").strip()
        else:
            payload = await self._request(
                "POST",
                f"/{account.external_id}/feed",
                token=tokens.access_token,
                data={"message": text},
                action="Facebook feed post",
            )
            post_id = str(payload.get("id") or "").strip()
        if not post_id:
            raise SocialRequestError(
                "Facebook accepted the request but returned no post id."
            )
        url = await self._facebook_permalink(
            account=account, tokens=tokens, post_id=post_id
        )
        return PublishedPost(
            external_post_id=post_id,
            url=url or self._facebook_post_url(post_id),
        )

    @staticmethod
    def _facebook_post_url(post_id: str) -> str:
        page_id, separator, story_id = post_id.partition("_")
        if separator and page_id and story_id:
            return f"https://www.facebook.com/{page_id}/posts/{story_id}"
        return f"https://www.facebook.com/{post_id}"

    async def _facebook_permalink(
        self, *, account: SocialAccount, tokens: OAuthTokens, post_id: str
    ) -> str:
        """Ask Graph for the canonical permalink; fall back to a constructed URL."""
        try:
            payload = await self._request(
                "GET",
                f"/{post_id}",
                token=tokens.access_token,
                params={"fields": "permalink_url"},
                action="Facebook permalink lookup",
            )
        except SocialRequestError:
            return ""
        return str(payload.get("permalink_url") or "").strip()

    async def _publish_instagram(
        self, account: SocialAccount, tokens: OAuthTokens, draft: SocialPostDraft
    ) -> PublishedPost:
        if not draft.image_url:
            raise SocialRequestError(
                "Instagram requires an image_url; video/Reels publishing is not "
                "implemented yet."
            )
        container = await self._request(
            "POST",
            f"/{account.external_id}/media",
            token=tokens.access_token,
            data={"image_url": draft.image_url, "caption": compose_text(draft)},
            action="Instagram media container",
        )
        creation_id = str(container.get("id") or "").strip()
        if not creation_id:
            raise SocialRequestError(
                "Instagram did not return a media container id."
            )

        finished = False
        for attempt in range(6):
            status = await self._request(
                "GET",
                f"/{creation_id}",
                token=tokens.access_token,
                params={"fields": "status_code"},
                action="Instagram media status",
            )
            state = str(status.get("status_code") or "")
            if state == "FINISHED":
                finished = True
                break
            if state in ("ERROR", "EXPIRED"):
                raise SocialRequestError(
                    f"Instagram media container failed with status '{state}'."
                )
            if attempt < 5:
                await asyncio.sleep(1)
        if not finished:
            raise SocialRequestError(
                "Instagram media container did not finish processing in time. "
                "Retry later."
            )

        published = await self._request(
            "POST",
            f"/{account.external_id}/media_publish",
            token=tokens.access_token,
            data={"creation_id": creation_id},
            action="Instagram publish",
        )
        media_id = str(published.get("id") or "").strip()
        if not media_id:
            raise SocialRequestError("Instagram did not return a published media id.")

        permalink = ""
        try:
            info = await self._request(
                "GET",
                f"/{media_id}",
                token=tokens.access_token,
                params={"fields": "permalink"},
                action="Instagram permalink lookup",
            )
            permalink = str(info.get("permalink") or "").strip()
        except SocialRequestError:
            permalink = ""
        if not permalink and account.username:
            permalink = f"https://www.instagram.com/{account.username}/"
        return PublishedPost(external_post_id=media_id, url=permalink)

    async def get_post(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        fields = (
            "id,permalink_url,created_time,status_type"
            if self.platform == "facebook"
            else "id,permalink,caption,timestamp,media_type"
        )
        return await self._request(
            "GET",
            f"/{external_post_id}",
            token=tokens.access_token,
            params={"fields": fields},
            action=f"{self.platform_limits.label} post lookup",
        )

    # ---------------------------------------------------------------- analytics

    async def fetch_post_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens, external_post_id: str
    ) -> dict[str, Any]:
        if self.platform == "facebook":
            payload = await self._request(
                "GET",
                f"/{external_post_id}",
                token=tokens.access_token,
                params={
                    "fields": (
                        "reactions.summary(true),"
                        "comments.summary(true),shares"
                    )
                },
                action="Facebook post metrics",
            )
            metrics: dict[str, Any] = {}
            reactions = payload.get("reactions") or {}
            if isinstance(reactions, dict) and isinstance(
                reactions.get("total_count"), (int, float)
            ):
                metrics["reactions"] = reactions["total_count"]
            comments = payload.get("comments") or {}
            if isinstance(comments, dict) and isinstance(
                comments.get("total_count"), (int, float)
            ):
                metrics["comments"] = comments["total_count"]
            shares = payload.get("shares") or {}
            if isinstance(shares, dict) and isinstance(
                shares.get("count"), (int, float)
            ):
                metrics["shares"] = shares["count"]
            return metrics

        payload = await self._request(
            "GET",
            f"/{external_post_id}",
            token=tokens.access_token,
            params={"fields": "like_count,comments_count"},
            action="Instagram post metrics",
        )
        metrics = {}
        for key in ("like_count", "comments_count"):
            value = payload.get(key)
            if isinstance(value, (int, float)):
                metrics[key] = value
        # Reach/impressions need the insights endpoint and extra permissions;
        # include them only when the API actually returns them.
        try:
            insights = await self._request(
                "GET",
                f"/{external_post_id}/insights",
                token=tokens.access_token,
                params={"metric": "reach,impressions,saved,shares"},
                action="Instagram post insights",
            )
            for entry in insights.get("data") or []:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("name") or "")
                values = entry.get("values") or []
                if name and values and isinstance(values[0], dict):
                    value = values[0].get("value")
                    if isinstance(value, (int, float)):
                        metrics[name] = value
        except SocialRequestError:
            pass
        return metrics

    async def fetch_account_metrics(
        self, *, account: SocialAccount, tokens: OAuthTokens
    ) -> dict[str, Any]:
        fields = (
            "fan_count,followers_count"
            if self.platform == "facebook"
            else "followers_count,media_count"
        )
        payload = await self._request(
            "GET",
            f"/{account.external_id}",
            token=tokens.access_token,
            params={"fields": fields},
            action=f"{self.platform_limits.label} account metrics",
        )
        return {
            str(key): value
            for key, value in payload.items()
            if isinstance(value, (int, float))
        }

    async def aclose(self) -> None:
        await self._client.aclose()
