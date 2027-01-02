"""REST endpoints for task output viewer (read-only access to TaskOutputStore)."""
from typing import Dict, Any

from fastapi import APIRouter, HTTPException

from app.core.task_output_store import task_output_store

router = APIRouter(tags=["agent-tasks"])

# Regex for safe ID validation
_SAFE_ID_PATTERN = r"^[a-zA-Z0-9_-]+$"


def _validate_id(id_value: str, name: str, max_len: int = 128) -> str:
    """Validate an ID string is safe and not too long."""
    if not id_value:
        raise HTTPException(status_code=400, detail=f"{name} is required")
    if len(id_value) > max_len:
        raise HTTPException(
            status_code=400, detail=f"{name} must be at most {max_len} characters"
        )
    # Reject control characters
    if any(ord(c) < 32 for c in id_value):
        raise HTTPException(status_code=400, detail=f"{name} contains invalid characters")
    return id_value


@router.get("/agent/sessions/{sid}/tasks")
async def list_session_tasks(sid: str) -> Dict[str, Any]:
    """List all tasks for a session (summary only, no full output)."""
    session_id = _validate_id(sid, "session_id")
    tasks = task_output_store.list_tasks(session_id)
    return {
        "session_id": session_id,
        "tasks": tasks,
        "count": len(tasks),
    }


@router.get("/agent/tasks/{tid}")
async def get_task_detail(tid: str) -> Dict[str, Any]:
    """Get full task details including complete output."""
    task_id = _validate_id(tid, "task_id")
    task = task_output_store.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task
