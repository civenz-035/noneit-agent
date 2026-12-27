"""Tests for the scheduler: cron math, job store, runner idempotency and API."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, List

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.scheduler.cron import CronError, CronExpression, next_run_iso
from app.scheduler.models import JobCreate
from app.scheduler.runner import SchedulerRunner
from app.scheduler.store import SQLiteJobStore


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def test_cron_matches_and_next_after():
    every_minute = CronExpression("* * * * *")
    start = utc(2026, 1, 1, 12, 0, 0)
    assert every_minute.next_after(start) == utc(2026, 1, 1, 12, 1)

    daily_eight = CronExpression("0 8 * * *")
    assert daily_eight.next_after(utc(2026, 1, 1, 9, 0)) == utc(2026, 1, 2, 8, 0)
    assert daily_eight.next_after(utc(2026, 1, 1, 7, 59)) == utc(2026, 1, 1, 8, 0)

    quarter = CronExpression("*/15 * * * *")
    assert quarter.next_after(utc(2026, 1, 1, 12, 7)) == utc(2026, 1, 1, 12, 15)

    monthly = CronExpression("30 6 1 * *")
    assert monthly.next_after(utc(2026, 1, 15, 0, 0)) == utc(2026, 2, 1, 6, 30)

    mondays = CronExpression("0 9 * * 1")
    assert mondays.next_after(utc(2026, 1, 1, 0, 0)) == utc(2026, 1, 5, 9, 0)


def test_cron_rejects_invalid_expressions():
    for text in ("* * * *", "* * * * * *", "60 * * * *", "5-1 * * * *", "x * * * *"):
        with pytest.raises(CronError):
            CronExpression(text)


def test_next_run_honours_utc_offset():
    # 08:00 in UTC+7 is 01:00 UTC.
    after = utc(2025, 12, 31, 20, 0)
    assert (
        next_run_iso("0 8 * * *", None, after=after, tz_offset_hours=7)
        == "2026-01-01T01:00:00+00:00"
    )
    interval = next_run_iso(None, 120, after=after)
    assert interval == "2025-12-31T20:02:00+00:00"


def test_job_store_crud_and_idempotent_slots(tmp_path):
    store = SQLiteJobStore(db_path=tmp_path / "scheduler.db")
    job = store.add(
        JobCreate(name="Morning brief", prompt="Summarise the day", cron="0 8 * * *"),
        next_run_at="2026-01-01T01:00:00+00:00",
    )
    assert job.id and job.enabled is True
    assert store.get(job.id).name == "Morning brief"

    updated = store.update(job.id, {"enabled": False, "name": "Brief"}, next_run_at=None)
    assert updated.enabled is False
    assert [item.id for item in store.list_jobs(enabled_only=True)] == []

    assert store.claim_slot(job.id, "slot-1") is True
    assert store.claim_slot(job.id, "slot-1") is False
    store.finish_run(job.id, "slot-1", status="final_answer", answer="done")
    runs = store.recent_runs(job.id)
    assert runs[0]["status"] == "final_answer"
    assert runs[0]["answer"] == "done"

    assert store.delete(job.id) is True
    assert store.get(job.id) is None


class FakeAgent:
    def __init__(self, stop_reason: str = "final_answer", answer: str = "all good"):
        self.stop_reason = stop_reason
        self.answer = answer
        self.calls = 0

    async def run(self, user_input: str):
        self.calls += 1
        return SimpleNamespace(
            answer=self.answer,
            stop_reason=self.stop_reason,
            trace_id="trace-1",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            model="test-model",
        )


class FakeChannel:
    def __init__(self):
        self.sent: List[Any] = []

    async def send_message(self, message):
        self.sent.append(message)
        return {"ok": True}


class FakeChannels:
    def __init__(self, adapter):
        self.adapter = adapter

    def get(self, name: str):
        return self.adapter if name == "whatsapp" else None


def make_runner(tmp_path, agent, channels=None):
    store = SQLiteJobStore(db_path=tmp_path / "scheduler.db")
    runner = SchedulerRunner(store=store, channels=channels or FakeChannels(None))

    async def factory(job):
        return agent, None

    runner.agent_factory = factory
    return store, runner


def test_runner_runs_each_slot_once_and_delivers(tmp_path):
    channel = FakeChannel()
    agent = FakeAgent()
    store, runner = make_runner(tmp_path, agent, FakeChannels(channel))
    job = store.add(
        JobCreate(
            name="daily",
            prompt="report",
            interval_seconds=3600,
            channel="whatsapp",
            recipient="123@s.whatsapp.net",
        ),
        next_run_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
    )

    results = asyncio.run(runner.run_due())
    assert results[0]["status"] == "final_answer"
    assert agent.calls == 1
    assert channel.sent and channel.sent[0].chat_id == "123@s.whatsapp.net"

    refreshed = store.get(job.id)
    assert refreshed.last_status == "final_answer"
    assert refreshed.next_run_at is not None
    # Slot already consumed: a second due pass finds nothing to do.
    assert asyncio.run(runner.run_due()) == []

    # Replaying the same slot explicitly is refused.
    duplicate = asyncio.run(runner.run_job(refreshed, slot=job.next_run_at))
    assert duplicate["status"] == "duplicate"
    assert agent.calls == 1


def test_scheduler_turn_goes_through_coordinator_and_event_broker(tmp_path):
    from app.core.event_broker import get_event_broker
    from app.core.session_coordinator import get_session_coordinator

    broker = get_event_broker()
    broker.reset()
    get_session_coordinator().reset()
    agent = FakeAgent(answer="scheduled report")
    store, runner = make_runner(tmp_path, agent)
    job = store.add(
        JobCreate(
            name="live",
            prompt="report",
            interval_seconds=3600,
            session_id="sched-live",
        ),
        next_run_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
    )

    results = asyncio.run(runner.run_due())
    assert results[0]["status"] == "final_answer"
    global_events = broker.global_history(0)
    names = [event.event for event in global_events if event.session_id == "sched-live"]
    assert names[:2] == ["user_message", "turn_started"]
    assert names[-1] == "turn_complete"
    assert all(event.session_id == "sched-live" for event in global_events)
    assert any(
        event.event == "turn_complete"
        and event.data.get("answer") == "scheduled report"
        for event in global_events
    )


def test_scheduler_skips_slot_when_session_has_active_turn(tmp_path):
    from app.core.session_coordinator import get_session_coordinator, TurnOutcome

    coordinator = get_session_coordinator()
    coordinator.reset()

    async def scenario():
        gate = asyncio.Event()

        async def slow_runner(turn):
            await gate.wait()
            return TurnOutcome("turn_complete", {"stop_reason": "final_answer"})

        first = await coordinator.start_turn(
            session_id="sched-busy",
            source="scheduler",
            runner=slow_runner,
        )
        agent = FakeAgent(answer="should not run")
        store, runner = make_runner(tmp_path, agent)
        job = store.add(
            JobCreate(
                name="busy",
                prompt="report",
                interval_seconds=3600,
                session_id="sched-busy",
            ),
            next_run_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        )
        result = await runner.run_job(job, slot="slot-busy")
        assert result["status"] == "session_busy"
        assert agent.calls == 0
        gate.set()
        await asyncio.shield(first.task)

    asyncio.run(scenario())


def test_runner_records_errors(tmp_path):
    store = SQLiteJobStore(db_path=tmp_path / "scheduler.db")
    runner = SchedulerRunner(store=store, channels=FakeChannels(None))

    async def factory(job):
        raise RuntimeError("provider exploded")

    runner.agent_factory = factory
    job = store.add(
        JobCreate(name="bad", prompt="x", interval_seconds=60),
        next_run_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
    )
    results = asyncio.run(runner.run_due())
    assert results[0]["status"] == "error"
    assert "provider exploded" in results[0]["error"]
    assert store.get(job.id).last_status == "error"


def test_scheduler_api_crud(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULER_DB_PATH", str(tmp_path / "scheduler.db"))
    monkeypatch.setenv("SCHEDULER_UTC_OFFSET_HOURS", "7")
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/scheduler/jobs",
                json={"name": "Morning brief", "prompt": "Summarise", "cron": "0 8 * * *"},
            )
            assert created.status_code == 200, created.text
            job = created.json()
            assert job["next_run_at"]
            assert job["next_run_at"].endswith("T01:00:00+00:00")

            bad = client.post(
                "/api/scheduler/jobs",
                json={
                    "name": "bad",
                    "prompt": "x",
                    "cron": "0 8 * * *",
                    "interval_seconds": 60,
                },
            )
            assert bad.status_code == 400

            listed = client.get("/api/scheduler/jobs")
            assert [item["id"] for item in listed.json()["jobs"]] == [job["id"]]

            patched = client.patch(
                f"/api/scheduler/jobs/{job['id']}", json={"enabled": False}
            )
            assert patched.status_code == 200
            assert patched.json()["enabled"] is False

            runs = client.get(f"/api/scheduler/jobs/{job['id']}/runs")
            assert runs.status_code == 200
            assert runs.json()["runs"] == []

            deleted = client.delete(f"/api/scheduler/jobs/{job['id']}")
            assert deleted.status_code == 200
            assert client.get("/api/scheduler/jobs").json()["jobs"] == []
    finally:
        get_settings.cache_clear()


def test_run_now_uses_runner_without_rescheduling(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULER_DB_PATH", str(tmp_path / "scheduler.db"))
    get_settings.cache_clear()
    seen = {}

    class StubRunner:
        async def run_job(self, job, slot=None, reschedule=True):
            seen["reschedule"] = reschedule
            seen["job_id"] = job.id
            return {"job_id": job.id, "status": "final_answer", "answer": "ok"}

    try:
        store = SQLiteJobStore(db_path=tmp_path / "scheduler.db")
        job = store.add(JobCreate(name="now", prompt="go", interval_seconds=600))
        monkeypatch.setattr(
            "app.api.routes.scheduler.get_scheduler_runner", lambda: StubRunner()
        )
        with TestClient(app) as client:
            response = client.post(f"/api/scheduler/jobs/{job.id}/run")
        assert response.status_code == 200
        assert response.json()["status"] == "final_answer"
        assert seen == {"reschedule": False, "job_id": job.id}
    finally:
        get_settings.cache_clear()
