"""Secret redaction helpers for logs and API errors.

Credentials are environment-only. This module collects configured credential
values and removes them from human-readable text before it is logged or returned
to a browser. It never logs or returns the collected values themselves.
"""

from __future__ import annotations

import os
from typing import Any, Iterable

# Settings fields that hold credentials (SecretStr values).
SECRET_SETTINGS_FIELDS = (
    "anthropic_api_key",
    "gemini_api_key",
    "openai_api_key",
    "image_provider_api_key",
    "magnificent_api_key",
    "fillip_cms_api_key",
    "research_api_key",
    "linkedin_client_secret",
    "meta_app_secret",
    "x_client_secret",
    "youtube_client_secret",
    "social_token_key",
    "mysql_password",
    "initial_admin_password",
)

# Common process environment variable names holding credentials.
SECRET_ENV_NAMES = (
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "IMAGE_PROVIDER_API_KEY",
    "MAGNIFIC_API_KEY",
    "MAGNIFICENT_API_KEY",
    "FILLIP_CMS_API_KEY",
    "RESEARCH_API_KEY",
    "LINKEDIN_CLIENT_SECRET",
    "META_APP_SECRET",
    "X_CLIENT_SECRET",
    "YOUTUBE_CLIENT_SECRET",
    "SOCIAL_TOKEN_KEY",
    "MYSQL_PASSWORD",
    "MYSQL_ROOT_PASSWORD",
    "INITIAL_ADMIN_PASSWORD",
)

_SECRET_NAME_HINTS = ("_API_KEY", "_SECRET", "_TOKEN", "_PASSWORD")


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        value = getter()
    return str(value or "").strip()


def collect_secret_values(
    settings: Any | None = None,
    extra: Iterable[str] = (),
) -> list[str]:
    values: set[str] = set()
    if settings is not None:
        for field in SECRET_SETTINGS_FIELDS:
            text = _as_text(getattr(settings, field, None))
            if len(text) >= 4:
                values.add(text)
    for name in SECRET_ENV_NAMES:
        text = _as_text(os.environ.get(name, ""))
        if len(text) >= 4:
            values.add(text)
    for name, raw in os.environ.items():
        upper = name.upper()
        if any(upper.endswith(hint) for hint in _SECRET_NAME_HINTS):
            text = _as_text(raw)
            if len(text) >= 4:
                values.add(text)
    for value in extra:
        text = _as_text(value)
        if len(text) >= 4:
            values.add(text)
    return sorted(values, key=len, reverse=True)


def redact_text(text: str, *, settings: Any | None = None, extra: Iterable[str] = ()) -> str:
    """Replace any configured credential value in ``text`` with [redacted]."""
    result = str(text or "")
    for secret in collect_secret_values(settings, extra):
        if secret and secret in result:
            result = result.replace(secret, "[redacted]")
    return result
