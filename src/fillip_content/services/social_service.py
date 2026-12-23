"""Social orchestration: OAuth connections, content, preview, publishing, history."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from fillip_content.ai.base import AIProvider
from fillip_content.ai.prompts import social as social_prompt
from fillip_content.config.settings import Settings
from fillip_content.errors import (
    ConfigurationRequiredError,
    ContentValidationError,
    FillipError,
    SocialAuthError,
    SocialError,
    SocialRequestError,
)
from fillip_content.integrations.cms.base import CMSClient
from fillip_content.integrations.social.base import (
    SocialPlatformClient,
    build_social_client,
)
from fillip_content.integrations.social.callback_server import CallbackServer
from fillip_content.integrations.social.limits import (
    PLATFORMS,
    compose_description,
    compose_text,
    draft_warnings,
    get_limits,
)
from fillip_content.integrations.social.store import SocialStore
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountList,
    SocialAccountType,
    SocialConnectionStart,
    SocialCopy,
    SocialDiagnostic,
    SocialPlatform,
    SocialPlatformCapability,
    SocialPlatformList,
    SocialPost,
    SocialPostDraft,
    SocialPostList,
    SocialPostPreview,
    SocialPublishResult,
    normalize_hashtags,
    utcnow,
)
from fillip_content.utils.logging import get_logger

log = get_logger("social_service")


def _default_redirect_uri(settings: Settings, platform: SocialPlatform) -> str:
    if platform == "linkedin":
        return settings.linkedin_redirect_uri
    if platform in ("facebook", "instagram"):
        return settings.meta_redirect_uri
    if platform == "x":
        return settings.x_redirect_uri
    if platform == "youtube":
        return settings.youtube_redirect_uri
    return "http://127.0.0.1:8765/callback"


class SocialService:
    def __init__(
        self,
        settings: Settings,
        store: SocialStore,
        cms: CMSClient,
        ai_factory: Callable[[], AIProvider],
        *,
        clients: dict[str, SocialPlatformClient] | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.cms = cms
        self._ai_factory = ai_factory
        self._clients: dict[str, SocialPlatformClient] = dict(clients or {})
        self._callbacks: dict[str, CallbackServer] = {}

    # ---------------------------------------------------------------- clients

    def _client(self, platform: SocialPlatform) -> SocialPlatformClient:
        if platform not in PLATFORMS:
            raise ContentValidationError(
                f"Unsupported social platform '{platform}'. Supported: "
                + ", ".join(PLATFORMS)
            )
        if platform not in self._clients:
            self._clients[platform] = build_social_client(platform, self.settings)
        return self._clients[platform]

    def platform_capabilities(self) -> SocialPlatformList:
        items = [
            SocialPlatformCapability(
                platform=limits.platform,
                label=limits.label,
                caption_limit=limits.caption_limit,
                hashtag_limit=limits.hashtag_limit,
                title_limit=limits.title_limit,
                description_limit=limits.description_limit,
                supports_image=limits.supports_image,
                supports_video=limits.supports_video,
                supports_title=limits.supports_title,
                supports_link=limits.supports_link,
                requires_media=limits.requires_media,
                notes=limits.notes,
            )
            for limits in (get_limits(platform) for platform in PLATFORMS)
        ]
        return SocialPlatformList(items=items, total=len(items))

    # --------------------------------------------------------------- connecting

    async def start_connection(
        self, platform: SocialPlatform, *, account_type: SocialAccountType = "person"
    ) -> SocialConnectionStart:
        client = self._client(platform)
        redirect_uri = _default_redirect_uri(self.settings, platform)
        scopes = client.default_scopes(account_type)
        state = secrets.token_urlsafe(24)
        verifier, challenge = client.pkce_pair(state)

        expires_at = await self.store.save_state(
            state,
            platform=platform,
            redirect_uri=redirect_uri,
            account_type=account_type,
            ttl_seconds=self.settings.social_state_ttl_seconds,
            extra={"code_verifier": verifier} if verifier else None,
        )
        instructions = (
            "Open the authorization_url and approve access. If the local callback "
            "listener is active the code is captured automatically and you only "
            "need to call complete_social_connection with this platform and state. "
            "Otherwise paste the code returned by the redirect into "
            "complete_social_connection together with this state."
        )
        if self.settings.social_mode == "live":
            unavailable = await self._ensure_callback_server(redirect_uri)
            if unavailable:
                instructions = (
                    "Open the authorization_url and approve access, then call "
                    "complete_social_connection with the returned code and this "
                    "state. " + unavailable
                )
        return SocialConnectionStart(
            platform=platform,
            authorization_url=client.authorization_url(
                redirect_uri=redirect_uri,
                state=state,
                scopes=scopes,
                code_challenge=challenge,
            ),
            state=state,
            redirect_uri=redirect_uri,
            expires_at=expires_at,
            instructions=instructions,
        )

    async def _ensure_callback_server(self, redirect_uri: str) -> str:
        """Start a local listener once per redirect URI. Returns a warning or ''."""
        existing = self._callbacks.get(redirect_uri)
        if existing is not None and existing.running:
            return ""
        callback = CallbackServer(
            self.settings,
            redirect_uri,
            ttl_seconds=self.settings.social_state_ttl_seconds,
            on_code=self._capture_callback_code,
        )
        try:
            await callback.start()
        except (
            ConfigurationRequiredError,
            OSError,
            ValueError,
        ) as exc:
            log.warning(
                "Local OAuth callback listener unavailable for %s: %s",
                redirect_uri,
                type(exc).__name__,
            )
            return (
                "Local callback capture is unavailable "
                f"({type(exc).__name__}); complete the connection manually with "
                "the code from the redirect URL."
            )
        self._callbacks[redirect_uri] = callback
        return ""

    async def _capture_callback_code(self, state: str, code: str) -> None:
        saved = await self.store.save_state_code(state, code)
        if not saved:
            log.info(
                "Captured OAuth redirect ignored: state was expired or already used."
            )

    async def complete_connection(
        self,
        platform: SocialPlatform,
        *,
        code: str = "",
        state: str,
        external_id: str = "",
    ) -> SocialAccount:
        result = await self.store.consume_state(state)
        if not result:
            raise SocialAuthError(
                "OAuth state is invalid or expired. Start the connection again."
            )
        record = result
        if str(record.get("platform")) != platform:
            raise SocialAuthError(
                "OAuth state does not belong to this platform. Start again."
            )
        client = self._client(platform)
        captured_code = str(record.get("code") or code or "").strip()
        if not captured_code:
            raise SocialAuthError(
                "No authorization code was captured or supplied. Open the "
                "authorization_url, approve access, then retry with the code "
                "from the redirect URL."
            )
        tokens = await client.exchange_code(
            code=captured_code,
            redirect_uri=str(record.get("redirect_uri") or ""),
            code_verifier=str(record.get("code_verifier") or ""),
        )
        account_type: SocialAccountType = record.get("account_type") or "person"
        identities = await client.fetch_identities(
            tokens, account_type=account_type
        )
        if not identities:
            raise SocialAuthError(
                f"No connectable {platform} {account_type} was returned. Check the "
                "app permissions and the account's page/channel access."
            )
        identity = next(
            (
                item
                for item in identities
                if external_id and item.external_id == external_id
            ),
            identities[0],
        )
        # Meta pages return a page-scoped token that must be stored instead of
        # the short-lived user token.
        selected_tokens = identity.tokens or tokens
        account = SocialAccount(
            id=f"sa_{uuid.uuid4().hex[:12]}",
            platform=platform,
            account_type=identity.account_type,
            display_name=identity.display_name,
            external_id=identity.external_id,
            username=identity.username,
            scopes=selected_tokens.scopes
            or client.default_scopes(identity.account_type),
            token_expires_at=selected_tokens.expires_at,
            metadata=identity.metadata,
        )
        await self.store.save_account(account, selected_tokens)
        log.info("Connected %s account %s", platform, account.id)
        return account

    async def list_accounts(
        self, platform: SocialPlatform | None = None, *, refresh: bool = False
    ) -> SocialAccountList:
        try:
            accounts, warnings = await self.store.list_accounts_report(
                None if refresh else platform
            )
        except SocialError:
            raise
        except Exception as exc:  # noqa: BLE001 - convert to a safe tool error
            log.warning("Account listing failed: %s", type(exc).__name__)
            raise SocialRequestError(
                "Could not read connected social accounts: "
                f"{type(exc).__name__}. Check SOCIAL_STORE_PATH permissions and "
                "that the store is valid JSON."
            ) from exc

        if refresh:
            if self.settings.social_mode == "mock":
                warnings.append(
                    "refresh=true is ignored in SOCIAL_MODE=mock; no platform API "
                    "is called."
                )
            else:
                accounts, refresh_warnings = await self._refresh_linked_accounts(
                    accounts
                )
                warnings.extend(refresh_warnings)
            if platform:
                accounts = [item for item in accounts if item.platform == platform]

        warnings.extend(self._account_list_warnings(accounts, platform))
        return SocialAccountList(
            items=accounts,
            total=len(accounts),
            mode=self.settings.social_mode,
            warnings=warnings,
            refreshed=refresh,
        )

    def _account_list_warnings(
        self, accounts: list[SocialAccount], platform: SocialPlatform | None
    ) -> list[str]:
        if self.settings.social_mode == "mock":
            return [
                "SOCIAL_MODE=mock: these accounts are simulated and are not real "
                "Facebook/Instagram connections."
            ]
        warnings: list[str] = []
        if not accounts:
            label = f"{platform} " if platform else ""
            warnings.append(
                f"No connected {label}accounts. Use start_social_connection then "
                "complete_social_connection; list_social_accounts(refresh=true) "
                "can discover an Instagram account linked to a connected Page."
            )
        if platform in (None, "facebook", "instagram") and not self.settings.meta_configured:
            warnings.append(
                "Meta app credentials are incomplete: set META_APP_ID and "
                "META_APP_SECRET for live Facebook/Instagram."
            )
        return warnings

    async def _refresh_linked_accounts(
        self, accounts: list[SocialAccount]
    ) -> tuple[list[SocialAccount], list[str]]:
        """Discover Instagram Professional accounts linked to Facebook Pages."""
        warnings: list[str] = []
        existing = {
            item.external_id for item in accounts if item.platform == "instagram"
        }
        for account in list(accounts):
            if account.platform != "facebook":
                continue
            if not account.external_id:
                warnings.append(
                    f"Facebook account '{account.display_name}' has no Page id; "
                    "reconnect it."
                )
                continue
            try:
                stored, tokens = await self.store.get_account(account.id)
                identities = await self._client(
                    "facebook"
                ).fetch_linked_accounts(account=stored, tokens=tokens)
            except SocialError as exc:
                warnings.append(
                    f"Could not check Instagram linkage for '{account.display_name}': "
                    f"{exc}"
                )
                continue
            except Exception as exc:  # noqa: BLE001 - listing must stay usable
                warnings.append(
                    f"Could not check Instagram linkage for '{account.display_name}': "
                    f"{type(exc).__name__}."
                )
                continue
            if not identities:
                warnings.append(
                    "No Instagram Professional account is linked to Facebook Page "
                    f"'{account.display_name}'."
                )
                continue
            for identity in identities:
                if identity.external_id in existing:
                    continue
                instagram = SocialAccount(
                    id=f"sa_{uuid.uuid4().hex[:12]}",
                    platform="instagram",
                    account_type=identity.account_type,
                    display_name=identity.display_name,
                    external_id=identity.external_id,
                    username=identity.username,
                    scopes=tokens.scopes
                    or self._client("instagram").default_scopes("page"),
                    token_expires_at=tokens.expires_at,
                    metadata=identity.metadata,
                )
                await self.store.save_account(
                    instagram, identity.tokens or tokens
                )
                existing.add(identity.external_id)
                accounts.append(instagram)
                warnings.append(
                    f"Discovered Instagram account '{identity.display_name}' linked "
                    f"to Facebook Page '{account.display_name}'."
                )
                granted = set(tokens.scopes) | set(
                    (identity.tokens.scopes if identity.tokens else [])
                )
                if "instagram_content_publish" not in granted:
                    warnings.append(
                        f"Instagram account '{identity.display_name}' was discovered "
                        "through Facebook Page credentials without the "
                        "instagram_content_publish permission. Reconnect with the "
                        "Instagram platform to grant Instagram publishing scopes."
                    )
        return accounts, warnings

    async def disconnect(self, account_id: str) -> SocialAccount:
        account, tokens = await self.store.get_account(account_id)
        try:
            await self._client(account.platform).revoke(tokens)
        except SocialError as exc:
            log.warning("Token revoke failed for %s: %s", account.id, exc)
        if not await self.store.delete_account(account_id):
            raise SocialAuthError(f"Social account '{account_id}' was not connected.")
        log.info("Disconnected %s account %s", account.platform, account.id)
        return account

    # -------------------------------------------------------------- content

    async def generate_post(
        self,
        *,
        platform: SocialPlatform,
        topic: str,
        account_id: str = "",
        source_blog_id: str = "",
        tone: str = "professional",
        language: str = "",
    ) -> SocialPostDraft:
        limits = get_limits(platform)
        topic = (topic or "").strip()
        blog_context = ""
        link = ""
        if source_blog_id:
            blog = await self.cms.get_blog(source_blog_id)
            topic = topic or blog.title
            blog_context = (
                f"Title: {blog.title}\n"
                f"Excerpt: {blog.excerpt}\n"
                f"Focus keyword: {blog.focus_keyword}\n"
                f"Body: {blog.body_markdown[:1800]}"
            )
            if blog.url and not blog.simulated and limits.supports_link:
                link = blog.url
        if not topic:
            raise ContentValidationError(
                "A topic or source_blog_id is required to generate social content."
            )

        prompt = social_prompt.build_prompt(
            platform=platform,
            label=limits.label,
            topic=topic,
            company_name=self.settings.company_name,
            caption_limit=limits.description_limit
            if limits.supports_title
            else limits.caption_limit,
            hashtag_limit=limits.hashtag_limit,
            tone=tone or "professional",
            language=language or self.settings.default_language,
            blog_context=blog_context,
        )
        ai = self._ai_factory()
        copy = await ai.generate_json(
            prompt=prompt,
            system=social_prompt.SYSTEM,
            schema=SocialCopy,
            max_tokens=min(self.settings.anthropic_max_tokens, 700),
        )
        copy.caption = copy.caption.strip()
        copy.title = copy.title.strip()
        copy.description = copy.description.strip()
        copy.hashtags = normalize_hashtags(copy.hashtags)[: limits.hashtag_limit]
        return SocialPostDraft(
            platform=platform,
            account_id=account_id,
            caption=copy.caption,
            title=copy.title,
            description=copy.description,
            hashtags=copy.hashtags,
            link=link,
        )

    def preview(self, draft: SocialPostDraft) -> SocialPostPreview:
        limits = get_limits(draft.platform)
        warnings = draft_warnings(draft)
        text = compose_description(draft) if limits.supports_title else compose_text(draft)
        return SocialPostPreview(
            platform=draft.platform,
            caption=compose_text(draft),
            title=draft.title,
            description=compose_description(draft),
            hashtags=draft.hashtags,
            link=draft.link,
            character_count=len(text),
            caption_limit=limits.description_limit
            if limits.supports_title
            else limits.caption_limit,
            hashtag_count=len(draft.hashtags),
            hashtag_limit=limits.hashtag_limit,
            valid=not warnings,
            warnings=warnings,
        )

    # -------------------------------------------------------------- publishing

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

    async def _fresh_credentials(
        self, account: SocialAccount, tokens
    ) -> tuple[SocialAccount, object]:
        """Refresh an expired access token once and persist the new one."""
        if not tokens.is_expired():
            return account, tokens
        if not tokens.refresh_token:
            raise SocialAuthError(
                f"The {account.platform} access token has expired and no refresh "
                "token is available; reconnect the account."
            )
        refreshed = await self._client(account.platform).refresh_tokens(tokens)
        if not refreshed.refresh_token and tokens.refresh_token:
            # Google (and some providers) omit the existing refresh token from
            # refresh responses; preserve it so the next refresh still works.
            refreshed.refresh_token = tokens.refresh_token
        if not refreshed.scopes and tokens.scopes:
            refreshed.scopes = list(tokens.scopes)
        updated = account.model_copy(
            update={"token_expires_at": refreshed.expires_at, "updated_at": utcnow()}
        )
        await self.store.save_account(updated, refreshed)
        return updated, refreshed

    async def fresh_credentials(self, account_id: str):
        """Return (account, tokens, client) with an unexpired token when possible."""
        account, tokens = await self.store.get_account(account_id)
        account, tokens = await self._fresh_credentials(account, tokens)
        return account, tokens, self._client(account.platform)

    def client_for(self, platform: SocialPlatform) -> SocialPlatformClient:
        return self._client(platform)

    @staticmethod
    def _idempotency_key(draft: SocialPostDraft) -> str:
        raw = "|".join(
            [
                draft.account_id,
                draft.platform,
                compose_text(draft),
                draft.title,
                draft.image_url,
                draft.video_url,
            ]
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def publish(
        self, draft: SocialPostDraft, *, idempotency_key: str = ""
    ) -> SocialPublishResult:
        if not draft.account_id.strip():
            raise ContentValidationError(
                "A connected account_id is required to publish."
            )
        scheduled_at = (
            self._as_utc(draft.scheduled_at) if draft.scheduled_at else None
        )
        is_future_schedule = (
            scheduled_at is not None and scheduled_at > datetime.now(timezone.utc)
        )

        account, tokens = await self.store.get_account(draft.account_id)
        if account.platform != draft.platform:
            raise ContentValidationError(
                f"Account {account.id} belongs to {account.platform}, not "
                f"{draft.platform}."
            )

        warnings = draft_warnings(draft)
        if warnings:
            raise ContentValidationError(
                f"{get_limits(draft.platform).label} post is not publishable: "
                + " ".join(warnings)
            )

        key = idempotency_key.strip() or self._idempotency_key(draft)
        existing = await self.store.find_post_by_idempotency(key)
        if existing is not None and existing.status in (
            "published",
            "scheduled",
            "publishing",
        ):
            return SocialPublishResult(
                post=existing,
                duplicate=True,
                message=(
                    "Duplicate publication prevented: this post was already "
                    f"{existing.status}."
                ),
            )

        post = SocialPost(
            id=f"sp_{uuid.uuid4().hex[:12]}",
            platform=draft.platform,
            account_id=account.id,
            status="scheduled" if is_future_schedule else "draft",
            caption=compose_text(draft),
            title=draft.title,
            description=compose_description(draft),
            hashtags=draft.hashtags,
            link=draft.link,
            image_url=draft.image_url,
            video_url=draft.video_url,
            idempotency_key=key,
            scheduled_at=scheduled_at if is_future_schedule else None,
        )

        if is_future_schedule:
            await self.store.save_post(post)
            log.info("Scheduled %s post %s for %s", draft.platform, post.id, scheduled_at)
            return SocialPublishResult(
                post=post,
                duplicate=False,
                message=f"Scheduled for {scheduled_at.isoformat()}.",
            )

        account, tokens = await self._fresh_credentials(account, tokens)
        client = self._client(draft.platform)

        try:
            published = await client.publish(
                account=account, tokens=tokens, draft=draft
            )
        except SocialError as exc:
            failed = post.model_copy(
                update={
                    "status": "failed",
                    "error": str(exc),
                    "updated_at": utcnow(),
                }
            )
            await self.store.save_post(failed)
            log.warning("Publish failed for %s: %s", draft.platform, exc)
            raise

        post = post.model_copy(
            update={
                "status": "published",
                "external_post_id": published.external_post_id,
                "url": published.url,
                "simulated": published.simulated,
                "published_at": utcnow(),
                "updated_at": utcnow(),
            }
        )
        await self.store.save_post(post)
        log.info(
            "Published %s post %s (%s)",
            draft.platform,
            post.id,
            "simulated" if post.simulated else "live",
        )
        return SocialPublishResult(
            post=post,
            duplicate=False,
            message=(
                "Simulated publication: SOCIAL_MODE=mock."
                if post.simulated
                else "Published to the platform."
            ),
        )

    async def publish_scheduled_post(self, post_id: str) -> SocialPost:
        """Publish one due scheduled post. Raises SocialError on failure.

        Retry bookkeeping (attempts/backoff) is owned by the automation
        service, so a failure here leaves the stored record untouched.
        """
        post = await self.store.get_post(post_id)
        if post.status != "publishing":
            raise ContentValidationError(
                f"Post {post_id} is not claimed for publishing (status: {post.status})."
            )
        account, tokens = await self.store.get_account(post.account_id)
        if account.platform != post.platform:
            raise ContentValidationError(
                f"Account {account.id} belongs to {account.platform}, not "
                f"{post.platform}."
            )
        account, tokens = await self._fresh_credentials(account, tokens)
        # The stored caption/description are already composed (link/hashtags
        # included), so the synthetic draft carries no extra hashtags/link.
        draft = SocialPostDraft(
            platform=post.platform,
            account_id=post.account_id,
            caption=post.caption,
            title=post.title,
            description=post.description,
            hashtags=[],
            link="",
            image_url=post.image_url,
            video_url=post.video_url,
        )
        published = await self._client(post.platform).publish(
            account=account, tokens=tokens, draft=draft
        )
        updated = post.model_copy(
            update={
                "status": "published",
                "external_post_id": published.external_post_id,
                "url": published.url,
                "simulated": published.simulated,
                "error": "",
                "next_attempt_at": None,
                "published_at": utcnow(),
                "updated_at": utcnow(),
            }
        )
        try:
            await self.store.save_post(updated)
        except FillipError as exc:
            # The platform accepted the post. Never let a local write failure be
            # mistaken for a publish failure that could be retried (duplicate).
            log.error(
                "Published scheduled %s post %s to platform (%s) but could not "
                "save the local record: %s",
                post.platform,
                post.id,
                published.external_post_id,
                type(exc).__name__,
            )
            raise FillipError(
                f"The {post.platform} post was published (id "
                f"{published.external_post_id}) but the local record could not "
                "be updated. Verify the platform before re-scheduling to avoid "
                "a duplicate."
            ) from exc
        log.info(
            "Published scheduled %s post %s (%s)",
            post.platform,
            updated.id,
            "simulated" if updated.simulated else "live",
        )
        return updated

    async def retry_failed_post(self, post_id: str) -> SocialPost:
        """Retry publishing one failed social post using its stored content."""
        post = await self.store.get_post(post_id)
        if post.status != "failed":
            raise ContentValidationError(
                f"Only failed social posts can be retried (status: {post.status})."
            )
        account, tokens = await self.store.get_account(post.account_id)
        if account.platform != post.platform:
            raise ContentValidationError(
                f"Account {account.id} belongs to {account.platform}, not "
                f"{post.platform}."
            )
        account, tokens = await self._fresh_credentials(account, tokens)
        draft = SocialPostDraft(
            platform=post.platform,
            account_id=post.account_id,
            caption=post.caption,
            title=post.title,
            description=post.description,
            hashtags=[],
            link="",
            image_url=post.image_url,
            video_url=post.video_url,
        )
        warnings = draft_warnings(draft)
        if warnings:
            raise ContentValidationError(
                f"{get_limits(post.platform).label} post is not publishable: "
                + " ".join(warnings)
            )
        try:
            published = await self._client(post.platform).publish(
                account=account, tokens=tokens, draft=draft
            )
        except SocialError as exc:
            failed = post.model_copy(
                update={
                    "status": "failed",
                    "error": str(exc),
                    "attempts": post.attempts + 1,
                    "updated_at": utcnow(),
                }
            )
            await self.store.save_post(failed)
            raise
        updated = post.model_copy(
            update={
                "status": "published",
                "external_post_id": published.external_post_id,
                "url": published.url,
                "simulated": published.simulated,
                "error": "",
                "next_attempt_at": None,
                "published_at": utcnow(),
                "updated_at": utcnow(),
            }
        )
        await self.store.save_post(updated)
        log.info(
            "Retried %s post %s (%s)",
            updated.platform,
            updated.id,
            "simulated" if updated.simulated else "live",
        )
        return updated

    async def reschedule_scheduled_post(
        self,
        post_id: str,
        scheduled_at: datetime | str,
        *,
        timezone_name: str = "",
    ) -> SocialPost:
        """Move a scheduled social post to a new future time (UTC stored)."""
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        post = await self.store.get_post(post_id)
        if post.status != "scheduled":
            raise ContentValidationError(
                f"Only scheduled posts can be rescheduled (status: {post.status})."
            )
        tz_name = (
            (timezone_name or "").strip()
            or (self.settings.scheduler_timezone or "").strip()
            or "UTC"
        )
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ContentValidationError(
                f"Unknown timezone '{tz_name}'. Use an IANA timezone such as UTC."
            ) from exc
        if isinstance(scheduled_at, str):
            text = scheduled_at.strip()
            if not text:
                raise ContentValidationError("scheduled_at is required.")
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError as exc:
                raise ContentValidationError(
                    f"Invalid scheduled_at value '{scheduled_at}'."
                ) from exc
        elif isinstance(scheduled_at, datetime):
            parsed = scheduled_at
        else:
            raise ContentValidationError("scheduled_at is required.")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=tz)
        moment_utc = parsed.astimezone(timezone.utc)
        if moment_utc <= datetime.now(timezone.utc):
            raise ContentValidationError(
                "The new scheduled time must be in the future."
            )
        updated = post.model_copy(
            update={
                "scheduled_at": moment_utc,
                "next_attempt_at": None,
                "updated_at": utcnow(),
            }
        )
        await self.store.save_post(updated)
        log.info("Rescheduled %s post %s to %s", updated.platform, updated.id, moment_utc)
        return updated

    async def cancel_scheduled_post(self, post_id: str) -> SocialPost:
        post = await self.store.get_post(post_id)
        if post.status != "scheduled":
            raise ContentValidationError(
                f"Only scheduled posts can be cancelled (status: {post.status})."
            )
        cancelled = post.model_copy(
            update={"status": "cancelled", "updated_at": utcnow()}
        )
        await self.store.save_post(cancelled)
        return cancelled

    # ----------------------------------------------------------------- history

    async def get_post(self, post_id: str) -> SocialPost:
        return await self.store.get_post(post_id)

    async def list_posts(
        self,
        platform: SocialPlatform | None = None,
        *,
        limit: int = 20,
        status=None,
    ) -> SocialPostList:
        posts = await self.store.list_posts(platform, limit, status=status)
        return SocialPostList(items=posts, total=len(posts))

    def diagnostic(self) -> SocialDiagnostic:
        """Return safe diagnostic info: effective redirect URIs and SOCIAL_MODE."""
        from fillip_content.config.settings import _ENV_FILES, _PROJECT_ROOT

        redirect_uris = {
            "linkedin": self.settings.linkedin_redirect_uri,
            "facebook": self.settings.meta_redirect_uri,
            "instagram": self.settings.meta_redirect_uri,
            "x": self.settings.x_redirect_uri,
            "youtube": self.settings.youtube_redirect_uri,
        }
        return SocialDiagnostic(
            social_mode=self.settings.social_mode,
            redirect_uris=redirect_uris,
            meta_configured=self.settings.meta_configured,
            linkedin_configured=self.settings.linkedin_configured,
            x_configured=self.settings.x_configured,
            youtube_configured=self.settings.youtube_configured,
            project_root=str(_PROJECT_ROOT),
            env_files_loaded=[str(p) for p in _ENV_FILES],
        )

    async def aclose(self) -> None:
        for callback in list(self._callbacks.values()):
            try:
                await callback.close()
            except Exception:  # noqa: BLE001 - shutdown must continue
                pass
        self._callbacks.clear()
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()
