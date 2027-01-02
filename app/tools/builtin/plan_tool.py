"""Built-in tool for updating the Live Plan Checklist during agent runs."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from app.core.plan_tracker import PlanTracker
from app.security.policy import RiskLevel
from app.tools.base import BaseTool


class PlanStepInput(BaseModel):
    """Schema for a single step in the plan."""

    id: str
    title: str
    status: str = "pending"
    note: Optional[str] = None


class UpdatePlanArgs(BaseModel):
    """Arguments for the update_plan tool."""

    steps: List[PlanStepInput]


class UpdatePlanTool(BaseTool):
    """Tool that updates the Live Plan Checklist during a multi-step agent run."""

    name = "update_plan"
    description = (
        "Update the Live Plan Checklist to reflect progress through a multi-step task. "
        "Use this to show the user which steps are pending, in progress, done, failed, or skipped. "
        "Steps should have an id, title, status, and optional note."
    )
    args_schema = UpdatePlanArgs
    risk_level = RiskLevel.READ_ONLY

    def __init__(self, plan_tracker: Optional[PlanTracker] = None) -> None:
        """Initialize with an optional PlanTracker instance."""
        super().__init__()
        self._plan_tracker = plan_tracker

    def set_plan_tracker(self, tracker: Optional[PlanTracker]) -> None:
        """Set or update the PlanTracker instance (for per-run binding)."""
        self._plan_tracker = tracker

    async def run(self, steps: List[PlanStepInput]) -> str:
        """Update the plan with the provided steps and return confirmation."""
        if self._plan_tracker is None:
            return "Error: plan tracker not configured for this run."

        step_dicts: List[Dict[str, Any]] = []
        for step in steps:
            # Handle both Pydantic models and dicts
            if hasattr(step, "model_dump"):
                step_dict = step.model_dump()
            elif isinstance(step, dict):
                step_dict = dict(step)
            else:
                step_dict = {"id": str(step)}
            step_dicts.append(step_dict)

        self._plan_tracker.set_plan(step_dicts)

        progress = self._plan_tracker.get_progress()
        total = sum(progress.values())
        done = progress.get("done", 0)

        return (
            f"Plan updated: {done}/{total} steps complete. "
            f"Status counts: {progress}"
        )


__all__ = ["UpdatePlanTool", "UpdatePlanArgs", "PlanStepInput"]
