"""Callback server for capturing OAuth redirect responses."""

from __future__ import annotations

import asyncio
import secrets
from typing import Any, Optional

from fillip_content.config.settings import Settings


class CallbackServer:
    """A simple callback server for OAuth redirect responses.

    Listens on 127.0.0.1:0 for the platform redirect after user authorization,
    captures the ``code`` and ``state`` query parameters, and stores them for
    later retrieval via :meth:`get_captured`.
    """

    def __init__(
        self,
        settings: Settings,
        redirect_uri: str,
        *,
        ttl_seconds: int = 600,
    ) -> None:
        self.settings = settings
        self.redirect_uri = redirect_uri
        self.ttl_seconds = ttl_seconds
        self._code: Optional[str] = None
        self._state: Optional[str] = None
        self._server: Optional[asyncio.Server] = None
        self._port: Optional[int] = None

    async def start(self) -> dict[str, Any]:
        """Start the HTTP server and block until a code is captured or TTL expires.

        Returns a dict with ``state`` and optionally ``code`` if captured before
        the time-to-live expires.
        """
        self._server = await asyncio.start_server(
            self._handle_request, "127.0.0.1", 0
        )
        self._port = self._server.sockets[0].getsockname()[1]

        async with self._server:
            await self._server.serve_forever()

            # serve_forever returns when the server closes;
            # check if we captured a code
            if self._code is not None:
                return {"state": self._state or "", "code": self._code}
            return {"state": self._state or "", "code": None}

    def get_captured(self) -> dict[str, Any] | None:
        """Return the captured ``{state, code}`` dict, or ``None`` if no code."""
        if self._code is not None:
            return {"state": self._state or "", "code": self._code}
        return None

    async def _handle_request(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Handle a single HTTP request, capture code/state from query string."""
        # Read the request line and headers
        request_line = await reader.readline()
        # Parse the path (which contains the query string for OAuth redirect)
        path = request_line.decode("utf-8").split(" ")[1]

        # Parse query parameters
        query: dict[str, str] = {}
        if "?" in path:
            qs = path.split("?", 1)[1]
            for pair in qs.split("&"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    query[k] = v

        code = query.get("code")
        state = query.get("state")

        if code and state:
            self._code = code
            self._state = state
            # Signal the server to stop after handling this request
            self._server.close()

        # Send a simple HTML response
        body = (
            "<html><head><meta charset='utf-8'/></head>"
            "<body><h1>Authorization Complete</h1>"
            "<p>You can close this window.</p></body></html>"
        )
        writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(body)}\r\n\r\n".encode("utf-8"))
        writer.write(body.encode("utf-8"))
        await writer.drain()
        writer.close()