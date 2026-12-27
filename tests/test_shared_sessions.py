"""Tests for the Shared API: event broker, coordinator locking, SSE replay, approvals."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.event_broker import SessionEventBroker, get_event_broker
from app.core.session_coordinator import get_session_coordinator, TurnOutcome
from app.main import app
from app.providers.base import (
    BaseProvider,
    ProviderMessage,
    ProviderResponse,
    ToolCall,
)


class ScriptedSharedProvider(BaseProvider):
    """Fake model provider configurable per test via class attributes."""

    default_model = "shared-test-model"
    responses: List[ProviderResponse] = []
    delay: float = 0.0
    deltas: List[str] = ["Hel", "lo"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "ScriptedSharedProvider":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def _pop(self) -> ProviderResponse:
        if ScriptedSharedProvider.responses:
            return ScriptedSharedProvider.responses.pop(0)
        return ProviderResponse(
            message=ProviderMessage(role="assistant", content="Hello"),
            model=self.default_model,
        )

    async def complete(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> ProviderResponse:
        if ScriptedSharedProvider.delay:
            await asyncio.sleep(ScriptedSharedProvider.delay)
        return self._pop()

    async def complete_stream(
        self,
        messages,
        tools=None,
        model=None,
        temperature=0.7,
        max_tokens=4096,
        on_delta=None,
        **kwargs,
    ):
        if ScriptedSharedProvider.delay:
            await asyncio.sleep(ScriptedSharedProvider.delay)
        response = self._pop()
        if on_delta is not None and response.message.content and not response.message.tool_calls:
            for piece in ScriptedSharedProvider.deltas:
                await on_delta(piece)
        return response


@pytest.fixture()
def shared_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("APPROVALS_DB_PATH", str(tmp_path / "approvals.db"))
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("PROMPTS_DIR", str(tmp_path / "prompts"))
    monkeypatch.setenv("COMMANDS_DIR", str(tmp_path / "commands"))
    monkeypatch.setenv("COST_LEDGER_DB_PATH", str(tmp_path / "costs.db"))
    monkeypatch.setenv("TOOLS_DB_PATH", str(tmp_path / "tools.db"))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setattr(
        "app.api.routes.agent.BedrockMantleProvider", ScriptedSharedProvider
    )
    ScriptedSharedProvider.responses = []
    ScriptedSharedProvider.delay = 0.0
    get_settings.cache_clear()
    broker = get_event_broker()
    broker.reset()
    coordinator = get_session_coordinator()
    coordinator.reset()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture()
def client(shared_env):
    with TestClient(app) as test_client:
        yield test_client


def _wait_for_turn(client: TestClient, session_id: str, timeout: float = 5.0) -> Dict[str, Any]:
    deadline = time.time() + timeout
    last: Dict[str, Any] = {}
    while time.time() < deadline:
        last = client.get(f"/api/shared/sessions/{session_id}").json()
        if last.get("active_turn") is None:
            return last
        time.sleep(0.03)
    raise AssertionError(f"turn did not finish: {last}")


def _events(client: TestClient, session_id: str, after: int = 0) -> List[Dict[str, Any]]:
    response = client.get(
        f"/api/shared/sessions/{session_id}/events?after={after}&follow=false"
    )
    assert response.status_code == 200
    events: List[Dict[str, Any]] = []
    for frame in response.text.split("\n\n"):
        data_lines = [
            line[len("data: ") :] for line in frame.splitlines() if line.startswith("data: ")
        ]
        if not data_lines:
            continue
        payload = json.loads("\n".join(data_lines))
        if isinstance(payload, dict) and "event" in payload and "event_id" in payload:
            events.append(payload)
    return events


def _global_events(
    client: TestClient, after: Optional[int] = None
) -> List[tuple]:
    params: Dict[str, Any] = {"follow": "false"}
    if after is not None:
        params["after"] = str(after)
    response = client.get("/api/shared/events", params=params)
    assert response.status_code == 200
    items: List[tuple] = []
    for frame in response.text.split("\n\n"):
        name = ""
        data_lines = []
        for line in frame.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: ") :])
        if not data_lines:
            continue
        try:
            payload = json.loads("\n".join(data_lines))
        except json.JSONDecodeError:
            continue
        if name == "end":
            continue
        items.append((name or payload.get("event", ""), payload))
    return items


def test_global_event_stream_tracks_sessions_turns_resume_and_resync(client):
    session_id = "par-global"
    assert (
        client.post("/api/shared/sessions", json={"session_id": session_id}).status_code
        == 201
    )
    assert (
        client.patch(
            f"/api/shared/sessions/{session_id}", json={"title": "Live title"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/shared/sessions/{session_id}/messages",
            json={"prompt": "Hi", "client_id": "cli-g", "message_id": "g-1"},
        ).status_code
        == 202
    )
    _wait_for_turn(client, session_id)

    items = _global_events(client, after=0)
    names = [name for name, _payload in items]
    assert "session_created" in names
    assert "session_updated" in names
    assert names.count("user_message") == 1
    assert names.count("turn_started") == 1
    assert names.count("turn_complete") == 1
    assert "token" not in names
    cursors = [payload["cursor"] for _name, payload in items]
    assert cursors == sorted(cursors)
    assert len(set(cursors)) == len(cursors)
    assert all(payload["session_id"] == session_id for _name, payload in items)
    assert all(name != "end" for name, _payload in items)

    first_cursor = cursors[0]
    resumed = _global_events(client, after=first_cursor)
    assert resumed
    assert all(payload["cursor"] > first_cursor for _name, payload in resumed)
    assert any(name == "turn_complete" for name, _payload in resumed)

    stale = _global_events(client, after=999999)
    assert stale[0][0] == "resync"
    assert stale[0][1]["reason"] == "cursor_expired"


def test_shared_approvals_endpoint_lists_pending(client):
    response = client.get("/api/shared/approvals")
    assert response.status_code == 200
    assert response.json() == {"approvals": []}


def test_legacy_run_rejected_while_shared_turn_is_active(client):
    ScriptedSharedProvider.delay = 0.35
    session_id = "par-legacy-guard"
    started = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "shared", "client_id": "cli-1"},
    )
    assert started.status_code == 202
    legacy = client.post(
        "/api/agent/run", json={"prompt": "legacy", "session_id": session_id}
    )
    assert legacy.status_code == 409
    _wait_for_turn(client, session_id)
    ScriptedSharedProvider.delay = 0.0


def test_broker_fanout_replay_and_reset_after_seq_rollback():
    broker = SessionEventBroker(buffer_size=3)
    first = broker.publish("s1", "user_message", {"content": "hi"})
    broker.publish("s1", "token", {"text": "a"})
    sub_a = broker.subscribe("s1", 0)
    sub_b = broker.subscribe("s1", after_id=first.event_id)
    assert [e.event_id for e in sub_a.drain_replay()] == [1, 2]
    assert [e.event_id for e in sub_b.drain_replay()] == [2]

    third = broker.publish("s1", "token", {"text": "b"})

    async def collect():
        return await asyncio.wait_for(sub_a.next_event(timeout=1), timeout=1)

    live = asyncio.run(collect())
    assert live.event_id == third.event_id == 3

    for idx in range(4):
        broker.publish("s1", "token", {"text": str(idx)})
    assert [e.event_id for e in broker.history("s1", 0)] == [5, 6, 7]
    # Stale Last-Event-ID from before a server restart must not hide new events.
    async def stale_replay():
        fresh = broker.subscribe("s1", after_id=999)
        return [e.event_id for e in fresh.drain_replay()]

    assert asyncio.run(stale_replay()) == [5, 6, 7]


def test_shared_status_and_session_create_list_delete(client):
    status = client.get("/api/shared/status")
    assert status.status_code == 200
    assert status.json()["status"] == "ok"

    created = client.post("/api/shared/sessions", json={"session_id": "par-test"})
    assert created.status_code == 201
    assert created.json()["session_id"] == "par-test"
    assert created.json()["exists"] is True

    listed = client.get("/api/shared/sessions").json()
    assert any(item["session_id"] == "par-test" for item in listed["sessions"])

    deleted = client.delete("/api/shared/sessions/par-test").json()
    assert deleted["deleted"] is True
    assert client.get("/api/shared/sessions/par-test").json()["exists"] is False

    bad = client.post("/api/shared/sessions", json={"session_id": "../bad id"})
    assert bad.status_code == 400


def test_shared_session_rename_persists_and_reports_storage_path(client):
    status = client.get("/api/shared/status").json()
    assert status["sessions_db"].endswith("sessions.db")

    session_id = "par-rename"
    assert (
        client.post("/api/shared/sessions", json={"session_id": session_id}).status_code
        == 201
    )

    renamed = client.patch(
        f"/api/shared/sessions/{session_id}", json={"title": "  Lightsail setup  "}
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Lightsail setup"
    assert renamed.json()["custom_title"] == "Lightsail setup"

    listed = client.get("/api/shared/sessions").json()
    item = next(row for row in listed["sessions"] if row["session_id"] == session_id)
    assert item["title"] == "Lightsail setup"
    assert item["custom_title"] == "Lightsail setup"

    too_long = client.patch(
        f"/api/shared/sessions/{session_id}", json={"title": "x" * 121}
    )
    assert too_long.status_code == 400

    cleared = client.patch(f"/api/shared/sessions/{session_id}", json={"title": ""})
    assert cleared.status_code == 200
    assert cleared.json()["custom_title"] == ""
    assert cleared.json()["title"] == session_id

    assert (
        client.delete(f"/api/shared/sessions/{session_id}").json()["deleted"] is True
    )


def test_shared_message_streams_events_persists_history_and_replays(client):
    session_id = "par-stream"
    response = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "Hi", "client_id": "cli-1", "message_id": "m-1"},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["turn_id"].startswith("turn_")
    assert body["run_id"].startswith("run_")

    state = _wait_for_turn(client, session_id)
    assert len(state["messages"]) == 2
    assert state["messages"][0]["role"] == "user"
    assert state["messages"][1]["role"] == "assistant"
    assert state["messages"][1]["content"] == "Hello"

    events = _events(client, session_id)
    names = [item["event"] for item in events]
    assert names[:3] == ["user_message", "turn_started", "token"]
    assert names[-1] == "turn_complete"
    assert [item["event_id"] for item in events] == sorted(
        item["event_id"] for item in events
    )
    tokens = "".join(item["data"]["text"] for item in events if item["event"] == "token")
    assert tokens == "Hello"
    assert events[-1]["data"]["answer"] == "Hello"

    # Idempotent retry with same message_id does not start a second turn.
    retry = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "Hi", "client_id": "cli-1", "message_id": "m-1"},
    )
    assert retry.status_code == 202
    assert retry.json()["deduplicated"] is True
    assert retry.json()["turn_id"] == body["turn_id"]

    # Replay from Last-Event-ID returns only newer events.
    user_event_id = events[0]["event_id"]
    replay = client.get(
        f"/api/shared/sessions/{session_id}/events?follow=false",
        headers={"Last-Event-ID": str(user_event_id)},
    )
    assert replay.status_code == 200
    assert f"id: {user_event_id}\n" not in replay.text
    assert "event: turn_complete" in replay.text

    # Session id in path rejects malformed ids.
    bad = client.post("/api/shared/sessions/bad id/messages", json={"prompt": "x"})
    assert bad.status_code == 400


def test_shared_session_rejects_concurrent_turns_with_409(client):
    ScriptedSharedProvider.delay = 0.35
    session_id = "par-busy"
    first = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "first", "client_id": "cli-a"},
    )
    assert first.status_code == 202

    second = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "second", "client_id": "cli-b"},
    )
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["code"] == "session_busy"
    assert detail["active_turn"]["run_id"] == first.json()["run_id"]
    assert detail["active_turn"]["source"] == "shared"

    _wait_for_turn(client, session_id)
    state = client.get(f"/api/shared/sessions/{session_id}").json()
    assert len(state["messages"]) == 2
    assert state["messages"][0]["content"] == "first"

    # Lock is released after completion; a new turn is accepted.
    ScriptedSharedProvider.delay = 0.0
    third = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "third", "client_id": "cli-b"},
    )
    assert third.status_code == 202
    _wait_for_turn(client, session_id)


def test_shared_session_cancel_and_recovery(client):
    ScriptedSharedProvider.delay = 2.0
    session_id = "par-cancel"
    sent = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "slow", "client_id": "cli-c"},
    )
    assert sent.status_code == 202
    time.sleep(0.08)

    state = client.get(f"/api/shared/sessions/{session_id}").json()
    assert state["active_turn"] is not None
    assert state["active_turn"]["start_event_id"] == 1

    cancelled = client.post(f"/api/shared/sessions/{session_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["cancelled"] is True

    final = _wait_for_turn(client, session_id, timeout=3.0)
    assert final["active_turn"] is None
    events = _events(client, session_id)
    assert events[-1]["event"] == "turn_cancelled"
    assert client.post(f"/api/shared/sessions/{session_id}/cancel").json()["cancelled"] is False

    # Cancelled turn persisted nothing, and the session accepts a new turn.
    assert final["messages"] == []
    ScriptedSharedProvider.delay = 0.0
    again = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "again", "client_id": "cli-c"},
    )
    assert again.status_code == 202
    _wait_for_turn(client, session_id)


def test_shared_approval_flow_and_reject(client):
    ScriptedSharedProvider.responses = [
        ProviderResponse(
            message=ProviderMessage(
                role="assistant",
                content=None,
                tool_calls=[
                    ToolCall(
                        id="call_write",
                        name="write_file",
                        arguments={"path": "x.txt", "content": "hi"},
                    )
                ],
            ),
            model=ScriptedSharedProvider.default_model,
        ),
        ProviderResponse(
            message=ProviderMessage(role="assistant", content="Acknowledged"),
            model=ScriptedSharedProvider.default_model,
        ),
    ]
    session_id = "par-approval"
    sent = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "write x", "client_id": "cli-d"},
    )
    assert sent.status_code == 202
    state = _wait_for_turn(client, session_id)
    events = _events(client, session_id)
    assert any(item["event"] == "approval_required" for item in events)
    assert events[-1]["event"] == "turn_complete"
    assert events[-1]["data"]["stop_reason"] == "awaiting_approval"
    pending = state["pending_approvals"]
    assert len(pending) == 1
    approval_run_id = pending[0]["run_id"]
    # One card per pause: the agent's raw ``awaiting_approval`` event is not
    # translated into a second ``approval_required``.
    paused = [
        item
        for item in events
        if item["event"] == "approval_required"
        and item["data"].get("run_id") == approval_run_id
    ]
    assert len(paused) == 1

    # Session lock is released while waiting for approval.
    busy = client.post(
        f"/api/shared/sessions/{session_id}/messages",
        json={"prompt": "concurrent"},
    )
    assert busy.status_code == 202
    _wait_for_turn(client, session_id)
    # Cleanup messages from that extra turn before checking approval continuation.
    before_count = len(client.get(f"/api/shared/sessions/{session_id}").json()["messages"])

    rejected = client.post(
        f"/api/shared/sessions/{session_id}/approvals/{approval_run_id}",
        json={"approved": False, "reason": "no thanks", "client_id": "cli-d"},
    )
    assert rejected.status_code == 202
    _wait_for_turn(client, session_id)
    after_state = client.get(f"/api/shared/sessions/{session_id}").json()
    assert len(after_state["messages"]) > before_count
    assert after_state["messages"][-1]["role"] == "assistant"
    assert after_state["pending_approvals"] == []
    all_events = _events(client, session_id)
    assert any(item["event"] == "approval_resolved" for item in all_events)
    assert any(
        item["event"] == "approval_resolved" and item["data"].get("approved") is False
        for item in all_events
    )
    resolved = [
        item
        for item in all_events
        if item["event"] == "approval_resolved"
        and item["data"].get("approval_run_id") == approval_run_id
    ]
    assert len(resolved) == 1
    assert all_events[-1]["event"] == "turn_complete"


def test_shared_turn_runner_returns_error_outcome_on_bad_approval():
    async def runner(turn):
        return TurnOutcome("turn_error", {"detail": "boom"})

    async def scenario():
        coordinator = get_session_coordinator()
        coordinator.reset()
        broker = get_event_broker()
        broker.reset()
        turn = await coordinator.start_turn(
            session_id="unit-err", source="shared", runner=runner
        )
        await coordinator.wait("unit-err", timeout=1.0)
        return turn, broker.history("unit-err", 0)

    turn, events = asyncio.run(scenario())
    assert events[-1].event == "turn_error"
    assert events[-1].data["detail"] == "boom"
    assert events[-1].data["run_id"] == turn.run_id
    get_session_coordinator().reset()
    get_event_broker().reset()


def test_shared_options_lists_modes_and_workers_with_auto(client):
    response = client.get("/api/shared/options")
    assert response.status_code == 200
    data = response.json()
    mode_ids = [row["id"] for row in data["modes"]]
    assert mode_ids == ["plan", "brief", "guided", "auto"]
    assert all(row["label"] and row["description"] for row in data["modes"])
    assert data["default_mode"] in mode_ids
    worker_ids = [row["id"] for row in data["workers"]]
    assert worker_ids[0] == "auto"
    assert "general" in worker_ids
    assert len(worker_ids) == len(set(worker_ids))
    assert all(row["label"] for row in data["workers"])


def test_shared_sse_routes_registered_after_module_split(client):
    global_resp = client.get("/api/shared/events?follow=false")
    assert global_resp.status_code == 200
    assert global_resp.headers["content-type"].startswith("text/event-stream")
    assert "event: end" in global_resp.text

    session_resp = client.get("/api/shared/sessions/split-check/events?follow=false")
    assert session_resp.status_code == 200
    assert session_resp.headers["content-type"].startswith("text/event-stream")
    assert "event: end" in session_resp.text


def test_shared_route_modules_stay_within_line_budget():
    root = Path(__file__).resolve().parent.parent
    for rel in (
        "app/api/routes/shared_sessions.py",
        "app/api/routes/shared_events.py",
    ):
        line_count = len((root / rel).read_text(encoding="utf-8").splitlines())
        assert line_count < 600, f"{rel} has {line_count} lines (hard cap 600)"
