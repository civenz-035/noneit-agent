"""Plan tracker for monitoring agent execution steps."""
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel


class PlanStep(BaseModel):
    """A single step in an execution plan."""
    id: str
    title: str
    status: str = "pending"  # "pending" | "in_progress" | "done" | "failed" | "skipped"
    note: Optional[str] = None


class PlanTracker:
    """Tracks execution plan steps through their lifecycle."""
    
    def __init__(self, steps: Optional[List[Union[PlanStep, Dict[str, Any]]]] = None) -> None:
        self.steps: List[PlanStep] = []
        if steps:
            for step in steps:
                if isinstance(step, PlanStep):
                    self.steps.append(step)
                else:
                    self.steps.append(PlanStep(**step))

    def set_plan(self, steps: List[Union[PlanStep, Dict[str, Any]]]) -> None:
        """Replace the entire plan with new steps."""
        self.steps = []
        for step in steps:
            if isinstance(step, PlanStep):
                self.steps.append(step)
            else:
                self.steps.append(PlanStep(**step))

    def update_step(self, step_id: str, status: str, note: Optional[str] = None) -> bool:
        """Update a step's status and optional note. Returns True if step was found."""
        for step in self.steps:
            if step.id == step_id:
                step.status = status
                if note is not None:
                    step.note = note
                return True
        return False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the plan to a dictionary."""
        return {
            "steps": [step.model_dump() for step in self.steps]
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlanTracker":
        """Create a PlanTracker from a serialized dictionary."""
        steps_data = data.get("steps", [])
        steps = [PlanStep(**step_data) for step_data in steps_data]
        return cls(steps)

    def to_event_payload(self) -> Dict[str, Any]:
        """Format plan state for sending as an SSE event."""
        return self.to_dict()

    def apply_plan_tool_call(self, tool_call_name: str, tool_call_args: Dict[str, Any]) -> Optional[str]:
        """Check if a tool call matches a plan step and mark it in progress. Returns step ID if matched."""
        # Simple matching: if tool name matches a step title (case insensitive, partial)
        for step in self.steps:
            if (
                step.status == "pending" 
                and tool_call_name.lower() in step.title.lower()
            ):
                step.status = "in_progress"
                return step.id
        return None

    def get_progress(self) -> Dict[str, int]:
        """Get progress counts by status."""
        counts = {"pending": 0, "in_progress": 0, "done": 0, "failed": 0, "skipped": 0}
        for step in self.steps:
            counts[step.status] = counts.get(step.status, 0) + 1
        return counts

    def get_active_step_title(self) -> Optional[str]:
        """Get the title of the currently active step."""
        for step in self.steps:
            if step.status == "in_progress":
                return step.title
        # If no step is in progress, return the first pending step
        for step in self.steps:
            if step.status == "pending":
                return step.title
        return None
