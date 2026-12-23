"""Security helpers for the Fillip dashboard backend.

* Server-side administrator sessions are opaque random tokens stored (hashed)
  in MySQL and delivered with HttpOnly, SameSite cookies.
* Lightweight in-memory rate limiting for sensitive/expensive endpoints.
* Security response headers.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import defaultdict
from typing import Any

from fillip_content.container import Runtime

SESSION_COOKIE_NAME = "fillip_admin_session"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
}


def resolve_session_ttl(runtime: Runtime | None = None) -> int:
    settings = getattr(runtime, "settings", None)
    raw = getattr(settings, "admin_session_ttl_seconds", None)
    if raw is None:
        raw = os.environ.get("ADMIN_SESSION_TTL_SECONDS", "43200")
    try:
        ttl = int(raw)
    except (TypeError, ValueError):
        ttl = 43200
    return min(max(ttl, 300), 604800)


def cookie_should_be_secure(request: Any, runtime: Runtime | None = None) -> bool:
    settings = getattr(runtime, "settings", None)
    configured = bool(getattr(settings, "admin_cookie_secure", False))
    env_raw = os.environ.get("ADMIN_COOKIE_SECURE", "").strip().lower()
    if env_raw in {"1", "true", "yes", "on"}:
        configured = True
    if configured:
        return True
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    return forwarded == "https" or getattr(request.url, "scheme", "") == "https"


class RateLimiter:
    """Sliding-window in-memory limiter keyed by client + endpoint class."""

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self.window_seconds = self._int_env("RATE_LIMIT_WINDOW_SECONDS", 60, 1, 3600)
        self.limits = {
            "auth": self._int_env("RATE_LIMIT_AUTH_REQUESTS", 10, 1, 10000),
            "test_connection": self._int_env(
                "RATE_LIMIT_TEST_CONNECTION_REQUESTS", 20, 1, 10000
            ),
            "expensive": self._int_env(
                "RATE_LIMIT_EXPENSIVE_REQUESTS", 60, 1, 100000
            ),
        }
        self._events: dict[tuple[str, str], list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    @staticmethod
    def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
        raw = os.environ.get(name, "").strip()
        try:
            value = int(raw) if raw else default
        except ValueError:
            value = default
        return min(max(value, minimum), maximum)

    def category(self, method: str, path: str) -> str | None:
        if not self.enabled or method == "OPTIONS":
            return None
        if path == "/api/auth/login":
            return "auth"
        if path == "/api/settings/test-connection":
            return "test_connection"
        if method in {"POST", "PUT", "PATCH", "DELETE"} and (
            path.startswith("/api/autopilot")
            or path.startswith("/api/blogs/generate")
            or path.startswith("/api/blogs/import")
            or path.startswith("/api/seo-optimizer")
            or path.endswith("/optimize")
            or path.endswith("/publish")
            or path.endswith("/bulk-optimize")
            or path.endswith("/bulk-audit")
        ):
            return "expensive"
        return None

    def check(self, client_key: str, category: str) -> tuple[bool, int]:
        if not self.enabled:
            return True, 0
        now = time.monotonic()
        window = float(self.window_seconds)
        limit = self.limits[category]
        key = (client_key, category)
        with self._lock:
            events = [
                stamp
                for stamp in self._events.get(key, [])
                if now - stamp < window
            ]
            if len(events) >= limit:
                retry_after = max(1, int(math.ceil(window - (now - events[0]))))
                self._events[key] = events
                return False, retry_after
            events.append(now)
            self._events[key] = events
            # Opportunistically drop stale buckets.
            if len(self._events) > 2048:
                stale = [
                    bucket
                    for bucket, stamps in self._events.items()
                    if not stamps or now - stamps[-1] >= window
                ]
                for bucket in stale:
                    self._events.pop(bucket, None)
        return True, 0


def client_key(request: Any) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    client = getattr(request, "client", None)
    return getattr(client, "host", None) or "unknown"
