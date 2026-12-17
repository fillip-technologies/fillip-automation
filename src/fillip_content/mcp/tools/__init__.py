"""Shared MCP tool helpers."""

from __future__ import annotations

import functools
import inspect
import logging
import re
import traceback
from typing import Any, Callable

from mcp.server.mcpserver.exceptions import ToolError

from fillip_content.errors import (
    AIProviderError,
    CMSAuthError,
    CMSNotFoundError,
    CMSRateLimitError,
    CMSValidationError,
    ConfigurationRequiredError,
    ContentValidationError,
    FillipError,
    ProviderError,
    SocialAuthError,
    SocialPermissionError,
    SocialRateLimitError,
    SocialRequestError,
    StorageError,
)

log = logging.getLogger("fillip_content.mcp.tools")

# Redact credentials before anything reaches logs or the MCP client. These are
# deliberately broad: a leaked token in diagnostics is worse than a redaction.
_QUERY_SECRET = re.compile(
    r"(?i)\b(access_token|refresh_token|client_secret|client_id|code_verifier|"
    r"code_challenge|appsecret_proof|id_token|fb_exchange_token|state|code)"
    r"=([^&\s\"']+)"
)
_BEARER = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]+")
_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"\bEAA[A-Za-z0-9]{8,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),
    re.compile(r"\b[A-Za-z0-9_\-]{43}=\b"),
)


def _sanitize(text: str) -> str:
    text = _QUERY_SECRET.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _BEARER.sub(lambda match: f"{match.group(1)}[redacted]", text)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


def _category(exc: BaseException) -> str:
    if isinstance(exc, ConfigurationRequiredError):
        return "configuration"
    if isinstance(exc, (SocialAuthError, CMSAuthError)):
        return "authentication"
    if isinstance(exc, (SocialPermissionError, PermissionError)):
        return "permission"
    if isinstance(exc, (SocialRateLimitError, CMSRateLimitError)):
        return "rate_limit"
    if isinstance(exc, (ContentValidationError, CMSValidationError)):
        return "validation"
    if isinstance(exc, CMSNotFoundError):
        return "not_found"
    if isinstance(exc, SocialRequestError):
        text = str(exc).lower()
        if "not found" in text or "not connected" in text:
            return "not_found"
        return "request"
    if isinstance(exc, (ProviderError, AIProviderError)):
        return "provider"
    if isinstance(exc, StorageError):
        return "storage"
    if isinstance(exc, OSError):
        return "storage"
    if isinstance(exc, (ValueError, TypeError, KeyError, AttributeError, LookupError)):
        return "invalid_input"
    return "internal"


def _http_status(exc: BaseException) -> int | None:
    """Best-effort HTTP status without importing a specific HTTP client."""
    for attribute in ("status_code", "status"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def _message(exc: BaseException, limit: int = 400) -> str:
    text = str(exc).strip() or "no details were returned"
    return _sanitize(text)[:limit]


def _handle(exc: Exception, name: str) -> ToolError:
    category = _category(exc)
    status = _http_status(exc)
    status_note = f" HTTP {status}" if status is not None else ""
    message = _message(exc)
    label = f"{name} failed [{category}{status_note}]: {message}"
    if isinstance(exc, FillipError):
        log.warning("MCP tool %s failed [%s]%s: %s", name, category, status_note, message)
    else:
        # Unexpected exception: keep the full traceback server-side for debugging,
        # but sanitize it so tokens/codes never reach the log or the client.
        log.error(
            "MCP tool %s failed [%s]%s\n%s",
            name,
            category,
            status_note,
            _sanitize(traceback.format_exc()),
        )
    return ToolError(label)


def guard(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Convert failures into readable, sanitized MCP tool errors.

    Anticipated `FillipError`s keep their user-facing message. Unexpected
    exceptions are logged with a traceback and returned as a categorized error
    instead of the MCP SDK's generic "Error executing tool ..." response.
    """
    name = getattr(fn, "__name__", "tool")

    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - converted to ToolError
                raise _handle(exc, name) from exc

        return async_wrapper

    @functools.wraps(fn)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - converted to ToolError
            raise _handle(exc, name) from exc

    return sync_wrapper
