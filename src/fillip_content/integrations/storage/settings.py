"""Persistent dashboard-managed non-secret settings.

Only safe, non-secret application preferences live here. Credentials (API keys,
OAuth secrets/tokens, CMS keys, encryption keys and admin tokens) are configured
exclusively through the server-side ``.env`` file or deployment environment and
are never accepted, persisted, decrypted or returned by this store.

Older versions of this store may contain an encrypted ``secrets`` block. That
block is intentionally ignored (never decrypted or surfaced) so legacy
installations keep starting without errors; it is preserved untouched on disk
when non-secret settings are saved.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from fillip_content.errors import StorageError
from fillip_content.integrations.storage.exclusive_json import ExclusiveJsonStore

_EMPTY: dict[str, Any] = {
    "version": 1,
    "settings": {},
    "secrets": {},
    "encrypted_credentials": {},
}


class SettingsStore(ExclusiveJsonStore):
    """JSON store for dashboard-managed, non-secret preferences."""

    def __init__(self, path: str | Path, key: str | None = None) -> None:
        super().__init__(path)
        # Accepted for backwards compatibility with older callers/tests. The
        # settings store no longer stores or decrypts credentials, so the key is
        # never used and no local key file is created.
        self._legacy_key = key

    def _read_data(self) -> dict[str, Any]:
        data = self.read(empty=_EMPTY)
        data.setdefault("version", 1)
        if not isinstance(data.get("settings"), dict):
            data["settings"] = {}
        if not isinstance(data.get("secrets"), dict):
            data["secrets"] = {}
        if not isinstance(data.get("encrypted_credentials"), dict):
            data["encrypted_credentials"] = {}
        return data

    @staticmethod
    def _decode(data: dict[str, Any]) -> dict[str, Any]:
        settings: dict[str, Any] = {
            str(key): value
            for key, value in data["settings"].items()
            if isinstance(key, str) and not isinstance(value, (dict, list))
        }
        encrypted_creds = data.get("encrypted_credentials")
        if not isinstance(encrypted_creds, dict):
            encrypted_creds = {}
        # Legacy `secrets` are never read, decrypted or returned.
        return {"settings": settings, "encrypted_credentials": encrypted_creds}

    def load_state_sync(self) -> dict[str, Any]:
        """Load decoded non-secret overrides for startup/fast reads."""
        try:
            data = self._read_data()
        except StorageError:
            raise
        return self._decode(data)

    async def load_state(self) -> dict[str, Any]:
        async with self._exclusive():
            data = self._read_data()
        return self._decode(data)

    async def save_state(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Persist non-secret overrides while preserving legacy raw blocks."""
        async with self._exclusive():
            existing = self._read_data()
            legacy_secrets = existing.get("secrets")
            if not isinstance(legacy_secrets, dict):
                legacy_secrets = {}
            encrypted_creds = existing.get("encrypted_credentials")
            if not isinstance(encrypted_creds, dict):
                encrypted_creds = {}
            data = {
                "version": 1,
                "settings": dict(settings),
                "secrets": legacy_secrets,
                "encrypted_credentials": encrypted_creds,
            }
            self.write(data)
            try:
                os.chmod(self._path, 0o600)
            except OSError:  # pragma: no cover - best effort on Windows
                pass
        return {"settings": dict(settings)}

    async def save_encrypted_credentials(self, encrypted_creds: dict[str, Any]) -> None:
        """Persist only the encrypted credentials block."""
        async with self._exclusive():
            existing = self._read_data()
            settings = existing.get("settings")
            if not isinstance(settings, dict):
                settings = {}
            legacy_secrets = existing.get("secrets")
            if not isinstance(legacy_secrets, dict):
                legacy_secrets = {}
            data = {
                "version": 1,
                "settings": dict(settings),
                "secrets": legacy_secrets,
                "encrypted_credentials": dict(encrypted_creds or {}),
            }
            self.write(data)
            try:
                os.chmod(self._path, 0o600)
            except OSError:  # pragma: no cover - best effort on Windows
                pass

    @property
    def credential_store(self) -> "CredentialStore":
        return CredentialStore(self._path.parent / ".settings_credential_key")

    # Introspection for diagnostics/tests (never returns secret values).
    def describe(self) -> dict[str, Any]:
        try:
            state = self.load_state_sync()
        except StorageError:
            return {
                "path": str(self._path),
                "available": False,
                "overridden_settings": [],
            }
        return {
            "path": str(self._path),
            "available": True,
            "overridden_settings": sorted(state["settings"]),
        }


class CredentialStore:
    """Fernet-encrypted store for dashboard-managed credential values.

    The encryption key is persisted next to the settings store so credentials
    survive backend restarts. Plaintext values are never written to disk or
    returned by this store.
    """

    def __init__(self, key_path: str | Path) -> None:
        self._key_path = Path(key_path)
        self._key: bytes | None = None
        self._loaded = False

    def _ensure_key(self) -> bytes:
        if self._loaded:
            assert self._key is not None
            return self._key
        self._loaded = True
        try:
            if self._key_path.exists():
                self._key = self._key_path.read_bytes()
        except OSError:
            self._key = None
        if not self._key:
            self._key = Fernet.generate_key()
        return self._key

    def _persist_key(self) -> None:
        try:
            self._key_path.parent.mkdir(parents=True, exist_ok=True)
            self._key_path.write_bytes(self._key or b"")
            os.chmod(self._key_path, 0o600)
        except OSError:
            pass

    def encrypt(self, value: str) -> str:
        key = self._ensure_key()
        token = Fernet(key).encrypt(value.encode("utf-8")).decode("ascii")
        self._persist_key()
        return token

    def decrypt(self, token: str) -> str | None:
        try:
            key = self._ensure_key()
            return Fernet(key).decrypt(token.encode("ascii")).decode("utf-8")
        except Exception:  # noqa: BLE001 - any decode failure means not usable
            return None
