"""Small cross-process locked JSON store shared by local scheduler state.

Uses an OS advisory lock on a sidecar ``.lock`` file (msvcrt on Windows, fcntl
on POSIX) plus an in-process ``asyncio.Lock`` so both concurrent tasks and
multiple worker processes serialize read-modify-write cycles.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fillip_content.errors import StorageError

# Serialize store instances sharing a path within the same event loop too
# (multiple Runtime objects/tests); separate loops serialize via the file lock.
_PROCESS_LOCKS: dict[tuple[str, int], asyncio.Lock] = {}


class ExclusiveJsonStore:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._lock_path = self._path.with_suffix(self._path.suffix + ".lock")
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._path

    # ------------------------------------------------------------------ locking

    def _try_lock_file(self) -> Any | None:
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self._lock_path, "a+b")
        except OSError as exc:
            raise StorageError(
                f"Storage lock file '{self._lock_path}' could not be opened "
                f"({type(exc).__name__}). Check the data directory permissions."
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
        loop = asyncio.get_running_loop()
        key = (str(self._path.resolve()), id(loop))
        process_lock = _PROCESS_LOCKS.setdefault(key, asyncio.Lock())
        async with process_lock:
            deadline = loop.time() + 10.0
            handle: Any | None = None
            while handle is None:
                handle = await asyncio.to_thread(self._try_lock_file)
                if handle is not None:
                    break
                if loop.time() >= deadline:
                    raise StorageError(
                        f"Storage file at '{self._path}' is locked by another "
                        "process. Wait for the active worker to finish or check "
                        "for a stale process holding the lock."
                    )
                await asyncio.sleep(0.05)
            try:
                yield
            finally:
                await asyncio.to_thread(self._unlock_file, handle)

    # ----------------------------------------------------------------------- io

    def read(self, *, empty: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._path.exists():
            return json.loads(json.dumps(empty or {"version": 1}))
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StorageError(
                f"Storage file at '{self._path}' is not readable JSON."
            ) from exc
        if not isinstance(data, dict):
            raise StorageError(
                f"Storage file at '{self._path}' must contain a JSON object."
            )
        return data

    def write(self, data: dict[str, Any]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._path.with_suffix(self._path.suffix + ".tmp")
            temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(temp, self._path)
        except OSError as exc:
            raise StorageError(
                f"Storage file at '{self._path}' could not be written "
                f"({type(exc).__name__}). Check the data directory permissions."
            ) from exc
