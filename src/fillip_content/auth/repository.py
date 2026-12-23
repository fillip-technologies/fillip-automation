"""Repository implementations for MySQL and in-memory tests."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from fillip_content.errors import AdminValidationError

from .database import MySQLDatabase, run_migrations
from .models import AdminRecord, SessionRecord, SessionWithAdmin


@runtime_checkable
class AdminRepository(Protocol):
    use_thread: bool
    engine: str

    def initialize(self) -> list[int]: ...
    def health(self) -> bool: ...
    def count_admins(self) -> int: ...
    def count_active_admins(self) -> int: ...
    def find_admin(self, identifier: str) -> AdminRecord | None: ...
    def get_admin(self, admin_id: int) -> AdminRecord | None: ...
    def list_admins(self) -> list[AdminRecord]: ...
    def create_admin(
        self,
        *,
        email: str,
        username: str,
        password_hash: str,
        display_name: str,
        now: datetime,
    ) -> AdminRecord: ...
    def update_password(
        self, admin_id: int, password_hash: str, now: datetime
    ) -> None: ...
    def set_active(self, admin_id: int, active: bool, now: datetime) -> None: ...
    def delete_admin(self, admin_id: int) -> None: ...
    def update_last_login(self, admin_id: int, now: datetime) -> None: ...
    def create_session(
        self,
        *,
        admin_id: int,
        token_hash: str,
        created_at: datetime,
        expires_at: datetime,
        ip_address: str,
        user_agent: str,
    ) -> SessionRecord: ...
    def get_session_by_hash(self, token_hash: str) -> SessionWithAdmin | None: ...
    def touch_session(self, session_id: int, now: datetime) -> None: ...
    def revoke_session(self, token_hash: str, now: datetime) -> None: ...
    def revoke_admin_sessions(self, admin_id: int, now: datetime) -> None: ...
    def purge_expired_sessions(self, now: datetime) -> None: ...
    def get_lock(self, throttle_key: str, now: datetime) -> datetime | None: ...
    def register_login_failure(
        self,
        throttle_key: str,
        now: datetime,
        *,
        max_attempts: int,
        lockout_seconds: int,
        reset_seconds: int,
    ) -> datetime | None: ...
    def clear_login_failures(self, throttle_key: str) -> None: ...


def _row_to_admin(row: dict[str, Any]) -> AdminRecord:
    return AdminRecord(
        id=int(row["id"]),
        email=str(row["email"]),
        username=str(row["username"]),
        password_hash=str(row["password_hash"]),
        display_name=str(row.get("display_name") or ""),
        is_active=bool(row["is_active"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        last_login_at=row.get("last_login_at"),
    )


def _row_to_session(row: dict[str, Any]) -> SessionRecord:
    return SessionRecord(
        id=int(row["id"]),
        admin_id=int(row["admin_id"]),
        token_hash=str(row["token_hash"]),
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        last_seen_at=row.get("last_seen_at"),
        revoked_at=row.get("revoked_at"),
        ip_address=str(row.get("ip_address") or ""),
        user_agent=str(row.get("user_agent") or ""),
    )


class MySQLAdminRepository:
    """Parameterized MySQL repository with transactional mutations."""

    use_thread = True
    engine = "mysql"

    def __init__(self, database: MySQLDatabase) -> None:
        self.database = database

    def initialize(self) -> list[int]:
        return run_migrations(self.database)

    def health(self) -> bool:
        return self.database.ping()

    def close(self) -> None:
        self.database.close()

    def count_admins(self) -> int:
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS total FROM admins")
                row = cur.fetchone()
        return int(row["total"] if row else 0)

    def count_active_admins(self) -> int:
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS total FROM admins WHERE is_active = 1"
                )
                row = cur.fetchone()
        return int(row["total"] if row else 0)

    def find_admin(self, identifier: str) -> AdminRecord | None:
        normalized = (identifier or "").strip().lower()
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM admins WHERE LOWER(email) = %s "
                    "OR LOWER(username) = %s LIMIT 1",
                    (normalized, normalized),
                )
                row = cur.fetchone()
        return _row_to_admin(row) if row else None

    def get_admin(self, admin_id: int) -> AdminRecord | None:
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM admins WHERE id = %s", (int(admin_id),))
                row = cur.fetchone()
        return _row_to_admin(row) if row else None

    def list_admins(self) -> list[AdminRecord]:
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM admins ORDER BY id ASC")
                rows = cur.fetchall()
        return [_row_to_admin(row) for row in rows]

    def create_admin(
        self,
        *,
        email: str,
        username: str,
        password_hash: str,
        display_name: str,
        now: datetime,
    ) -> AdminRecord:
        import pymysql

        try:
            with self.database.transaction() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO admins "
                        "(email, username, password_hash, display_name, "
                        "is_active, created_at, updated_at) "
                        "VALUES (%s, %s, %s, %s, 1, %s, %s)",
                        (email, username, password_hash, display_name, now, now),
                    )
                    admin_id = int(cur.lastrowid)
                    cur.execute("SELECT * FROM admins WHERE id = %s", (admin_id,))
                    row = cur.fetchone()
        except pymysql.err.IntegrityError:
            raise AdminValidationError(
                "An administrator with that email or username already exists."
            ) from None
        return _row_to_admin(row)

    def update_password(
        self, admin_id: int, password_hash: str, now: datetime
    ) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE admins SET password_hash = %s, updated_at = %s "
                    "WHERE id = %s",
                    (password_hash, now, int(admin_id)),
                )

    def set_active(self, admin_id: int, active: bool, now: datetime) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE admins SET is_active = %s, updated_at = %s "
                    "WHERE id = %s",
                    (1 if active else 0, now, int(admin_id)),
                )

    def delete_admin(self, admin_id: int) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM admins WHERE id = %s", (int(admin_id),))

    def update_last_login(self, admin_id: int, now: datetime) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE admins SET last_login_at = %s, updated_at = %s "
                    "WHERE id = %s",
                    (now, now, int(admin_id)),
                )

    def create_session(
        self,
        *,
        admin_id: int,
        token_hash: str,
        created_at: datetime,
        expires_at: datetime,
        ip_address: str,
        user_agent: str,
    ) -> SessionRecord:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO admin_sessions "
                    "(admin_id, token_hash, created_at, expires_at, ip_address, "
                    "user_agent) VALUES (%s, %s, %s, %s, %s, %s)",
                    (
                        int(admin_id),
                        token_hash,
                        created_at,
                        expires_at,
                        ip_address[:128],
                        user_agent[:512],
                    ),
                )
                session_id = int(cur.lastrowid)
                cur.execute(
                    "SELECT * FROM admin_sessions WHERE id = %s", (session_id,)
                )
                row = cur.fetchone()
        return _row_to_session(row)

    def get_session_by_hash(self, token_hash: str) -> SessionWithAdmin | None:
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM admin_sessions WHERE token_hash = %s LIMIT 1",
                    (token_hash,),
                )
                session_row = cur.fetchone()
                if not session_row:
                    return None
                cur.execute(
                    "SELECT * FROM admins WHERE id = %s",
                    (int(session_row["admin_id"]),),
                )
                admin_row = cur.fetchone()
        if not admin_row:
            return None
        return SessionWithAdmin(
            session=_row_to_session(session_row),
            admin=_row_to_admin(admin_row),
        )

    def touch_session(self, session_id: int, now: datetime) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE admin_sessions SET last_seen_at = %s WHERE id = %s",
                    (now, int(session_id)),
                )

    def revoke_session(self, token_hash: str, now: datetime) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE admin_sessions SET revoked_at = %s "
                    "WHERE token_hash = %s AND revoked_at IS NULL",
                    (now, token_hash),
                )

    def revoke_admin_sessions(self, admin_id: int, now: datetime) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE admin_sessions SET revoked_at = %s "
                    "WHERE admin_id = %s AND revoked_at IS NULL",
                    (now, int(admin_id)),
                )

    def purge_expired_sessions(self, now: datetime) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM admin_sessions "
                    "WHERE expires_at < %s OR (revoked_at IS NOT NULL "
                    "AND revoked_at < DATE_SUB(%s, INTERVAL 1 DAY))",
                    (now, now),
                )

    def get_lock(self, throttle_key: str, now: datetime) -> datetime | None:
        with self.database.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT locked_until FROM admin_login_failures "
                    "WHERE throttle_key = %s",
                    (throttle_key,),
                )
                row = cur.fetchone()
        if not row or row.get("locked_until") is None:
            return None
        locked_until = row["locked_until"]
        return locked_until if locked_until > now else None

    def register_login_failure(
        self,
        throttle_key: str,
        now: datetime,
        *,
        max_attempts: int,
        lockout_seconds: int,
        reset_seconds: int,
    ) -> datetime | None:
        from datetime import timedelta

        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM admin_login_failures WHERE throttle_key = %s "
                    "FOR UPDATE",
                    (throttle_key,),
                )
                row = cur.fetchone()
                if row is None:
                    count = 1
                    first_failed = now
                    locked_until = (
                        now + timedelta(seconds=lockout_seconds)
                        if count >= max_attempts
                        else None
                    )
                    cur.execute(
                        "INSERT INTO admin_login_failures "
                        "(throttle_key, failed_count, first_failed_at, "
                        "last_failed_at, locked_until) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (
                            throttle_key,
                            count,
                            first_failed,
                            now,
                            locked_until,
                        ),
                    )
                    return locked_until
                locked_until = row.get("locked_until")
                last_failed = row["last_failed_at"]
                expired_lock = locked_until is not None and locked_until <= now
                stale_window = (now - last_failed).total_seconds() > reset_seconds
                if expired_lock or stale_window:
                    count = 1
                    first_failed = now
                    locked_until = (
                        now + timedelta(seconds=lockout_seconds)
                        if count >= max_attempts
                        else None
                    )
                elif locked_until is not None:
                    # Already locked; keep the existing lock window.
                    cur.execute(
                        "UPDATE admin_login_failures SET last_failed_at = %s "
                        "WHERE throttle_key = %s",
                        (now, throttle_key),
                    )
                    return locked_until
                else:
                    count = int(row["failed_count"]) + 1
                    first_failed = row["first_failed_at"]
                    locked_until = (
                        now + timedelta(seconds=lockout_seconds)
                        if count >= max_attempts
                        else None
                    )
                cur.execute(
                    "UPDATE admin_login_failures SET failed_count = %s, "
                    "first_failed_at = %s, last_failed_at = %s, "
                    "locked_until = %s WHERE throttle_key = %s",
                    (
                        count,
                        first_failed,
                        now,
                        locked_until,
                        throttle_key,
                    ),
                )
                return locked_until

    def clear_login_failures(self, throttle_key: str) -> None:
        with self.database.transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM admin_login_failures WHERE throttle_key = %s",
                    (throttle_key,),
                )


class InMemoryAdminRepository:
    """Thread-safe in-memory repository used by tests and local previews."""

    use_thread = False
    engine = "memory"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._admins: dict[int, AdminRecord] = {}
        self._sessions: dict[int, SessionRecord] = {}
        self._failures: dict[str, dict[str, Any]] = {}
        self._next_admin_id = 1
        self._next_session_id = 1
        self._healthy = True
        self._initialized = False

    def initialize(self) -> list[int]:
        self._initialized = True
        return [1]

    def health(self) -> bool:
        return self._healthy

    def set_healthy(self, healthy: bool) -> None:
        self._healthy = healthy

    def close(self) -> None:
        return None

    def count_admins(self) -> int:
        with self._lock:
            return len(self._admins)

    def count_active_admins(self) -> int:
        with self._lock:
            return sum(1 for admin in self._admins.values() if admin.is_active)

    def find_admin(self, identifier: str) -> AdminRecord | None:
        normalized = (identifier or "").strip().lower()
        with self._lock:
            for admin in self._admins.values():
                if (
                    admin.email.lower() == normalized
                    or admin.username.lower() == normalized
                ):
                    return admin
        return None

    def get_admin(self, admin_id: int) -> AdminRecord | None:
        with self._lock:
            return self._admins.get(int(admin_id))

    def list_admins(self) -> list[AdminRecord]:
        with self._lock:
            return sorted(self._admins.values(), key=lambda item: item.id)

    def create_admin(
        self,
        *,
        email: str,
        username: str,
        password_hash: str,
        display_name: str,
        now: datetime,
    ) -> AdminRecord:
        with self._lock:
            for admin in self._admins.values():
                if admin.email.lower() == email.lower() or (
                    admin.username.lower() == username.lower()
                ):
                    raise AdminValidationError(
                        "An administrator with that email or username already exists."
                    )
            admin = AdminRecord(
                id=self._next_admin_id,
                email=email,
                username=username,
                password_hash=password_hash,
                display_name=display_name,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            self._admins[admin.id] = admin
            self._next_admin_id += 1
            return admin

    def update_password(
        self, admin_id: int, password_hash: str, now: datetime
    ) -> None:
        with self._lock:
            admin = self._admins.get(int(admin_id))
            if admin is None:
                raise AdminValidationError("Administrator not found.")
            self._admins[admin.id] = AdminRecord(
                **{**admin.__dict__, "password_hash": password_hash, "updated_at": now}
            )

    def set_active(self, admin_id: int, active: bool, now: datetime) -> None:
        with self._lock:
            admin = self._admins.get(int(admin_id))
            if admin is None:
                raise AdminValidationError("Administrator not found.")
            self._admins[admin.id] = AdminRecord(
                **{**admin.__dict__, "is_active": active, "updated_at": now}
            )

    def delete_admin(self, admin_id: int) -> None:
        with self._lock:
            self._admins.pop(int(admin_id), None)
            for session_id, session in list(self._sessions.items()):
                if session.admin_id == int(admin_id):
                    self._sessions.pop(session_id, None)

    def update_last_login(self, admin_id: int, now: datetime) -> None:
        with self._lock:
            admin = self._admins.get(int(admin_id))
            if admin is None:
                return
            self._admins[admin.id] = AdminRecord(
                **{
                    **admin.__dict__,
                    "last_login_at": now,
                    "updated_at": now,
                }
            )

    def create_session(
        self,
        *,
        admin_id: int,
        token_hash: str,
        created_at: datetime,
        expires_at: datetime,
        ip_address: str,
        user_agent: str,
    ) -> SessionRecord:
        with self._lock:
            session = SessionRecord(
                id=self._next_session_id,
                admin_id=int(admin_id),
                token_hash=token_hash,
                created_at=created_at,
                expires_at=expires_at,
                ip_address=ip_address[:128],
                user_agent=user_agent[:512],
            )
            self._sessions[session.id] = session
            self._next_session_id += 1
            return session

    def get_session_by_hash(self, token_hash: str) -> SessionWithAdmin | None:
        with self._lock:
            for session in self._sessions.values():
                if session.token_hash == token_hash:
                    admin = self._admins.get(session.admin_id)
                    if admin is None:
                        return None
                    return SessionWithAdmin(session=session, admin=admin)
        return None

    def touch_session(self, session_id: int, now: datetime) -> None:
        with self._lock:
            session = self._sessions.get(int(session_id))
            if session is None:
                return
            self._sessions[session.id] = SessionRecord(
                **{**session.__dict__, "last_seen_at": now}
            )

    def revoke_session(self, token_hash: str, now: datetime) -> None:
        with self._lock:
            for session_id, session in list(self._sessions.items()):
                if session.token_hash == token_hash and session.revoked_at is None:
                    self._sessions[session_id] = SessionRecord(
                        **{**session.__dict__, "revoked_at": now}
                    )

    def revoke_admin_sessions(self, admin_id: int, now: datetime) -> None:
        with self._lock:
            for session_id, session in list(self._sessions.items()):
                if session.admin_id == int(admin_id) and session.revoked_at is None:
                    self._sessions[session_id] = SessionRecord(
                        **{**session.__dict__, "revoked_at": now}
                    )

    def purge_expired_sessions(self, now: datetime) -> None:
        with self._lock:
            for session_id, session in list(self._sessions.items()):
                if session.expires_at < now:
                    self._sessions.pop(session_id, None)

    def get_lock(self, throttle_key: str, now: datetime) -> datetime | None:
        with self._lock:
            entry = self._failures.get(throttle_key)
            if not entry:
                return None
            locked_until = entry.get("locked_until")
            return locked_until if locked_until and locked_until > now else None

    def register_login_failure(
        self,
        throttle_key: str,
        now: datetime,
        *,
        max_attempts: int,
        lockout_seconds: int,
        reset_seconds: int,
    ) -> datetime | None:
        from datetime import timedelta

        with self._lock:
            entry = self._failures.get(throttle_key)
            if (
                not entry
                or (entry.get("locked_until") and entry["locked_until"] <= now)
                or (now - entry["last_failed_at"]).total_seconds() > reset_seconds
            ):
                count = 1
                first_failed = now
            elif entry.get("locked_until"):
                entry["last_failed_at"] = now
                return entry["locked_until"]
            else:
                count = int(entry["failed_count"]) + 1
                first_failed = entry["first_failed_at"]
            locked_until = (
                now + timedelta(seconds=lockout_seconds)
                if count >= max_attempts
                else None
            )
            self._failures[throttle_key] = {
                "failed_count": count,
                "first_failed_at": first_failed,
                "last_failed_at": now,
                "locked_until": locked_until,
            }
            return locked_until

    def clear_login_failures(self, throttle_key: str) -> None:
        with self._lock:
            self._failures.pop(throttle_key, None)
