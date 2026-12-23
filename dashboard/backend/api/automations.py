"""Automation REST endpoints for the Fillip Dashboard."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Path, Query
from pydantic import BaseModel

from fillip_content.container import Runtime
from fillip_content.schemas.automation import (
    Automation,
    AutomationList,
    AutomationRun,
    AutomationRunList,
)
from fillip_content.services.automation_service import AutomationService

from .deps import get_runtime

router = APIRouter(tags=["automations"])


class SetEnabledRequest(BaseModel):
    enabled: bool = True


def _get_svc(runtime: Runtime) -> AutomationService:
    return runtime.automation_service


@router.get("", response_model=AutomationList, summary="List automations")
async def list_automations(
    runtime: Runtime = Depends(get_runtime),
    enabled: bool | None = Query(default=None, description="Filter by enabled status"),
) -> AutomationList:
    """List automations."""
    svc = _get_svc(runtime)
    items = await svc.list_automations(enabled=enabled)
    return AutomationList(items=items, total=len(items))


@router.post("", response_model=Automation, summary="Create automation")
async def create_automation(
    runtime: Runtime = Depends(get_runtime),
    automation: Automation = Body(...),
) -> Automation:
    """Create a new automation rule."""
    return await _get_svc(runtime).create_automation(automation=automation)


@router.get("/runs", response_model=AutomationRunList, summary="List automation runs")
async def list_runs(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str | None = Query(default=None, description="Filter by automation ID"),
    limit: int = Query(default=20, ge=1, le=200, description="Max items"),
) -> AutomationRunList:
    """List automation execution history across all rules or one rule."""
    runs = await _get_svc(runtime).list_runs(automation_id=automation_id, limit=limit)
    return AutomationRunList(items=runs, total=len(runs))


@router.get("/{automation_id}", response_model=Automation, summary="Get automation")
async def get_automation(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str = Path(..., description="Automation ID"),
) -> Automation:
    """Get a specific automation."""
    return await _get_svc(runtime).get_automation(automation_id=automation_id)


@router.put("/{automation_id}", response_model=Automation, summary="Update automation")
async def update_automation(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str = Path(..., description="Automation ID"),
    automation: Automation = Body(...),
) -> Automation:
    """Update an existing automation rule in place."""
    return await _get_svc(runtime).update_automation(automation_id, automation)


@router.delete("/{automation_id}", response_model=Automation, summary="Delete automation")
async def delete_automation(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str = Path(..., description="Automation ID"),
) -> Automation:
    """Delete an automation rule."""
    return await _get_svc(runtime).delete_automation(automation_id)


@router.post("/{automation_id}/enable", response_model=Automation, summary="Enable/disable automation")
async def set_automation_enabled(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str = Path(..., description="Automation ID"),
    payload: SetEnabledRequest = Body(...),
) -> Automation:
    """Enable or disable an automation."""
    return await _get_svc(runtime).set_enabled(
        automation_id=automation_id, enabled=payload.enabled
    )


@router.post("/{automation_id}/run", response_model=AutomationRun, summary="Run automation manually")
async def run_automation_now(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str = Path(..., description="Automation ID"),
) -> AutomationRun:
    """Run an automation manually."""
    return await _get_svc(runtime).run_automation(automation_id=automation_id)


@router.get("/{automation_id}/runs", response_model=AutomationRunList, summary="List runs for an automation")
async def list_automation_runs(
    runtime: Runtime = Depends(get_runtime),
    automation_id: str = Path(..., description="Automation ID"),
    limit: int = Query(default=20, ge=1, le=200, description="Max items"),
) -> AutomationRunList:
    """List execution history for one automation."""
    runs = await _get_svc(runtime).list_runs(automation_id=automation_id, limit=limit)
    return AutomationRunList(items=runs, total=len(runs))
