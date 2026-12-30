"""Scheduler routes: manage proactive jobs and run one immediately."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.run_guards import MAX_STEPS_LIMIT
from app.scheduler.cron import next_run_iso
from app.scheduler.models import JobCreate, utc_now_iso, validate_schedule
from app.scheduler.runner import get_scheduler_runner
from app.scheduler.store import SQLiteJobStore
from app.security import Role, require_auth

router = APIRouter()


class JobUpdate(BaseModel):
    """Partial update; only provided fields change."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    prompt: Optional[str] = Field(default=None, min_length=1, max_length=8000)
    cron: Optional[str] = None
    interval_seconds: Optional[int] = Field(default=None, ge=60, le=2_592_000)
    enabled: Optional[bool] = None
    channel: Optional[str] = None
    recipient: Optional[str] = None
    session_id: Optional[str] = None
    max_steps: Optional[int] = Field(default=None, ge=1, le=MAX_STEPS_LIMIT)


def _next_for(cron: Optional[str], interval: Optional[int]) -> Optional[str]:
    if not cron and not interval:
        return None
    return next_run_iso(
        cron,
        interval,
        tz_offset_hours=get_settings().scheduler_utc_offset_hours,
    )


@router.get("/scheduler/jobs", dependencies=[Depends(require_auth(Role.READER))])
async def list_jobs() -> Dict[str, Any]:
    """List every scheduled job with its next run time."""
    store = SQLiteJobStore()
    return {"jobs": [job.model_dump() for job in store.list_jobs()]}


@router.post("/scheduler/jobs", dependencies=[Depends(require_auth(Role.ADMIN))])
async def create_job(payload: JobCreate) -> Dict[str, Any]:
    """Create a job; cron is evaluated at SCHEDULER_UTC_OFFSET_HOURS."""
    try:
        validate_schedule(payload.cron, payload.interval_seconds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    store = SQLiteJobStore()
    next_run = _next_for(payload.cron, payload.interval_seconds) if payload.enabled else None
    return store.add(payload, next_run_at=next_run).model_dump()


@router.patch(
    "/scheduler/jobs/{job_id}", dependencies=[Depends(require_auth(Role.ADMIN))]
)
async def update_job(job_id: str, payload: JobUpdate) -> Dict[str, Any]:
    """Change a job; a new schedule recomputes its next run."""
    store = SQLiteJobStore()
    job = store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    changes = payload.model_dump(exclude_unset=True)
    merged_cron = changes.get("cron", job.cron)
    merged_interval = changes.get("interval_seconds", job.interval_seconds)
    merged_enabled = changes.get("enabled", job.enabled)
    schedule_changed = "cron" in changes or "interval_seconds" in changes
    if schedule_changed or "enabled" in changes:
        try:
            validate_schedule(merged_cron, merged_interval)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    next_run = _next_for(merged_cron, merged_interval) if merged_enabled else None
    updated = store.update(
        job_id,
        changes,
        next_run_at=next_run,
        clear_next_run=next_run is None and not merged_enabled,
    )
    return updated.model_dump()


@router.delete(
    "/scheduler/jobs/{job_id}", dependencies=[Depends(require_auth(Role.ADMIN))]
)
async def delete_job(job_id: str) -> Dict[str, Any]:
    """Delete a job and keep its run history untouched."""
    if not SQLiteJobStore().delete(job_id):
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return {"deleted": True, "job_id": job_id}


@router.post(
    "/scheduler/jobs/{job_id}/run", dependencies=[Depends(require_auth(Role.ADMIN))]
)
async def run_job_now(job_id: str) -> Dict[str, Any]:
    """Run a job immediately without moving its normal schedule."""
    job = SQLiteJobStore().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return await get_scheduler_runner().run_job(
        job, slot=f"manual:{utc_now_iso()}", reschedule=False
    )


@router.get(
    "/scheduler/jobs/{job_id}/runs",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def job_runs(job_id: str, limit: int = 20) -> Dict[str, Any]:
    """Recent runs for one job, newest first."""
    store = SQLiteJobStore()
    if store.get(job_id) is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return {"runs": store.recent_runs(job_id, limit=limit)}
