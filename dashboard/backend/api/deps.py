"""FastAPI dependencies for the dashboard."""
from __future__ import annotations

from fastapi import Depends, Request

from fillip_content.container import Runtime


def get_runtime(request: Request) -> Runtime:
    """Dependency to get Runtime from app state."""
    return request.app.state.runtime


# Re-export for convenience
RuntimeDep = Depends(get_runtime)