"""Local loopback callback server for capturing OAuth redirect responses.

The MCP host runs this server inside the same asyncio loop as the MCP server.
It only ever binds to a loopback address, captures ``code``/``state`` (or an
``error``) from the redirect path, and hands the code to the configured async
callback (which persists it with the pending OAuth state so a later
``complete_social_connection`` call can finish without pasting the code).
Codes, states and tokens are never logged.
"""

from __future__ import annotations

import asyncio
import html
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import parse_qs, urlparse

from fillip_content.config.settings import Settings
from fillip_content.errors import ConfigurationRequiredError
from fillip_content.utils.logging import get_logger

log = get_logger("social_callback")

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class CallbackServer:
    """A non-blocking loopback HTTP listener for OAuth redirects."""

    def __init__(
        self,
        settings: Settings,
        redirect_uri: str,
        *,
        ttl_seconds: int = 600,
        on_code: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> None:
        self.settings = settings
        self.redirect_uri = redirect_uri
        self.ttl_seconds = ttl_seconds
        self._on_code = on_code
        self._code: str | None = None
        self._state: str | None = None
        self._error: str = ""
        self._server: asyncio.Server | None = None
        self._timer: asyncio.TimerHandle | None = None
        parsed = urlparse(redirect_uri)
        self._host = parsed.hostname or "127.0.0.1"
        self._port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self._path = parsed.path or "/"

    @property
    def running(self) -> bool:
        return self._server is not None and self._server.is_serving()

    async def start(self) -> dict[str, Any]:
        """Bind the listener and return immediately; requests are handled in-loop."""
        if self._server is not None:
            return {"host": self._host, "port": self._port}
        if self._host.lower() not in _LOOPBACK_HOSTS:
            raise ConfigurationRequiredError(
                "The local OAuth callback server only binds to loopback addresses "
                "(127.0.0.1/localhost); use a manual redirect flow for external "
                "redirect URIs."
            )
        self._server = await asyncio.start_server(
            self._handle_request, self._host, self._port
        )
        loop = asyncio.get_running_loop()
        self._timer = loop.call_later(
            max(1, int(self.ttl_seconds)), self._expire
        )
        log.info(
            "OAuth callback server listening on %s:%s%s",
            self._host,
            self._port,
            self._path,
        )
        return {"host": self._host, "port": self._port}

    def get_captured(self) -> dict[str, Any] | None:
        """Return the captured ``{state, code}`` dict, or ``None`` if no code."""
        if self._code is not None:
            return {"state": self._state or "", "code": self._code}
        return None

    @property
    def captured_error(self) -> str:
        return self._error

    def _expire(self) -> None:
        if self._server is not None:
            log.info("OAuth callback server window expired; closing listener.")
            self._close_listener()
            self._timer = None

    def _close_listener(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._server is not None:
            self._server.close()
            self._server = None

    async def close(self) -> None:
        server = self._server
        self._close_listener()
        if server is not None:
            try:
                await server.wait_closed()
            except Exception:  # noqa: BLE001 - cleanup must never raise
                pass

    # ------------------------------------------------------------- HTTP handling

    async def _handle_request(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        status = "400 Bad Request"
        body = "Invalid OAuth callback request."
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=5)
            while True:
                header = await asyncio.wait_for(reader.readline(), timeout=5)
                if not header or header in (b"\r\n", b"\n"):
                    break
            parts = request_line.decode("latin-1", "replace").split()
            if len(parts) < 2:
                return
            method, target = parts[0].upper(), parts[1]
            if method != "GET":
                body = "The OAuth callback only accepts GET requests."
                return
            parsed = urlparse(target)
            if parsed.path != self._path:
                status = "404 Not Found"
                body = "Not found."
                return
            query = {
                key: values[0]
                for key, values in parse_qs(parsed.query).items()
                if values
            }
            if query.get("error"):
                self._error = (
                    query.get("error_description")
                    or query.get("error")
                    or "authorization was denied"
                )[:300]
                body = (
                    "Authorization failed: "
                    + html.escape(self._error)
                    + ". You can close this window."
                )
                return
            code = query.get("code", "").strip()
            state = query.get("state", "").strip()
            if not code or not state:
                body = "Missing OAuth code or state."
                return
            self._code = code
            self._state = state
            if self._on_code is not None:
                try:
                    await self._on_code(state, code)
                except Exception as exc:  # noqa: BLE001 - keep HTTP response alive
                    log.warning(
                        "Could not persist captured OAuth code: %s",
                        type(exc).__name__,
                    )
            log.info("Captured OAuth redirect on local callback server.")
            status = "200 OK"
            body = (
                "<!doctype html><html><head><meta charset='utf-8'/>"
                "<title>Authorization Complete</title></head><body>"
                "<h1>Authorization complete</h1>"
                "<p>You can close this window and finish the connection in "
                "your MCP client.</p></body></html>"
            )
        except (asyncio.TimeoutError, ConnectionError):
            return
        finally:
            try:
                payload = body.encode("utf-8")
                writer.write(
                    (
                        f"HTTP/1.1 {status}\r\n"
                        "Content-Type: text/html; charset=utf-8\r\n"
                        f"Content-Length: {len(payload)}\r\n"
                        "Connection: close\r\n\r\n"
                    ).encode("ascii")
                    + payload
                )
                await writer.drain()
            except OSError:
                pass
            try:
                writer.close()
                await writer.wait_closed()
            except OSError:
                pass
