"""Argon2id password hashing and password policy helpers."""

from __future__ import annotations

import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from fillip_content.errors import AdminValidationError

# OWASP-recommended Argon2id parameters (64 MiB, 3 iterations, 4 lanes).
_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)

# A process-local hash used to equalize timing for unknown identifiers.
_DUMMY_HASH = _HASHER.hash(secrets.token_urlsafe(32))

_WEAK_PASSWORDS = {
    "password1234",
    "passwordpassword",
    "administrator",
    "administrator1",
    "changeme1234",
    "welcome12345",
    "letmein12345",
    "qwerty123456",
    "123456789012",
}


def hash_password(password: str) -> str:
    """Hash a password with Argon2id. Only the encoded hash is stored."""
    if not isinstance(password, str) or not password:
        raise AdminValidationError("A password is required.")
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password against an encoded Argon2id hash (timing-safe)."""
    if not password_hash or not isinstance(password, str) or not password:
        return False
    try:
        return bool(_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    """Spend comparable verification time for unknown identifiers."""
    try:
        _HASHER.verify(_DUMMY_HASH, str(password or ""))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        pass


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return bool(_HASHER.check_needs_rehash(password_hash))
    except (InvalidHashError, VerificationError):
        return True


def validate_password_strength(
    password: str,
    *,
    identifier: str = "",
) -> str:
    """Validate a new password and return it unchanged when acceptable."""
    if not isinstance(password, str):
        raise AdminValidationError("Password must be text.")
    if len(password) < 12:
        raise AdminValidationError("Password must be at least 12 characters long.")
    if len(password) > 256:
        raise AdminValidationError("Password must be 256 characters or fewer.")
    lowered = password.strip().lower()
    if lowered in _WEAK_PASSWORDS:
        raise AdminValidationError("Choose a less common password.")
    if identifier and identifier.strip().lower() in lowered:
        raise AdminValidationError("Password must not contain the email or username.")
    categories = sum(
        (
            bool(re.search(r"[a-z]", password)),
            bool(re.search(r"[A-Z]", password)),
            bool(re.search(r"\d", password)),
            bool(re.search(r"[^A-Za-z0-9]", password)),
        )
    )
    if categories < 3:
        raise AdminValidationError(
            "Password must include at least three of: lowercase, uppercase, "
            "numbers, symbols."
        )
    return password
