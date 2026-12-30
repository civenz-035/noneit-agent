"""Scheduler data models for proactive jobs."""
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

from app.core.run_guards import MAX_STEPS_LIMIT
from app.scheduler.cron import CronError, CronExpression


class JobCreate(BaseModel):
    """Payload for creating or updating a scheduled job."""

    name: str = Field(..., min_length=1, max_length=120)
    prompt: str = Field(..., min_length=1, max_length=8000)
    cron: Optional[str] = None
    interval_seconds: Optional[int] = Field(default=None, ge=60, le=2_592_000)
    one_shot: bool = False
    enabled: bool = True
    channel: Optional[str] = None
    recipient: Optional[str] = None
    session_id: Optional[str] = None
    max_steps: int = Field(default=6, ge=1, le=MAX_STEPS_LIMIT)


class ScheduleJob(BaseModel):
    """A stored job with its schedule and last known state."""

    id: str
    name: str
    prompt: str
    cron: Optional[str] = None
    interval_seconds: Optional[int] = None
    one_shot: bool = False
    enabled: bool = True
    channel: Optional[str] = None
    recipient: Optional[str] = None
    session_id: Optional[str] = None
    max_steps: int = 6
    created_at: str
    updated_at: str
    last_run_at: Optional[str] = None
    last_status: Optional[str] = None
    last_error: Optional[str] = None
    next_run_at: Optional[str] = None


def validate_schedule(cron: Optional[str], interval_seconds: Optional[int]) -> None:
    """Require exactly one schedule form and validate it."""
    if bool(cron) == bool(interval_seconds):
        raise ValueError("set exactly one of cron or interval_seconds")
    if cron:
        try:
            CronExpression(cron)
        except CronError as exc:
            raise ValueError(f"invalid cron: {exc}") from None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
