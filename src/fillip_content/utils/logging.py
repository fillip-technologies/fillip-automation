"""Logging setup. Application logs go to stderr only.

stdout is reserved for the MCP stdio protocol — writing anything else there
corrupts the transport. `LOG_FORMAT=text` (default) is human-readable;
`LOG_FORMAT=json` emits one JSON object per line for log collectors.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from fillip_content.utils.redaction import collect_secret_values

_CONFIGURED = False


def _redact(message: str) -> str:
    text = str(message or "")
    for secret in collect_secret_values():
        if secret and secret in text:
            text = text.replace(secret, "[redacted]")
    return text

_RESERVED = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "asctime",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    """Minimal dependency-free JSON log formatter (never includes tracebacks' locals)."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key in _RESERVED or key.startswith("_"):
                continue
            if isinstance(value, str):
                payload[key] = _redact(value)
            elif isinstance(value, (int, float, bool)) or value is None:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = _redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)

    def formatException(self, ei) -> str:  # noqa: N802 - logging API
        return _redact(super().formatException(ei))


class TextFormatter(logging.Formatter):
    """Human-readable formatter that strips configured credentials."""

    def format(self, record: logging.LogRecord) -> str:
        return _redact(super().format(record))


def configure_logging(level: str = "INFO", log_format: str = "text") -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    handler = logging.StreamHandler(stream=sys.stderr)
    if (log_format or "text").strip().lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            TextFormatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
        )
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Keep third-party HTTP noise out of logs.
    for noisy in ("httpx", "httpcore", "anthropic", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"fillip_content.{name}")
