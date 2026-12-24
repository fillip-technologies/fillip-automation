"""Administrator authentication service: bootstrap, login, sessions and CLI ops.

Security properties:
* Passwords are hashed with Argon2id and never logged or returned.
* Session tokens are random 256-bit values stored only as SHA-256 hashes.
* Unknown identifiers and inactive accounts still perform a dummy password
  verification to reduce timing differences.
* Repeated failed logins are tracked in MySQL (per client key + identifier)
  with a temporary lockout, in addition to the dashboard's IP rate limiter.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fillip_content.errors import (
    AdminValidationError,
    AuthLockedError,
    DatabaseUnavailableError,
    InvalidCredentialsError,
)

from .database import MySQLConfig, MySQLDatabase
from .models import AdminPublic, AdminRecord, LoginResult
from .passwords import (
    hash_password,
    password_needs_rehash,
    validate_password_strength,
    verify_dummy_password,
    verify_password,
)
from .repository import AdminRepository, MySQLAdminRepository

_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,512}$")
_TOKEN_HASH_CONTEXT = b"fillip-admin-session:"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _token_hash(token: str) -> str:
    return hashlib.sha256(_TOKEN_HASH_CONTEXT + token.encode("utf-8")).hexdigest()


def _throttle_key(identifier: str, ip_address: str) -> str:
    normalized = (identifier or "").strip().lower()
    ip = (ip_address or "unknown").strip()[:128]
    return hashlib.sha256(f"{ip}|{normalized}".encode("utf-8")).hexdigest()


def normalize_email(email: str) -> str:
    value = (email or "").strip().lower()
    if not value or len(value) > 254 or not _EMAIL_RE.fullmatch(value):
        raise AdminValidationError("Enter a valid administrator email address.")
    return value


def normalize_username(username: str) -> str:
    value = (username or "").strip()
    if not _USERNAME_RE.fullmatch(value):
        raise AdminValidationError(
            "Username must be 3-64 characters using letters, numbers, dot, "
            "underscore or hyphen."
        )
    return value


def _safe_display_name(display_name: str, fallback: str) -> str:
    cleaned = " ".join((display_name or "").split())
    if len(cleaned) > 120:
        raise AdminValidationError("Display name must be 120 characters or fewer.")
    return cleaned or fallback


class AdminAuthService:
    def __init__(
        self,
        repository: AdminRepository,
        *,
        session_ttl_seconds: int = 43200,
        max_login_attempts: int = 5,
        lockout_seconds: int = 900,
        failure_reset_seconds: int = 900,
        touch_interval_seconds: int = 300,
    ) -> None:
        self.repository = repository
        self.session_ttl_seconds = max(300, min(int(session_ttl_seconds), 604800))
        self.max_login_attempts = max(1, min(int(max_login_attempts), 50))
        self.lockout_seconds = max(30, min(int(lockout_seconds), 86400))
        self.failure_reset_seconds = max(60, int(failure_reset_seconds))
        self.touch_interval_seconds = max(30, int(touch_interval_seconds))
        self._initialized = False

    @classmethod
    def from_settings(cls, settings: Any) -> "AdminAuthService":
        config = MySQLConfig.from_settings(settings)
        database = MySQLDatabase(config)
        repository = MySQLAdminRepository(database)
        return cls(
            repository,
            session_ttl_seconds=getattr(settings, "admin_session_ttl_seconds", 43200),
            max_login_attempts=getattr(settings, "admin_login_max_attempts", 5),
            lockout_seconds=getattr(settings, "admin_lockout_seconds", 900),
        )

    @property
    def engine(self) -> str:
        return getattr(self.repository, "engine", "unknown")

    async def _run(self, func: Any, *args: Any, **kwargs: Any) -> Any:
        if getattr(self.repository, "use_thread", False):
            return await asyncio.to_thread(func, *args, **kwargs)
        return func(*args, **kwargs)

    async def _hash(self, password: str) -> str:
        return await asyncio.to_thread(hash_password, password)

    async def _verify(self, password_hash: str, password: str) -> bool:
        return await asyncio.to_thread(verify_password, password_hash, password)

    async def _dummy_verify(self, password: str) -> None:
        await asyncio.to_thread(verify_dummy_password, password)

    async def initialize(self) -> list[int]:
        applied = await self._run(self.repository.initialize)
        self._initialized = True
        return list(applied or [])

    async def health(self) -> dict[str, Any]:
        try:
            ok = bool(await self._run(self.repository.health))
        except Exception:  # noqa: BLE001 - health checks never crash
            ok = False
        return {
            "status": "ok" if ok else "unavailable",
            "engine": self.engine,
        }

    async def setup_required(self) -> bool:
        return (await self._run(self.repository.count_admins)) == 0

    async def bootstrap_initial_admin(
        self,
        *,
        email: str,
        username: str,
        password: str,
        display_name: str = "",
    ) -> AdminPublic | None:
        """Create the first administrator only when no administrator exists."""
        if (await self._run(self.repository.count_admins)) > 0:
            return None
        admin = await self.create_admin(
            email=email,
            username=username,
            password=password,
            display_name=display_name,
        )
        return admin

    async def create_admin(
        self,
        *,
        email: str,
        username: str,
        password: str,
        display_name: str = "",
    ) -> AdminPublic:
        clean_email = normalize_email(email)
        clean_username = normalize_username(username)
        normalized_username = clean_username.lower()
        display = _safe_display_name(display_name, clean_username)
        validate_password_strength(password, identifier=clean_username)
        email_local = clean_email.split("@", 1)[0]
        if len(email_local) >= 3 and email_local in password.lower():
            raise AdminValidationError(
                "Password must not contain the email local part or username."
            )
        existing = await self._run(self.repository.find_admin, clean_email)
        if existing is not None:
            raise AdminValidationError(
                "An administrator with that email or username already exists."
            )
        existing_username = await self._run(
            self.repository.find_admin, normalized_username
        )
        if existing_username is not None:
            raise AdminValidationError(
                "An administrator with that email or username already exists."
            )
        password_hash = await self._hash(password)
        now = _utcnow()
        record = await self._run(
            self.repository.create_admin,
            email=clean_email,
            username=normalized_username,
            password_hash=password_hash,
            display_name=display,
            now=now,
        )
        return AdminPublic.from_record(record)

    async def list_admins(self) -> list[AdminPublic]:
        records = await self._run(self.repository.list_admins)
        return [AdminPublic.from_record(record) for record in records]

    async def authenticate_with_token(self, token: str) -> LoginResult | None:
        """Validate ADMIN_TOKEN and create a session for a bootstrap administrator.

        Used by dashboard API clients and the login endpoint when
        ``ADMIN_TOKEN`` is set in the backend process environment. The token is
        never returned or logged.
        """
        admin_token = os.environ.get("ADMIN_TOKEN", "").strip()
        if not admin_token or not token or not hmac.compare_digest(token, admin_token):
            return None

        now = _utcnow()
        admin = await self._run(self.repository.find_admin, "admin-token-admin")
        if admin is None:
            password_hash = await self._hash(secrets.token_urlsafe(32))
            admin = await self._run(
                self.repository.create_admin,
                email="admin-token-admin@fillip.local",
                username="admin-token-admin",
                password_hash=password_hash,
                display_name="Administrator",
                now=now,
            )
        session_token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(seconds=self.session_ttl_seconds)
        await self._run(
            self.repository.create_session,
            admin_id=admin.id,
            token_hash=_token_hash(session_token),
            created_at=now,
            expires_at=expires_at,
            ip_address="",
            user_agent="dashboard-token-login",
        )
        refreshed = await self._run(self.repository.get_admin, admin.id)
        return LoginResult(
            token=session_token,
            expires_at=expires_at,
            ttl_seconds=self.session_ttl_seconds,
            admin=AdminPublic.from_record(refreshed or admin),
        )

    async def authenticate(
        self,
        identifier: str,
        password: str,
        *,
        ip_address: str = "unknown",
        user_agent: str = "",
    ) -> LoginResult:
        clean_identifier = (identifier or "").strip()
        if not clean_identifier or len(clean_identifier) > 254 or not password:
            raise InvalidCredentialsError("Invalid email/username or password.")
        if len(password) > 1024:
            raise InvalidCredentialsError("Invalid email/username or password.")

        now = _utcnow()
        throttle_key = _throttle_key(clean_identifier, ip_address)
        locked_until = await self._run(
            self.repository.get_lock, throttle_key, now
        )
        if locked_until is not None:
            retry_after = max(
                1, int(math.ceil((locked_until - now).total_seconds()))
            )
            raise AuthLockedError(
                "Too many failed sign-in attempts. Please wait and try again.",
                retry_after=retry_after,
            )

        admin = await self._run(self.repository.find_admin, clean_identifier)
        if admin is None or not admin.is_active:
            await self._dummy_verify(password)
            new_lock = await self._run(
                self.repository.register_login_failure,
                throttle_key,
                now,
                max_attempts=self.max_login_attempts,
                lockout_seconds=self.lockout_seconds,
                reset_seconds=self.failure_reset_seconds,
            )
            if new_lock is not None:
                retry_after = max(
                    1, int(math.ceil((new_lock - now).total_seconds()))
                )
                raise AuthLockedError(
                    "Too many failed sign-in attempts. Please wait and try again.",
                    retry_after=retry_after,
                )
            raise InvalidCredentialsError("Invalid email/username or password.")

        valid = await self._verify(admin.password_hash, password)
        if not valid:
            new_lock = await self._run(
                self.repository.register_login_failure,
                throttle_key,
                now,
                max_attempts=self.max_login_attempts,
                lockout_seconds=self.lockout_seconds,
                reset_seconds=self.failure_reset_seconds,
            )
            if new_lock is not None:
                retry_after = max(
                    1, int(math.ceil((new_lock - now).total_seconds()))
                )
                raise AuthLockedError(
                    "Too many failed sign-in attempts. Please wait and try again.",
                    retry_after=retry_after,
                )
            raise InvalidCredentialsError("Invalid email/username or password.")

        if password_needs_rehash(admin.password_hash):
            new_hash = await self._hash(password)
            await self._run(
                self.repository.update_password, admin.id, new_hash, now
            )
        await self._run(self.repository.clear_login_failures, throttle_key)
        await self._run(self.repository.update_last_login, admin.id, now)
        try:
            await self._run(self.repository.purge_expired_sessions, now)
        except Exception:  # noqa: BLE001 - cleanup must not block login
            pass

        token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(seconds=self.session_ttl_seconds)
        await self._run(
            self.repository.create_session,
            admin_id=admin.id,
            token_hash=_token_hash(token),
            created_at=now,
            expires_at=expires_at,
            ip_address=ip_address or "",
            user_agent=(user_agent or "")[:512],
        )
        refreshed = await self._run(self.repository.get_admin, admin.id)
        return LoginResult(
            token=token,
            expires_at=expires_at,
            ttl_seconds=self.session_ttl_seconds,
            admin=AdminPublic.from_record(refreshed or admin),
        )

    async def validate_session(
        self, token: str, *, touch: bool = True
    ) -> AdminPublic | None:
        if not token or not _TOKEN_RE.fullmatch(token):
            return None
        token_hash = _token_hash(token)
        result = await self._run(
            self.repository.get_session_by_hash, token_hash
        )
        if result is None:
            return None
        session, admin = result.session, result.admin
        now = _utcnow()
        if session.revoked_at is not None:
            return None
        if session.expires_at <= now:
            return None
        if not admin.is_active:
            return None
        if touch:
            last_seen = session.last_seen_at or session.created_at
            if (now - last_seen).total_seconds() >= self.touch_interval_seconds:
                try:
                    await self._run(self.repository.touch_session, session.id, now)
                except Exception:  # noqa: BLE001 - validation still succeeds
                    pass
        return AdminPublic.from_record(admin)

    async def revoke_session(self, token: str) -> bool:
        if not token or not _TOKEN_RE.fullmatch(token):
            return False
        await self._run(
            self.repository.revoke_session, _token_hash(token), _utcnow()
        )
        return True

    async def change_password(self, admin_id: int, new_password: str) -> None:
        record = await self._run(self.repository.get_admin, int(admin_id))
        if record is None:
            raise AdminValidationError("Administrator not found.")
        validate_password_strength(new_password, identifier=record.username)
        email_local = record.email.split("@", 1)[0]
        if len(email_local) >= 3 and email_local in new_password.lower():
            raise AdminValidationError(
                "Password must not contain the email local part or username."
            )
        now = _utcnow()
        password_hash = await self._hash(new_password)
        await self._run(
            self.repository.update_password, record.id, password_hash, now
        )
        await self._run(self.repository.revoke_admin_sessions, record.id, now)

    async def set_admin_active(self, admin_id: int, active: bool) -> None:
        record = await self._run(self.repository.get_admin, int(admin_id))
        if record is None:
            raise AdminValidationError("Administrator not found.")
        if not active:
            active_count = await self._run(self.repository.count_active_admins)
            if record.is_active and active_count <= 1:
                raise AdminValidationError(
                    "At least one active administrator account is required."
                )
        now = _utcnow()
        await self._run(self.repository.set_active, record.id, bool(active), now)
        if not active:
            await self._run(self.repository.revoke_admin_sessions, record.id, now)

    async def delete_admin(self, admin_id: int) -> None:
        record = await self._run(self.repository.get_admin, int(admin_id))
        if record is None:
            raise AdminValidationError("Administrator not found.")
        total = await self._run(self.repository.count_admins)
        if total <= 1:
            raise AdminValidationError(
                "At least one administrator account is required."
            )
        await self._run(self.repository.delete_admin, record.id)

    async def aclose(self) -> None:
        close = getattr(self.repository, "close", None)
        if callable(close):
            await self._run(close)


def bootstrap_from_settings(
    service: AdminAuthService, settings: Any
) -> tuple[dict[str, str] | None, bool]:
    """Validate optional INITIAL_ADMIN_* bootstrap values.

    Returns ``(payload, should_bootstrap)``. Raises AdminValidationError when
    only some of the initial-admin variables are set or values are invalid.
    The caller must only apply the payload when no administrator exists.
    """
    email = str(getattr(settings, "initial_admin_email", "") or "").strip()
    username = str(getattr(settings, "initial_admin_username", "") or "").strip()
    secret = getattr(settings, "initial_admin_password", "")
    getter = getattr(secret, "get_secret_value", None)
    password = str(getter() if callable(getter) else (secret or ""))
    display = str(getattr(settings, "initial_admin_display_name", "") or "").strip()
    provided = [bool(email), bool(username), bool(password)]
    if not any(provided):
        return None, False
    if not all(provided):
        raise AdminValidationError(
            "INITIAL_ADMIN_EMAIL, INITIAL_ADMIN_USERNAME and "
            "INITIAL_ADMIN_PASSWORD must all be set to create the first "
            "administrator."
        )
    normalize_email(email)
    normalize_username(username)
    validate_password_strength(password, identifier=username)
    invalid_reason = ""
    try:
        validate_password_strength(password, identifier=username)
    except AdminValidationError as exc:
        invalid_reason = str(exc)
    if not invalid_reason:
        email_local = normalize_email(email).split("@", 1)[0]
        if len(email_local) >= 3 and email_local in password.lower():
            invalid_reason = (
                "Password must not contain the email local part or username."
            )
    if invalid_reason:
        raise AdminValidationError(invalid_reason)
    return (
        {
            "email": email,
            "username": username,
            "password": password,
            "display_name": display,
        },
        True,
    )
