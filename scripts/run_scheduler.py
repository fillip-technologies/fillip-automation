#!/usr/bin/env python3
"""Standalone scheduler worker for due social posts, blogs and automations.

Runs the same `AutomationService.process_due` loop as the MCP server without
needing an MCP host. Requires `AUTOMATION_POLL_SECONDS > 0`; configuration is
loaded from the project `.env` / environment exactly like the MCP server.

Deployment note: dashboard and MCP containers set DISABLE_BACKGROUND_POLLING=1
so this worker is the only process running the background poll loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import sys
import time
from pathlib import Path

# Module-level logger for this script
log = logging.getLogger("scheduler_worker")

HEARTBEAT_INTERVAL_SECONDS = 10.0


def setup_environment() -> Path:
    """Ensure FILLIP_HOME points at the project root before settings load.

    `fillip_content.config.settings` resolves the project root (and `.env`) at
    import time, so this must run before importing it.
    """
    fillip_home = os.environ.get("FILLIP_HOME")
    if fillip_home:
        return Path(fillip_home).expanduser().resolve()
    project_root = Path(__file__).parent.parent.resolve()
    os.environ["FILLIP_HOME"] = str(project_root)
    log.info("FILLIP_HOME not set, using: %s", project_root)
    return project_root


def _write_heartbeat(path: str) -> None:
    if not path:
        return
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{int(time.time())}\n", encoding="utf-8")
    except OSError as exc:  # pragma: no cover - best effort diagnostic
        log.warning("Could not write scheduler heartbeat file: %s", exc)


async def _heartbeat_loop(path: str, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        _write_heartbeat(path)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=HEARTBEAT_INTERVAL_SECONDS)
        except asyncio.TimeoutError:
            continue


async def run_scheduler() -> None:
    """Run the automation poll loop independently of the MCP server."""
    setup_environment()

    from fillip_content.config.settings import Settings
    from fillip_content.container import Runtime
    from fillip_content.errors import FillipError
    from fillip_content.utils.logging import configure_logging
    from fillip_content.utils.redaction import redact_text

    try:
        settings = Settings()
    except Exception as exc:  # noqa: BLE001 - clear startup failure message
        log.error("Scheduler configuration is invalid: %s", redact_text(str(exc)))
        raise SystemExit(2) from None
    configure_logging(settings.log_level, settings.log_format)
    if settings.disable_background_polling:
        log.error(
            "DISABLE_BACKGROUND_POLLING is enabled; the standalone scheduler "
            "worker cannot start with background polling disabled. Unset it for "
            "the scheduler service."
        )
        raise SystemExit(2)

    try:
        runtime = Runtime(settings)
        effective = runtime.settings
        # Validate the effective (persisted + env) configuration before starting.
        effective.validate_startup()
    except FillipError as exc:
        log.error("Scheduler configuration error: %s", redact_text(str(exc)))
        raise SystemExit(2) from None
    except Exception as exc:  # noqa: BLE001 - clear startup failure message
        log.error(
            "Scheduler failed to initialise: %s",
            redact_text(str(exc)),
        )
        raise SystemExit(2) from None

    if effective.disable_background_polling:
        log.error(
            "Background polling is disabled by persisted/effective settings; "
            "the standalone scheduler worker cannot start. Enable polling in "
            "the dashboard scheduler settings or remove the persisted override."
        )
        await runtime.aclose()
        raise SystemExit(2)

    if effective.automation_poll_seconds <= 0:
        log.error(
            "AUTOMATION_POLL_SECONDS must be greater than 0 to run the standalone "
            "scheduler worker (for example AUTOMATION_POLL_SECONDS=30 in .env or "
            "the environment)."
        )
        await runtime.aclose()
        raise SystemExit(2)

    for warning in effective.startup_warnings():
        log.warning(warning)

    runtime.automation_service.start_polling()
    log.info(
        "Scheduler started independently (pid=%s). Processing due social posts, "
        "scheduled blogs and automatic automations every %s seconds. "
        "SOCIAL_MODE=%s, CMS_MODE=%s",
        os.getpid(),
        effective.automation_poll_seconds,
        effective.social_mode,
        effective.cms_mode,
    )

    shutdown_event = asyncio.Event()

    def handle_signal() -> None:
        log.info("Received shutdown signal, will stop after current cycle...")
        shutdown_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, handle_signal)
        except (NotImplementedError, RuntimeError):
            # Not supported on some platforms (e.g. Windows event loops).
            log.debug("Signal handler not supported in current context")

    heartbeat_path = effective.scheduler_heartbeat_path
    heartbeat_task: asyncio.Task | None = None
    if heartbeat_path:
        _write_heartbeat(heartbeat_path)
        heartbeat_task = asyncio.create_task(
            _heartbeat_loop(heartbeat_path, shutdown_event)
        )

    try:
        await shutdown_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        log.info("Shutdown signal received, stopping polling...")
        shutdown_event.set()
        if heartbeat_task is not None:
            heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await heartbeat_task
        await runtime.automation_service.stop_polling()
        await runtime.aclose()
        log.info("Scheduler stopped gracefully (pid=%s)", os.getpid())


def main() -> None:
    """Entry point for the standalone scheduler worker."""
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )
    print("MCP-Auto Social Scheduler Worker", file=sys.stderr)
    print("=" * 50, file=sys.stderr)
    print("This worker runs independently of Claude Desktop.", file=sys.stderr)
    print("Press Ctrl+C to stop gracefully.", file=sys.stderr)
    print(file=sys.stderr)

    try:
        asyncio.run(run_scheduler())
    except KeyboardInterrupt:
        print("\nKeyboardInterrupt received, exiting...", file=sys.stderr)


if __name__ == "__main__":
    main()
