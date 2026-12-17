#!/usr/bin/env python3
"""Standalone scheduler worker for due social posts, blogs and automations.

Runs the same `AutomationService.process_due` loop as the MCP server without
needing an MCP host. Requires `AUTOMATION_POLL_SECONDS > 0`; configuration is
loaded from the project `.env` / environment exactly like the MCP server.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

# Module-level logger for this script
log = logging.getLogger("scheduler_worker")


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


async def run_scheduler() -> None:
    """Run the automation poll loop independently of the MCP server."""
    setup_environment()

    from fillip_content.config.settings import Settings
    from fillip_content.container import Runtime
    from fillip_content.utils.logging import configure_logging

    settings = Settings()
    configure_logging(settings.log_level, settings.log_format)
    if settings.automation_poll_seconds <= 0:
        raise SystemExit(
            "AUTOMATION_POLL_SECONDS must be greater than 0 to run the standalone "
            "scheduler worker (for example AUTOMATION_POLL_SECONDS=30 in .env or "
            "the environment)."
        )
    runtime = Runtime(settings)
    # Fail fast on invalid production configuration before starting the loop.
    settings.validate_startup()

    runtime.automation_service.start_polling()
    log.info(
        "Scheduler started independently (pid=%s). Processing due social posts, "
        "scheduled blogs and automatic automations every %s seconds. "
        "SOCIAL_MODE=%s, CMS_MODE=%s",
        os.getpid(),
        settings.automation_poll_seconds,
        settings.social_mode,
        settings.cms_mode,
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

    try:
        await shutdown_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        log.info("Shutdown signal received, stopping polling...")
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
    print("MCP-Auto Social Scheduler Worker")
    print("=" * 50)
    print("This worker runs independently of Claude Desktop.")
    print("Press Ctrl+C to stop gracefully.")
    print()

    try:
        asyncio.run(run_scheduler())
    except KeyboardInterrupt:
        print("\nKeyboardInterrupt received, exiting...")


if __name__ == "__main__":
    main()
