"""Run-step ceilings and stuck-loop guards for the agent runtime."""
import json
from typing import Any, List, Optional, Sequence, Tuple

from app.providers.base import ToolCall

# The step ceiling is a last-resort safety net; productive runs can go long.
DEFAULT_MAX_STEPS = 100
MAX_STEPS_LIMIT = 500
# Stop runs that are clearly stuck rather than still making progress.
MAX_CONSECUTIVE_ERROR_STEPS = 5
MAX_REPEATED_TOOL_STEPS = 4


def is_failed_tool_result(record: Any) -> bool:
    """True for raised/denied tool calls and tools that answered with an Error string."""
    if getattr(record, "is_error", False):
        return True
    text = str(getattr(record, "output", "") or "").lstrip().lower()
    return text.startswith("error:") or text.startswith("error executing")


def _batch_signature(tool_calls: Sequence[ToolCall]) -> Tuple[str, ...]:
    """Stable identity of a step's tool batch: names plus arguments."""
    return tuple(
        sorted(
            json.dumps(
                [call.name, call.arguments],
                sort_keys=True,
                default=str,
                ensure_ascii=False,
            )
            for call in tool_calls
        )
    )


class RunGuard:
    """Stop a run that keeps failing or repeating the same tool call.

    Smooth steps are never limited here; only error streaks and identical
    repeated tool batches trigger a stop.
    """

    def __init__(
        self,
        max_consecutive_error_steps: int = MAX_CONSECUTIVE_ERROR_STEPS,
        max_repeated_tool_steps: int = MAX_REPEATED_TOOL_STEPS,
    ) -> None:
        self.max_consecutive_error_steps = max(1, int(max_consecutive_error_steps))
        self.max_repeated_tool_steps = max(1, int(max_repeated_tool_steps))
        self._error_streak = 0
        self._last_signature: Optional[Tuple[str, ...]] = None
        self._repeat_count = 0

    def observe(
        self, tool_calls: List[ToolCall], all_failed: bool
    ) -> Optional[Tuple[str, str]]:
        """Record one executed tool step; return (stop_reason, message) when stuck."""
        self._error_streak = self._error_streak + 1 if all_failed else 0

        signature = _batch_signature(tool_calls)
        if signature and signature == self._last_signature:
            self._repeat_count += 1
        else:
            self._last_signature = signature
            self._repeat_count = 1 if signature else 0

        if self._error_streak >= self.max_consecutive_error_steps:
            return (
                "repeated_errors",
                f"Stopped: {self._error_streak} consecutive steps failed with tool errors. "
                "Check the failing tool or environment, then try again.",
            )
        if self._repeat_count >= self.max_repeated_tool_steps:
            names = ", ".join(call.name for call in tool_calls)
            return (
                "stuck_loop",
                f"Stopped: the same tool call ({names}) repeated {self._repeat_count} "
                "times with identical arguments. Change the approach, then try again.",
            )
        return None
