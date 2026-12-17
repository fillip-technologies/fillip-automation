"""Encrypted persistent store for social accounts, tokens, posts and OAuth state.

Access/refresh tokens are encrypted with Fernet before touching disk. The key is
read from `SOCIAL_TOKEN_KEY` (a Fernet key or a passphrase, hashed to one) or, for
local development only, generated once into `data/.social_token_key`.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from pydantic import ValidationError

from fillip_content.errors import (
    ConfigurationRequiredError,
    SocialAuthError,
    SocialRequestError,
)
from fillip_content.integrations.social.base import OAuthTokens
from fillip_content.schemas.automation import Automation, AutomationRun
from fillip_content.schemas.social import (
    SocialAccount,
    SocialAccountType,
    SocialPlatform,
    SocialPost,
    SocialPostStatus,
    utcnow,
)
from fillip_content.utils.logging import get_logger

log = get_logger("social")

_EMPTY = {
    "version": 1,
    "accounts": {},
    "posts": {},
    "states": {},
    "idempotency": {},
    "automations": {},
    "runs": {},
    "metric_snapshots": {},
}


def _derive_key(passphrase: str) -> bytes:
    digest = hashlib.sha256(passphrase.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


class SocialStore:
    def __init__(self, path: str | Path, key: str | None = None) -> None:
        self._path = Path(path)
        self._lock_path = self._path.with_suffix(self._path.suffix + ".lock")
        self._key_path = self._path.parent / ".social_token_key"
        self._fernet = Fernet(self._resolve_key(key))
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ locking

    def _try_lock_file(self) -> Any | None:
        """Try to take an exclusive OS lock on the sidecar lock file.

        Returns the open handle on success or ``None`` when another process
        holds the lock. Uses msvcrt on Windows and fcntl on POSIX so multiple
        workers sharing the JSON store cannot corrupt or double-claim records.
        """
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self._lock_path, "a+b")
        except OSError as exc:
            raise SocialRequestError(
                f"Social store lock file '{self._lock_path}' could not be opened "
                f"({type(exc).__name__}). Check SOCIAL_STORE_PATH and permissions."
            ) from exc
        try:
            handle.seek(0, 2)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return None
        return handle

    @staticmethod
    def _unlock_file(handle: Any) -> None:
        try:
            seek = getattr(handle, "seek", None)
            if seek is not None:
                handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                handle.close()
            except OSError:
                pass

    @asynccontextmanager
    async def _exclusive(self) -> AsyncIterator[None]:
        """Serialize store access across tasks *and* processes."""
        async with self._lock:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 10.0
            handle: Any | None = None
            while handle is None:
                handle = await asyncio.to_thread(self._try_lock_file)
                if handle is not None:
                    break
                if loop.time() >= deadline:
                    raise SocialRequestError(
                        f"Social store at '{self._path}' is locked by another "
                        "process. Wait for the active worker to finish or check "
                        "for a stale process holding the lock."
                    )
                await asyncio.sleep(0.05)
            try:
                yield
            finally:
                await asyncio.to_thread(self._unlock_file, handle)

    # ------------------------------------------------------------------ crypto

    def _resolve_key(self, key: str | None) -> bytes:
        raw = (key or "").strip()
        if raw:
            try:
                Fernet(raw.encode("ascii"))
                return raw.encode("ascii")
            except (ValueError, TypeError):
                return _derive_key(raw)

        if self._key_path.exists():
            try:
                existing = self._key_path.read_bytes().strip()
            except OSError as exc:
                raise ConfigurationRequiredError(
                    "The local social token key at "
                    f"'{self._key_path}' could not be read "
                    f"({type(exc).__name__}). Set SOCIAL_TOKEN_KEY explicitly or "
                    "fix the file permissions."
                ) from exc
            try:
                Fernet(existing)
            except (ValueError, TypeError) as exc:
                raise ConfigurationRequiredError(
                    "The local social token key at "
                    f"'{self._key_path}' is not a valid Fernet key. Set "
                    "SOCIAL_TOKEN_KEY explicitly or delete the file so a new key "
                    "can be generated."
                ) from exc
            return existing

        try:
            generated = Fernet.generate_key()
            self._key_path.parent.mkdir(parents=True, exist_ok=True)
            self._key_path.write_bytes(generated)
            try:
                os.chmod(self._key_path, 0o600)
            except OSError:  # pragma: no cover - Windows/best effort
                pass
        except OSError as exc:
            raise ConfigurationRequiredError(
                "SOCIAL_TOKEN_KEY is not set and a local encryption key could not "
                f"be created at '{self._key_path}' ({type(exc).__name__}). Set "
                "SOCIAL_TOKEN_KEY in the MCP server environment, or set "
                "SOCIAL_STORE_PATH (or FILLIP_HOME) to a writable directory."
            ) from exc
        log.warning(
            "Generated a local social token encryption key at %s. Set "
            "SOCIAL_TOKEN_KEY in production and keep it secret.",
            self._key_path,
        )
        return generated

    def _encrypt(self, tokens: OAuthTokens) -> str:
        payload = json.dumps(tokens.to_dict(), separators=(",", ":")).encode("utf-8")
        return self._fernet.encrypt(payload).decode("ascii")

    def _decrypt(self, value: str) -> OAuthTokens:
        try:
            payload = self._fernet.decrypt(value.encode("ascii"))
            return OAuthTokens.from_dict(json.loads(payload.decode("utf-8")))
        except (InvalidToken, ValueError, TypeError) as exc:
            raise SocialAuthError(
                "Stored social credentials could not be decrypted. The "
                "SOCIAL_TOKEN_KEY may have changed; reconnect the account."
            ) from exc

    # ------------------------------------------------------------------- io

    def _read(self) -> dict[str, Any]:
        if not self._path.exists():
            return json.loads(json.dumps(_EMPTY))
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SocialRequestError(
                f"Social store at '{self._path}' is not readable JSON."
            ) from exc
        if not isinstance(data, dict):
            raise SocialRequestError(
                f"Social store at '{self._path}' must contain a JSON object."
            )
        for section, default in _EMPTY.items():
            data.setdefault(section, json.loads(json.dumps(default)))
        return data

    def _write(self, data: dict[str, Any]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._path.with_suffix(self._path.suffix + ".tmp")
            temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(temp, self._path)
        except OSError as exc:
            raise SocialRequestError(
                f"Social store at '{self._path}' could not be written "
                f"({type(exc).__name__}). Check SOCIAL_STORE_PATH and the "
                "directory permissions."
            ) from exc

    # --------------------------------------------------------------- accounts

    async def save_account(
        self, account: SocialAccount, tokens: OAuthTokens
    ) -> SocialAccount:
        async with self._exclusive():
            data = self._read()
            record = account.model_dump(mode="json")
            record["secrets"] = self._encrypt(tokens)
            data["accounts"][account.id] = record
            self._write(data)
        return account

    async def get_account(
        self, account_id: str
    ) -> tuple[SocialAccount, OAuthTokens]:
        async with self._exclusive():
            data = self._read()
            record = data["accounts"].get(account_id)
        if not isinstance(record, dict):
            raise SocialRequestError(
                f"Social account '{account_id}' is not connected. "
                "List accounts or start a connection first."
            )
        return self._decode_account(record)

    def _decode_account(
        self, record: dict[str, Any]
    ) -> tuple[SocialAccount, OAuthTokens]:
        value = dict(record)
        secrets = str(value.pop("secrets", ""))
        account = SocialAccount.model_validate(value)
        if not secrets:
            raise SocialAuthError(
                f"Social account '{account.id}' has no stored credentials; reconnect it."
            )
        return account, self._decrypt(secrets)

    async def list_accounts_report(
        self, platform: SocialPlatform | None = None
    ) -> tuple[list[SocialAccount], list[str]]:
        """List accounts, skipping malformed records with safe diagnostics.

        A single bad record (for example from an older schema or a partially
        written store) must not make the whole listing fail with a generic
        error. The warnings never include token material or record values.
        """
        async with self._exclusive():
            data = self._read()
            records = list(data["accounts"].values())
        accounts: list[SocialAccount] = []
        warnings: list[str] = []
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                warnings.append(f"Skipped account record {index + 1}: not an object.")
                continue
            payload = {k: v for k, v in record.items() if k != "secrets"}
            try:
                accounts.append(SocialAccount.model_validate(payload))
            except ValidationError as exc:
                fields = sorted(
                    {
                        ".".join(str(part) for part in error.get("loc", ())) or "record"
                        for error in exc.errors()
                    }
                )
                warnings.append(
                    f"Skipped malformed account record {index + 1}: invalid field(s) "
                    + ", ".join(fields)
                    + "."
                )
        if platform:
            accounts = [item for item in accounts if item.platform == platform]
        accounts.sort(key=lambda item: item.created_at)
        return accounts, warnings

    async def list_accounts(
        self, platform: SocialPlatform | None = None
    ) -> list[SocialAccount]:
        accounts, _ = await self.list_accounts_report(platform)
        return accounts

    async def delete_account(self, account_id: str) -> bool:
        async with self._exclusive():
            data = self._read()
            removed = data["accounts"].pop(account_id, None) is not None
            if removed:
                self._write(data)
        return removed

    # ------------------------------------------------------------------ state

    async def save_state(
        self,
        state: str,
        *,
        platform: SocialPlatform,
        redirect_uri: str,
        account_type: SocialAccountType,
        ttl_seconds: int = 600,
        extra: dict[str, Any] | None = None,
    ) -> datetime:
        expires_at = datetime.fromtimestamp(
            datetime.now(timezone.utc).timestamp() + ttl_seconds, tz=timezone.utc
        )
        async with self._exclusive():
            data = self._read()
            record: dict[str, Any] = {
                "platform": platform,
                "redirect_uri": redirect_uri,
                "account_type": account_type,
                "expires_at": expires_at.isoformat(),
            }
            if extra:
                record.update(extra)
            data["states"][state] = record
            self._write(data)
        return expires_at

    async def save_state_code(self, state: str, code: str) -> bool:
        """Attach a callback-captured authorization code to a pending state.

        The state must still exist and be unexpired; otherwise the code is
        ignored (the state was already consumed or timed out).
        """
        if not state or not code:
            return False
        async with self._exclusive():
            data = self._read()
            record = data["states"].get(state)
            if not isinstance(record, dict):
                return False
            try:
                expires_at = datetime.fromisoformat(str(record.get("expires_at")))
            except ValueError:
                return False
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                return False
            record["code"] = code
            self._write(data)
        return True

    async def consume_state(self, state: str) -> dict[str, Any] | None:
        async with self._exclusive():
            data = self._read()
            record = data["states"].pop(state, None)
            if record is not None:
                self._write(data)
        if not isinstance(record, dict):
            return None
        try:
            expires_at = datetime.fromisoformat(str(record.get("expires_at")))
        except ValueError:
            return None
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            return None
        return record

    # ------------------------------------------------------------------ posts

    async def claim_scheduled_post(
        self, post_id: str, *, now: datetime | None = None
    ) -> SocialPost | None:
        """Atomically transition one due scheduled post to ``publishing``.

        Returns the claimed post, or ``None`` when the post is no longer due or
        was already claimed by another worker/call. The lock makes the check
        and write one critical section within this process.
        """
        moment = now or utcnow()
        async with self._exclusive():
            data = self._read()
            record = data["posts"].get(post_id)
            if not isinstance(record, dict):
                return None
            post = SocialPost.model_validate(record)
            if post.status != "scheduled" or post.scheduled_at is None:
                return None
            if post.scheduled_at > moment:
                return None
            if post.next_attempt_at is not None and post.next_attempt_at > moment:
                return None
            claimed = post.model_copy(
                update={"status": "publishing", "updated_at": moment}
            )
            data["posts"][post.id] = claimed.model_dump(mode="json")
            self._write(data)
        return claimed

    async def save_post(self, post: SocialPost) -> SocialPost:
        async with self._exclusive():
            data = self._read()
            data["posts"][post.id] = post.model_dump(mode="json")
            if post.idempotency_key:
                data["idempotency"][post.idempotency_key] = post.id
            self._write(data)
        return post

    async def get_post(self, post_id: str) -> SocialPost:
        async with self._exclusive():
            data = self._read()
            record = data["posts"].get(post_id)
        if not isinstance(record, dict):
            raise SocialRequestError(f"Social post '{post_id}' was not found.")
        return SocialPost.model_validate(record)

    async def list_posts(
        self,
        platform: SocialPlatform | None = None,
        limit: int = 20,
        *,
        status: SocialPostStatus | None = None,
    ) -> list[SocialPost]:
        async with self._exclusive():
            data = self._read()
            records = list(data["posts"].values())
        posts = [
            SocialPost.model_validate(record)
            for record in records
            if isinstance(record, dict)
        ]
        if platform:
            posts = [item for item in posts if item.platform == platform]
        if status:
            posts = [item for item in posts if item.status == status]
        posts.sort(key=lambda item: item.created_at, reverse=True)
        return posts[: max(1, int(limit))]

    async def find_post_by_idempotency(
        self, idempotency_key: str
    ) -> SocialPost | None:
        if not idempotency_key:
            return None
        async with self._exclusive():
            data = self._read()
            post_id = data["idempotency"].get(idempotency_key)
            record = data["posts"].get(post_id) if post_id else None
        if not isinstance(record, dict):
            return None
        return SocialPost.model_validate(record)

    # --------------------------------------------------------------- automations

    async def save_automation(self, automation: Automation) -> Automation:
        async with self._exclusive():
            data = self._read()
            data["automations"][automation.id] = automation.model_dump(mode="json")
            self._write(data)
        return automation

    async def get_automation(self, automation_id: str) -> Automation:
        async with self._exclusive():
            data = self._read()
            record = data["automations"].get(automation_id)
        if not isinstance(record, dict):
            raise SocialRequestError(f"Automation '{automation_id}' was not found.")
        return Automation.model_validate(record)

    async def list_automations(
        self, *, enabled: bool | None = None
    ) -> list[Automation]:
        async with self._exclusive():
            data = self._read()
            records = list(data["automations"].values())
        items = [
            Automation.model_validate(record)
            for record in records
            if isinstance(record, dict)
        ]
        if enabled is not None:
            items = [item for item in items if item.enabled is enabled]
        items.sort(key=lambda item: item.created_at)
        return items

    async def claim_due_automation(
        self,
        automation_id: str,
        *,
        now: datetime | None = None,
        next_run_at: datetime,
    ) -> Automation | None:
        """Atomically advance a due automatic rule so only one worker runs it."""
        moment = now or utcnow()
        async with self._exclusive():
            data = self._read()
            record = data["automations"].get(automation_id)
            if not isinstance(record, dict):
                return None
            automation = Automation.model_validate(record)
            if (
                not automation.enabled
                or automation.mode != "automatic"
                or automation.interval_seconds <= 0
                or automation.next_run_at is None
                or automation.next_run_at > moment
            ):
                return None
            claimed = automation.model_copy(
                update={"next_run_at": next_run_at, "updated_at": moment}
            )
            data["automations"][automation_id] = claimed.model_dump(mode="json")
            self._write(data)
        return claimed

    # ---------------------------------------------------------------- metrics

    async def get_metric_snapshot(self, key: str) -> dict[str, Any] | None:
        async with self._exclusive():
            data = self._read()
            record = data["metric_snapshots"].get(key)
        if not isinstance(record, dict):
            return None
        metrics = record.get("metrics")
        if not isinstance(metrics, dict):
            return None
        return record

    async def save_metric_snapshot(
        self,
        key: str,
        *,
        metrics: dict[str, Any],
        fetched_at: datetime,
        simulated: bool = False,
    ) -> None:
        async with self._exclusive():
            data = self._read()
            data["metric_snapshots"][key] = {
                "metrics": dict(metrics),
                "fetched_at": fetched_at.isoformat(),
                "simulated": bool(simulated),
            }
            self._write(data)

    async def delete_automation(self, automation_id: str) -> Automation | None:
        async with self._exclusive():
            data = self._read()
            record = data["automations"].pop(automation_id, None)
            if record is not None:
                self._write(data)
        if not isinstance(record, dict):
            return None
        return Automation.model_validate(record)

    async def save_run(self, run: AutomationRun) -> AutomationRun:
        async with self._exclusive():
            data = self._read()
            data["runs"][run.id] = run.model_dump(mode="json")
            self._write(data)
        return run

    async def get_run(self, run_id: str) -> AutomationRun:
        async with self._exclusive():
            data = self._read()
            record = data["runs"].get(run_id)
        if not isinstance(record, dict):
            raise SocialRequestError(f"Automation run '{run_id}' was not found.")
        return AutomationRun.model_validate(record)

    async def list_runs(
        self, automation_id: str | None = None, limit: int = 20
    ) -> list[AutomationRun]:
        async with self._exclusive():
            data = self._read()
            records = list(data["runs"].values())
        items = [
            AutomationRun.model_validate(record)
            for record in records
            if isinstance(record, dict)
        ]
        if automation_id:
            items = [item for item in items if item.automation_id == automation_id]
        items.sort(key=lambda item: item.started_at, reverse=True)
        return items[: max(1, int(limit))]
