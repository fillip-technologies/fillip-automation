"""MySQL-backed administrator authentication for the Fillip dashboard."""

from .database import MySQLConfig, MySQLDatabase
from .models import (
    AdminPublic,
    AdminRecord,
    LoginResult,
    SessionRecord,
    SessionWithAdmin,
)
from .passwords import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from .repository import (
    AdminRepository,
    InMemoryAdminRepository,
    MySQLAdminRepository,
)
from .service import AdminAuthService, bootstrap_from_settings

__all__ = [
    "AdminAuthService",
    "bootstrap_from_settings",
    "AdminPublic",
    "AdminRecord",
    "AdminRepository",
    "InMemoryAdminRepository",
    "LoginResult",
    "MySQLAdminRepository",
    "MySQLConfig",
    "MySQLDatabase",
    "SessionRecord",
    "SessionWithAdmin",
    "hash_password",
    "validate_password_strength",
    "verify_password",
]
