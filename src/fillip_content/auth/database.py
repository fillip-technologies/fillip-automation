"""MySQL connection management, pooling, transactions and migrations."""

from __future__ import annotations

import logging
import queue
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from fillip_content.errors import DatabaseUnavailableError

log = logging.getLogger("fillip.auth.database")

_DATABASE_NAME = re.compile(r"^[A-Za-z0-9_]{1,64}$")


@dataclass(frozen=True)
class MySQLConfig:
    host: str
    port: int
    database: str
    user: str
    password: str
    connect_timeout: int = 5
    pool_size: int = 5

    @classmethod
    def from_settings(cls, settings: Any) -> "MySQLConfig":
        secret = getattr(settings, "mysql_password", "")
        getter = getattr(secret, "get_secret_value", None)
        password = str(getter() if callable(getter) else (secret or ""))
        config = cls(
            host=str(getattr(settings, "mysql_host", "") or "").strip(),
            port=int(getattr(settings, "mysql_port", 3306) or 3306),
            database=str(getattr(settings, "mysql_database", "") or "").strip(),
            user=str(getattr(settings, "mysql_user", "") or "").strip(),
            password=password,
        )
        config.validate()
        return config

    def validate(self) -> None:
        missing = []
        if not self.host:
            missing.append("MYSQL_HOST")
        if not self.database:
            missing.append("MYSQL_DATABASE")
        if not self.user:
            missing.append("MYSQL_USER")
        if missing:
            raise DatabaseUnavailableError(
                "MySQL configuration is incomplete: " + ", ".join(missing) + "."
            )
        if not _DATABASE_NAME.fullmatch(self.database):
            raise DatabaseUnavailableError(
                "MYSQL_DATABASE must contain only letters, numbers and underscores."
            )
        if not (1 <= int(self.port) <= 65535):
            raise DatabaseUnavailableError("MYSQL_PORT is invalid.")


class MySQLDatabase:
    """Thread-safe PyMySQL connection pool with transaction helpers.

    Connections are validated with ping(reconnect=True) when acquired. All
    driver errors are mapped to :class:`DatabaseUnavailableError` with safe
    messages that never contain credentials.
    """

    def __init__(self, config: MySQLConfig) -> None:
        config.validate()
        self.config = config
        self._pool: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=max(1, config.pool_size))
        self._lock = threading.Lock()
        self._closed = False

    def _new_connection(self) -> Any:
        try:
            import pymysql
            from pymysql.cursors import DictCursor
        except ImportError as exc:  # pragma: no cover - dependency is required
            raise DatabaseUnavailableError(
                "MySQL support is not installed. Install PyMySQL."
            ) from exc
        try:
            return pymysql.connect(
                host=self.config.host,
                port=self.config.port,
                user=self.config.user,
                password=self.config.password,
                database=self.config.database,
                charset="utf8mb4",
                autocommit=False,
                connect_timeout=self.config.connect_timeout,
                read_timeout=15,
                write_timeout=15,
                cursorclass=DictCursor,
            )
        except Exception as exc:  # noqa: BLE001 - map driver exception safely
            log.error(
                "MySQL connection failed (%s)",
                type(exc).__name__,
            )
            raise DatabaseUnavailableError(
                "MySQL database is unavailable. Check the server database "
                "configuration and that MySQL is running."
            ) from None

    def _acquire(self) -> Any:
        if self._closed:
            raise DatabaseUnavailableError("Database connection pool is closed.")
        connection = None
        while connection is None:
            try:
                connection = self._pool.get_nowait()
            except queue.Empty:
                break
            try:
                connection.ping(reconnect=True)
            except Exception as exc:  # noqa: BLE001
                self._safe_close(connection)
                connection = None
                log.warning("Discarded stale MySQL connection (%s)", type(exc).__name__)
        if connection is None:
            connection = self._new_connection()
        return connection

    @staticmethod
    def _safe_close(connection: Any) -> None:
        try:
            connection.close()
        except Exception:  # noqa: BLE001 - best effort
            pass

    def _release(self, connection: Any) -> None:
        if self._closed:
            self._safe_close(connection)
            return
        try:
            if not getattr(connection, "open", True):
                self._safe_close(connection)
                return
            connection.rollback()
        except Exception:  # noqa: BLE001
            self._safe_close(connection)
            return
        try:
            self._pool.put_nowait(connection)
        except queue.Full:
            self._safe_close(connection)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        connection = self._acquire()
        try:
            yield connection
        except Exception as exc:  # noqa: BLE001 - map driver errors
            self._safe_close(connection)
            if _is_driver_error(exc):
                self._raise_driver_error(exc)
            raise
        else:
            self._release(connection)

    @staticmethod
    def _raise_driver_error(exc: Exception) -> None:
        log.error("MySQL operation failed (%s)", type(exc).__name__)
        raise DatabaseUnavailableError(
            "MySQL database operation failed. Check database availability."
        ) from None

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        connection = self._acquire()
        try:
            connection.begin()
            yield connection
        except Exception as exc:  # noqa: BLE001
            try:
                connection.rollback()
            except Exception:  # noqa: BLE001
                pass
            self._safe_close(connection)
            if _is_driver_error(exc):
                self._raise_driver_error(exc)
            raise
        else:
            try:
                connection.commit()
            except Exception as exc:  # noqa: BLE001
                try:
                    connection.rollback()
                except Exception:  # noqa: BLE001
                    pass
                self._safe_close(connection)
                if _is_driver_error(exc):
                    self._raise_driver_error(exc)
                raise
            self._release(connection)

    def ping(self) -> bool:
        try:
            connection = self._acquire()
            try:
                connection.ping(reconnect=False)
            finally:
                self._release(connection)
            return True
        except DatabaseUnavailableError:
            return False
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        with self._lock:
            self._closed = True
        while True:
            try:
                connection = self._pool.get_nowait()
            except queue.Empty:
                break
            self._safe_close(connection)

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed


def _is_driver_error(exc: Exception) -> bool:
    module = type(exc).__module__ or ""
    return module.startswith("pymysql")


def _execute_migrations(database: MySQLDatabase) -> list[int]:
    from .migrations import MIGRATIONS

    applied_now: list[int] = []
    with database.transaction() as connection:
        cursor = connection.cursor()
        try:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INT UNSIGNED NOT NULL PRIMARY KEY,
                    name VARCHAR(120) NOT NULL,
                    applied_at DATETIME(6) NOT NULL
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cursor.execute("SELECT version FROM schema_migrations")
            applied = {int(row["version"]) for row in cursor.fetchall()}
            from datetime import datetime, timezone

            now = datetime.now(timezone.utc).replace(tzinfo=None)
            for version, name, statements in MIGRATIONS:
                if version in applied:
                    continue
                for statement in statements:
                    cursor.execute(statement)
                cursor.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) "
                    "VALUES (%s, %s, %s)",
                    (version, name, now),
                )
                applied_now.append(version)
        finally:
            cursor.close()
    return applied_now


def run_migrations(database: MySQLDatabase) -> list[int]:
    """Apply pending ordered migrations and return newly applied versions."""
    return _execute_migrations(database)
