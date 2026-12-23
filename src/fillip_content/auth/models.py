"""Data models for administrator authentication."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class AdminRecord:
    id: int
    email: str
    username: str
    password_hash: str
    display_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime | None = None


@dataclass(frozen=True)
class AdminPublic:
    """Safe administrator details (never includes a password hash)."""

    id: int
    email: str
    username: str
    display_name: str
    is_active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None
    last_login_at: datetime | None = None

    @classmethod
    def from_record(cls, record: AdminRecord) -> "AdminPublic":
        return cls(
            id=record.id,
            email=record.email,
            username=record.username,
            display_name=record.display_name,
            is_active=record.is_active,
            created_at=record.created_at,
            updated_at=record.updated_at,
            last_login_at=record.last_login_at,
        )


@dataclass(frozen=True)
class SessionRecord:
    id: int
    admin_id: int
    token_hash: str
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime | None = None
    revoked_at: datetime | None = None
    ip_address: str = ""
    user_agent: str = ""


@dataclass(frozen=True)
class SessionWithAdmin:
    session: SessionRecord
    admin: AdminRecord


@dataclass(frozen=True)
class LoginResult:
    token: str
    expires_at: datetime
    ttl_seconds: int
    admin: AdminPublic
