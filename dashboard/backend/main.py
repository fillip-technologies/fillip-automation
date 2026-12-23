#!/usr/bin/env python3
"""Dashboard backend entrypoint."""

import os
import sys
from pathlib import Path

import uvicorn


def _detect_project_root() -> Path:
    """Find the repo root (the directory holding pyproject.toml).

    This must match `fillip_content.config.settings._detect_project_root`.
    `__file__` lives in `<root>/dashboard/backend/main.py`, so walking up to the
    nearest pyproject.toml avoids pointing FILLIP_HOME at `dashboard/` and
    silently ignoring the project `.env`.
    """
    here = Path(__file__).resolve()
    for candidate in (here.parent, *here.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return Path.cwd()


# Ensure FILLIP_HOME is set before importing settings
fillip_home = os.environ.get("FILLIP_HOME", "").strip()
if not fillip_home:
    project_root = _detect_project_root()
    os.environ["FILLIP_HOME"] = str(project_root)
    print(f"FILLIP_HOME not set, using: {project_root}")

from dashboard.backend.api.server import create_app

if __name__ == "__main__":
    app = create_app()
    host = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
    port = int(os.environ.get("DASHBOARD_PORT", "8100"))
    log_level = os.environ.get("LOG_LEVEL", "info").lower()
    
    print(f"Starting Fillip Dashboard Backend on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level=log_level)