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

from fillip_content.errors import StorageError
from fillip_content.integrations.storage.exclusive_json import ExclusiveJsonStore

_EMPTY: dict[str, Any] = {"version": 1, "settings": {}, "secrets": {}}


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
        return data

    @staticmethod
    def _decode(data: dict[str, Any]) -> dict[str, Any]:
        settings: dict[str, Any] = {
            str(key): value
            for key, value in data["settings"].items()
            if isinstance(key, str) and not isinstance(value, (dict, list))
        }
        # Legacy `secrets` are never read, decrypted or returned.
        return {"settings": settings}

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
        """Persist non-secret overrides while preserving any legacy raw block."""
        async with self._exclusive():
            existing = self._read_data()
            legacy_secrets = existing.get("secrets")
            if not isinstance(legacy_secrets, dict):
                legacy_secrets = {}
            data = {
                "version": 1,
                "settings": dict(settings),
                "secrets": legacy_secrets,
            }
            self.write(data)
            try:
                os.chmod(self._path, 0o600)
            except OSError:  # pragma: no cover - best effort on Windows
                pass
        return {"settings": dict(settings)}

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
