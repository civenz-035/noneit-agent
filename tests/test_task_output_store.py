"""Comprehensive tests for TaskOutputStore and agent_tasks API endpoints."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.task_output_store import (
    TaskOutputStore,
    task_output_store,
    MAX_TASKS_PER_SESSION,
    MAX_OUTPUT_BYTES,
    TRUNCATION_MARKER,
)
from app.main import app


@pytest.fixture
def fresh_store():
    """Provide a fresh store for each test, clearing state before and after."""
    task_output_store.clear_all()
    yield task_output_store
    task_output_store.clear_all()


class TestTaskOutputStoreLifecycle:
    """Tests for start_task / finish_task lifecycle and field correctness."""

    def test_start_task_creates_running_record(self, fresh_store):
        task = fresh_store.start_task("sess-1", "Read file", "read_file(path='test.txt')")
        assert task["task_id"]
        assert task["session_id"] == "sess-1"
        assert task["title"] == "Read file"
        assert task["command"] == "read_file(path='test.txt')"
        assert task["status"] == "running"
        assert task["exit_code"] is None
        assert task["started_at"]
        assert task["ended_at"] is None
        assert task["output"] == ""

    def test_finish_task_completes_record(self, fresh_store):
        task = fresh_store.start_task("sess-1", "Shell", "ls -la")
        result = fresh_store.finish_task(
            task["task_id"],
            output="file1.txt\nfile2.py",
            status="completed",
            exit_code=0,
        )
        assert result is not None
        assert result["status"] == "completed"
        assert result["exit_code"] == 0
        assert "file1.txt" in result["output"]
        assert result["ended_at"] is not None

    def test_finish_task_marks_failed(self, fresh_store):
        task = fresh_store.start_task("sess-1", "Fail", "exit 1")
        result = fresh_store.finish_task(
            task["task_id"],
            output="Error: something went wrong",
            status="failed",
            exit_code=1,
        )
        assert result["status"] == "failed"
        assert result["exit_code"] == 1

    def test_finish_task_unknown_id_returns_none(self, fresh_store):
        result = fresh_store.finish_task("nonexistent-id", output="x")
        assert result is None

    def test_record_task_convenience_wrapper(self, fresh_store):
        task = fresh_store.record_task(
            session_id="sess-2",
            title="Quick task",
            command="echo hi",
            output="hi\n",
            status="completed",
            exit_code=0,
        )
        assert task["task_id"]
        assert task["status"] == "completed"
        assert task["output"] == "hi\n"


class TestRingBufferEviction:
    """Tests for MAX_TASKS_PER_SESSION eviction behavior."""

    def test_eviction_keeps_newest_50(self, fresh_store):
        session_id = "eviction-test"
        all_task_ids = []
        for i in range(55):
            task = fresh_store.start_task(session_id, f"Task {i}", f"cmd{i}")
            all_task_ids.append(task["task_id"])
            fresh_store.finish_task(task["task_id"], output=f"output{i}")

        # Only last 50 should be accessible
        for i, tid in enumerate(all_task_ids):
            task = fresh_store.get_task(tid)
            if i < 5:
                # First 5 should be evicted
                assert task is None, f"Task {i} should have been evicted"
            else:
                # Last 50 should exist
                assert task is not None, f"Task {i} should exist"
                assert f"Task {i}" in task["title"]

    def test_eviction_removes_from_global_index(self, fresh_store):
        """Ensure evicted task_ids are removed from _by_id to prevent memory leaks."""
        session_id = "leak-test"
        task_ids = []
        for i in range(55):
            task = fresh_store.start_task(session_id, f"T{i}", "")
            task_ids.append(task["task_id"])

        # First 5 task_ids should not exist in the global index
        for i in range(5):
            assert fresh_store.get_task(task_ids[i]) is None


class TestOutputTruncation:
    """Tests for MAX_OUTPUT_BYTES UTF-8-safe truncation."""

    def test_truncation_on_large_output(self, fresh_store):
        """Large outputs are truncated to 200KB."""
        large_output = "x" * (MAX_OUTPUT_BYTES + 5000)
        task = fresh_store.start_task("sess-1", "Big", "cmd")
        result = fresh_store.finish_task(task["task_id"], output=large_output)
        assert result["output_bytes"] <= MAX_OUTPUT_BYTES + len(TRUNCATION_MARKER)
        assert TRUNCATION_MARKER in result["output"]

    def test_utf8_multibyte_truncation_safe(self, fresh_store):
        """Truncation handles Thai (multibyte UTF-8) without decode errors."""
        # Thai characters are 3 bytes each in UTF-8
        thai_text = "ภาษาไทย" * 10000  # ~210KB of Thai text
        task = fresh_store.start_task("sess-1", "Thai", "cmd")
        result = fresh_store.finish_task(task["task_id"], output=thai_text)
        # Should not raise when decoding - just check it's valid UTF-8
        decoded = result["output"].encode("utf-8").decode("utf-8")
        assert isinstance(decoded, str)
        assert len(result["output"]) > 0

    def test_small_output_not_truncated(self, fresh_store):
        """Small outputs are not truncated."""
        small_output = "Hello, world!"
        task = fresh_store.start_task("sess-1", "Small", "cmd")
        result = fresh_store.finish_task(task["task_id"], output=small_output)
        assert result["output"] == small_output
        assert TRUNCATION_MARKER not in result["output"]


class TestSessionIsolation:
    """Tests for task isolation between sessions."""

    def test_tasks_dont_leak_across_sessions(self, fresh_store):
        """Tasks from session-a should not appear in session-b."""
        task_a1 = fresh_store.start_task("session-a", "Task A1", "cmdA1")
        task_a2 = fresh_store.start_task("session-a", "Task A2", "cmdA2")
        task_b1 = fresh_store.start_task("session-b", "Task B1", "cmdB1")

        fresh_store.finish_task(task_a1["task_id"], output="outA1")
        fresh_store.finish_task(task_a2["task_id"], output="outA2")
        fresh_store.finish_task(task_b1["task_id"], output="outB1")

        list_a = fresh_store.list_tasks("session-a")
        list_b = fresh_store.list_tasks("session-b")

        # Session A should only have A tasks
        assert len(list_a) == 2
        titles_a = {t["title"] for t in list_a}
        assert titles_a == {"Task A1", "Task A2"}

        # Session B should only have B tasks
        assert len(list_b) == 1
        assert list_b[0]["title"] == "Task B1"

    def test_clear_session_removes_only_target(self, fresh_store):
        """clear_session should only affect the specified session."""
        fresh_store.start_task("sess-a", "A1", "")
        fresh_store.start_task("sess-b", "B1", "")

        fresh_store.clear_session("sess-a")

        assert len(fresh_store.list_tasks("sess-a")) == 0
        assert len(fresh_store.list_tasks("sess-b")) == 1


class TestListTasks:
    """Tests for list_tasks summary output."""

    def test_list_returns_summary_not_full_output(self, fresh_store):
        """List returns summary dicts without full output."""
        task = fresh_store.start_task("sess-1", "Task", "cmd")
        fresh_store.finish_task(task["task_id"], output="x" * 500 + "\nline2")

        summary_list = fresh_store.list_tasks("sess-1")
        assert len(summary_list) == 1
        summary = summary_list[0]
        assert "output" not in summary or summary.get("output") == ""
        assert summary["output_bytes"] > 0
        assert summary["output_lines"] == 2
        assert summary["output_preview"]  # Has preview

    def test_list_newest_first(self, fresh_store):
        """Tasks are returned newest first."""
        t1 = fresh_store.start_task("sess-1", "First", "")
        t2 = fresh_store.start_task("sess-1", "Second", "")
        t3 = fresh_store.start_task("sess-1", "Third", "")

        fresh_store.finish_task(t1["task_id"], output="1")
        fresh_store.finish_task(t2["task_id"], output="2")
        fresh_store.finish_task(t3["task_id"], output="3")

        tasks = fresh_store.list_tasks("sess-1")
        assert tasks[0]["title"] == "Third"
        assert tasks[1]["title"] == "Second"
        assert tasks[2]["title"] == "First"


class TestGetTask:
    """Tests for get_task with full output."""

    def test_get_task_returns_full_output(self, fresh_store):
        """get_task should include the complete output."""
        task = fresh_store.start_task("sess-1", "Full", "cmd")
        fresh_store.finish_task(task["task_id"], output="Full output content here")

        result = fresh_store.get_task(task["task_id"])
        assert result is not None
        assert result["output"] == "Full output content here"
        assert result["output_bytes"] > 0


class TestAPIEndpoints:
    """Tests for FastAPI REST endpoints via TestClient."""

    @pytest.fixture
    def client(self, fresh_store):
        """Provide TestClient with fresh store cleared before each test."""
        return TestClient(app)

    def test_list_session_tasks_endpoint(self, client, fresh_store):
        """GET /api/agent/sessions/{sid}/tasks returns task list."""
        task = fresh_store.start_task("sess-api-1", "API Task", "cmd")
        fresh_store.finish_task(task["task_id"], output="done")

        resp = client.get("/api/agent/sessions/sess-api-1/tasks")
        assert resp.status_code == 200
        data = resp.json()
        assert data["session_id"] == "sess-api-1"
        assert data["count"] == 1
        assert len(data["tasks"]) == 1
        assert data["tasks"][0]["title"] == "API Task"

    def test_get_task_detail_endpoint(self, client, fresh_store):
        """GET /api/agent/tasks/{tid} returns full task details."""
        task = fresh_store.start_task("sess-2", "Detail", "cmd")
        fresh_store.finish_task(task["task_id"], output="full output")

        resp = client.get(f"/api/agent/tasks/{task['task_id']}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["task_id"] == task["task_id"]
        assert data["output"] == "full output"

    def test_get_task_not_found_404(self, client):
        """GET /api/agent/tasks/{tid} returns 404 for unknown ID."""
        resp = client.get("/api/agent/tasks/nonexistent-task-id")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    def test_list_empty_session(self, client):
        """GET /api/agent/sessions/{sid}/tasks returns empty list for new session."""
        resp = client.get("/api/agent/sessions/new-session/tasks")
        assert resp.status_code == 200
        data = resp.json()
        assert data["count"] == 0
        assert data["tasks"] == []

    def test_invalid_session_id_rejected(self, client):
        """Invalid session IDs are rejected with 400."""
        # Too long
        resp = client.get(f"/api/agent/sessions/{'x' * 200}/tasks")
        assert resp.status_code == 400

    def test_invalid_task_id_rejected(self, client):
        """Invalid task IDs are rejected with 400."""
        resp = client.get("/api/agent/tasks/" + "x" * 200)
        assert resp.status_code == 400


class TestSSEEventPayload:
    """Tests for task_output_update SSE event structure."""

    def test_sse_summary_structure(self, fresh_store):
        """Verify SSE summary has correct keys without full output."""
        task = fresh_store.start_task("sse-test", "SSE Task", "cmd")
        result = fresh_store.finish_task(task["task_id"], output="output content")

        # Simulate SSE payload generation (what _record_task_event returns)
        # The SSE event should have these summary keys
        from app.core.shared_turn import _record_task_event

        # Simulate tool_end event
        payload = {
            "tool_call_id": task["task_id"],
            "name": "SSE Task",
            "output": "output content",
            "is_error": False,
        }
        summary = _record_task_event("sse-test", "tool_end", payload)

        assert summary is not None
        assert summary["task_id"] == task["task_id"]
        assert summary["session_id"] == "sse-test"
        assert summary["status"] == "completed"
        assert summary["output_bytes"] > 0
        assert summary["output_lines"] >= 1
        # Critical: full output is NOT in SSE payload (avoid bloat)
        assert "output" not in summary

    def test_sse_start_event_structure(self, fresh_store):
        """Verify tool_start SSE event structure."""
        from app.core.shared_turn import _record_task_event

        fresh_store.clear_all()
        payload = {
            "tool_call_id": "test-call-id",
            "name": "Start Tool",
            "arguments": '{"arg": "value"}',
        }
        summary = _record_task_event("sse-start-test", "tool_start", payload)

        assert summary is not None
        assert summary["status"] == "running"
        assert summary["title"] == "Start Tool"
        assert summary["started_at"] is not None
        assert summary["ended_at"] is None
        assert summary["output_bytes"] == 0
