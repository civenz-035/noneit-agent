"""In-memory ring-buffer store for task outputs (tool/shell command execution results).

Thread-safe singleton designed for:
- Recording tool/command execution starts and completions.
- Providing read-only REST endpoints for the task viewer.
- Emitting lightweight SSE updates without full output bloat.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import uuid4

# Limits
MAX_TASKS_PER_SESSION = 50
MAX_OUTPUT_BYTES = 200 * 1024  # 200 KB per task
TRUNCATION_MARKER = "\n...[truncated to 200KB]"


@dataclass
class TaskRecord:
    """Represents a single tool/command execution record."""

    task_id: str
    session_id: str
    title: str
    command: str = ""
    status: str = "running"  # "running" | "completed" | "failed"
    exit_code: Optional[int] = None
    output: str = ""
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    ended_at: Optional[str] = None

    def to_dict(self, include_output: bool = True) -> Dict[str, any]:
        """Serialize to dict, optionally including full output."""
        result = {
            "task_id": self.task_id,
            "session_id": self.session_id,
            "title": self.title,
            "command": self.command,
            "status": self.status,
            "exit_code": self.exit_code,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }
        if include_output:
            result["output"] = self.output
            result["output_bytes"] = len(self.output.encode("utf-8"))
            result["output_lines"] = self.output.count("\n") + (1 if self.output else 0)
        return result

    def to_summary(self) -> Dict[str, any]:
        """Return summary dict without full output (for list/SSE)."""
        result = self.to_dict(include_output=False)
        output_bytes = len(self.output.encode("utf-8"))
        result["output_bytes"] = output_bytes
        result["output_lines"] = self.output.count("\n") + (1 if self.output else 0)
        # Preview: last 300 chars of output
        if self.output:
            result["output_preview"] = self.output[-300:]
        else:
            result["output_preview"] = ""
        return result


def _truncate_output(output: str) -> str:
    """Truncate output to MAX_OUTPUT_BYTES on UTF-8 boundaries."""
    if not output:
        return ""
    encoded = output.encode("utf-8")
    if len(encoded) <= MAX_OUTPUT_BYTES:
        return output
    # Truncate to fit within limit including marker
    target_len = MAX_OUTPUT_BYTES - len(TRUNCATION_MARKER.encode("utf-8"))
    # Decode back, handling potential split multi-byte chars
    truncated = encoded[:target_len].decode("utf-8", errors="ignore")
    return truncated + TRUNCATION_MARKER


class TaskOutputStore:
    """Thread-safe in-memory ring-buffer store for task outputs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # session_id -> ordered list of TaskRecord (oldest first)
        self._by_session: Dict[str, List[TaskRecord]] = {}
        # task_id -> TaskRecord (global index for fast lookup)
        self._by_id: Dict[str, TaskRecord] = {}

    def start_task(
        self, session_id: str, title: str, command: str = ""
    ) -> Dict[str, any]:
        """Record a new task starting. Returns the task dict."""
        task_id = uuid4().hex
        record = TaskRecord(
            task_id=task_id,
            session_id=session_id,
            title=title,
            command=command,
            status="running",
        )
        with self._lock:
            # Initialize session list if needed
            if session_id not in self._by_session:
                self._by_session[session_id] = []
            tasks = self._by_session[session_id]
            # Evict oldest if at limit
            while len(tasks) >= MAX_TASKS_PER_SESSION:
                oldest = tasks.pop(0)
                self._by_id.pop(oldest.task_id, None)
            # Add new task
            tasks.append(record)
            self._by_id[task_id] = record
        return record.to_dict()

    def finish_task(
        self,
        task_id: str,
        output: str = "",
        status: str = "completed",
        exit_code: Optional[int] = 0,
    ) -> Optional[Dict[str, any]]:
        """Mark a running task as finished. Returns updated task dict or None."""
        with self._lock:
            record = self._by_id.get(task_id)
            if record is None:
                return None
            record.output = _truncate_output(output)
            record.status = status
            record.exit_code = exit_code
            record.ended_at = datetime.now(timezone.utc).isoformat()
        return record.to_dict()

    def record_task(
        self,
        session_id: str,
        title: str,
        command: str = "",
        output: str = "",
        status: str = "completed",
        exit_code: Optional[int] = 0,
    ) -> Dict[str, any]:
        """Convenience: record a task that only reports after completion."""
        task = self.start_task(session_id, title, command)
        result = self.finish_task(task["task_id"], output, status, exit_code)
        return result or task

    def list_tasks(self, session_id: str) -> List[Dict[str, any]]:
        """Return summary dicts for all tasks in a session, newest first."""
        with self._lock:
            tasks = self._by_session.get(session_id, [])
            # Return newest-first
            return [t.to_summary() for t in reversed(tasks)]

    def get_task(self, task_id: str) -> Optional[Dict[str, any]]:
        """Return full task dict by ID, or None if not found."""
        with self._lock:
            record = self._by_id.get(task_id)
            if record is None:
                return None
            return record.to_dict(include_output=True)

    def clear_session(self, session_id: str) -> None:
        """Remove all tasks for a session (useful for tests & resets)."""
        with self._lock:
            tasks = self._by_session.pop(session_id, [])
            for task in tasks:
                self._by_id.pop(task.task_id, None)

    def clear_all(self) -> None:
        """Remove all tasks (useful for tests)."""
        with self._lock:
            self._by_session.clear()
            self._by_id.clear()


# Module-level singleton
task_output_store = TaskOutputStore()
