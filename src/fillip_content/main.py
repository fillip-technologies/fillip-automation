"""Entrypoint: run the MCP server over stdio (default) or streamable HTTP."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import fillip_content
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import FillipError
from fillip_content.mcp.server import create_server
from fillip_content.utils.logging import configure_logging, get_logger

log = get_logger("main")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="fillip-blog-mcp",
        description="Fillip AI Blog Manager MCP server",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default=None,
        help="MCP transport (default: MCP_TRANSPORT or stdio)",
    )
    parser.add_argument("--host", default=None, help="HTTP bind host")
    parser.add_argument("--port", type=int, default=None, help="HTTP bind port")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level, settings.log_format)
    log.info(
        "Runtime: fillip_content %s (pid %s) from %s; cwd=%s",
        fillip_content.__version__,
        os.getpid(),
        Path(fillip_content.__file__).resolve().parent,
        Path.cwd(),
    )
    log.info(
        "Configuration: social_mode=%s social_store=%s cms_mode=%s",
        settings.social_mode,
        settings.social_store_path,
        settings.cms_mode,
    )
    for warning in settings.startup_warnings():
        log.warning(warning)

    try:
        runtime = Runtime(settings)
    except FillipError as exc:
        log.error("Configuration error: %s", exc)
        raise SystemExit(2) from exc

    server = create_server(runtime=runtime)
    transport = args.transport or settings.mcp_transport
    if transport == "stdio":
        log.info("Starting Fillip Blog Manager MCP over stdio (CMS mode: %s)", settings.cms_mode)
        server.run("stdio")
    else:
        host = args.host or settings.mcp_host
        port = args.port or settings.mcp_port
        log.info(
            "Starting Fillip Blog Manager MCP over streamable HTTP on %s:%s/mcp "
            "(CMS mode: %s)",
            host,
            port,
            settings.cms_mode,
        )
        server.run("streamable-http", host=host, port=port)


if __name__ == "__main__":
    main(sys.argv[1:])
