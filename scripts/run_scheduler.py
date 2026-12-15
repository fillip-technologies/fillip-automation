#!/usr/bin/env python3
import asyncio
import signal
import sys
import os
import logging
from pathlib import Path

# Module-level logger for this script
log = logging.getLogger("scheduler_worker")


def setup_environment():
    """Ensure environment variables and paths are configured."""
    fillip_home = os.environ.get("FILLIP_HOME")
    if not fillip_home:
        project_root = str(Path(__file__).parent.parent.resolve())
        os.environ["FILLIP_HOME"] = project_root
        log.info("FILLIP_HOME not set, using: %s", project_root)


async def run_scheduler():
    """Run the automation poll loop independently of the MCP server."""
    from fillip_content.config.settings import Settings
    from fillip_content.container import Runtime

    setup_environment()
    settings = Settings(_env_file=None)
    runtime = Runtime(settings)

    # Start polling - this launches the background task that checks for
    # due posts and automations on each interval
    runtime.automation_service.start_polling()

    poll_interval = settings.automation_poll_seconds or 30
    log.info(
        "Scheduler started independently (pid=%s). "
        "Processing due posts every %s seconds. "
        "SOCIAL_MODE=%s, AUTOMATION_POLL_SECONDS=%s",
        os.getpid(),
        poll_interval,
        settings.social_mode,
        settings.automation_poll_seconds,
    )

    # Handle graceful shutdown
    shutdown_event = asyncio.Event()

    def handle_signal():
        log.info("Received shutdown signal, will stop after current cycle...")
        shutdown_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, handle_signal)
        except NotImplementedError:
            # add_signal_handler not supported in all contexts (e.g., some embedded event loops)
            log.debug("Signal handler not supported in current context")

    try:
        # Wait for shutdown signal
        await shutdown_event.wait()
    finally:
        log.info("Shutdown signal received, stopping polling...")
        await runtime.automation_service.stop_polling()
        await runtime.aclose()
        log.info("Scheduler stopped gracefully (pid=%s)", os.getpid())


def main():
    """Entry point for the standalone scheduler worker."""
    print("MCP-Auto Social Scheduler Worker")
    print("=" * 50)
    print("This worker runs independently of Claude Desktop.")
    print("Press Ctrl+C to stop gracefully.")
    print()

    # Configure basic logging for standalone mode
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        asyncio.run(run_scheduler())
    except KeyboardInterrupt:
        print("\nKeyboardInterrupt received, exiting...")


if __name__ == "__main__":
    main()