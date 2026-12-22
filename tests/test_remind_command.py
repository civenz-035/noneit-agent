"""Tests for the /remind slash command (one-shot WhatsApp reminders)."""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Optional

import pytest

from app.commands import CommandRegistry
from app.commands.remind import parse_remind_spec
from app.config import get_settings
from app.scheduler.runner import SchedulerRunner
from app.scheduler.store import SQLiteJobStore


def _setup_temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMMANDS_DIR", str(tmp_path / "commands"))
    monkeypatch.setenv("PROMPTS_DIR", str(tmp_path / "prompts"))
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("APPROVALS_DB_PATH", str(tmp_path / "approvals.db"))
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SCHEDULER_DB_PATH", str(tmp_path / "scheduler.db"))
    monkeypatch.setenv("SCHEDULER_UTC_OFFSET_HOURS", "7")
    get_settings.cache_clear()


def _now_utc() -> datetime:
    return datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)  # 09:00 Bangkok


# --- time parsing ---------------------------------------------------------

def test_parse_remind_spec_in_duration():
    due, label, message = parse_remind_spec(
        "in 30m drink water", tz_offset_hours=7, now=_now_utc()
    )
    assert due == _now_utc() + timedelta(minutes=30)
    assert label == "in 30m"
    assert message == "drink water"


def test_parse_remind_spec_in_combined_units():
    due, label, message = parse_remind_spec(
        "in 1h 30m call back", tz_offset_hours=7, now=_now_utc()
    )
    assert due == _now_utc() + timedelta(hours=1, minutes=30)
    assert label == "in 1h 30m"
    assert message == "call back"


def test_parse_remind_spec_clock_today():
    due, label, message = parse_remind_spec(
        "10:30 meeting", tz_offset_hours=7, now=_now_utc()
    )
    assert due == datetime(2026, 12, 16, 3, 30, tzinfo=timezone.utc)
    assert label == "10:30"
    assert message == "meeting"


def test_parse_remind_spec_clock_past_today_raises():
    with pytest.raises(ValueError, match="ผ่านไปแล้ววันนี้"):
        parse_remind_spec("08:00 meeting", tz_offset_hours=7, now=_now_utc())


def test_parse_remind_spec_tomorrow():
    due, label, message = parse_remind_spec(
        "tomorrow 08:00 meeting", tz_offset_hours=7, now=_now_utc()
    )
    assert due == datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc)
    assert label == "พรุ่งนี้ 08:00"
    assert message == "meeting"


def test_parse_remind_spec_invalid_time():
    with pytest.raises(ValueError, match="ไม่เข้าใจเวลา"):
        parse_remind_spec("in banana call back", tz_offset_hours=7, now=_now_utc())


def test_parse_remind_spec_missing_message():
    with pytest.raises(ValueError, match="ข้อความ"):
        parse_remind_spec("in 30m", tz_offset_hours=7, now=_now_utc())


# --- command behaviour ----------------------------------------------------

def _dispatch(args: str, channel_name: str = "chat", context: Optional[dict] = None) -> str:
    result = asyncio.run(
        CommandRegistry().dispatch(
            "/remind " + args, session_id="sess-1", channel_name=channel_name, context=context
        )
    )
    assert result is not None and result.handled
    return result.reply_text or ""


def test_remind_from_whatsapp_creates_one_shot_job(tmp_path, monkeypatch):
    _setup_temp_env(tmp_path, monkeypatch)
    before = datetime.now(timezone.utc)
    reply = _dispatch(
        "in 30m drink water",
        channel_name="baileys",
        context={"chat_id": "66812345678@s.whatsapp.net"},
    )
    assert reply.startswith("ตั้งเตือนแล้ว: in 30m — drink water (job id ")
    short_id = reply.rsplit("job id ", 1)[1].rstrip(")")

    store = SQLiteJobStore()
    jobs = store.list_jobs()
    assert len(jobs) == 1
    job = jobs[0]
    assert job.id.startswith(short_id)
    assert job.one_shot is True
    assert job.enabled is True
    assert job.channel == "baileys"
    assert job.recipient == "66812345678@s.whatsapp.net"
    assert job.session_id == "sess-1"
    assert "drink water" in job.prompt
    next_run = datetime.fromisoformat(job.next_run_at)
    assert timedelta(minutes=29, seconds=50) < next_run - before < timedelta(minutes=30, seconds=10)


def test_remind_from_web_without_recipient_is_rejected(tmp_path, monkeypatch):
    _setup_temp_env(tmp_path, monkeypatch)
    reply = _dispatch("in 30m drink water", channel_name="chat", context=None)
    assert "ใช้ /remind จาก WhatsApp เท่านั้น" in reply
    assert SQLiteJobStore().list_jobs() == []


def test_remind_from_web_with_explicit_to(tmp_path, monkeypatch):
    _setup_temp_env(tmp_path, monkeypatch)
    reply = _dispatch("in 30m กินยา to 66812345678")
    assert reply.startswith("ตั้งเตือนแล้ว")
    job = SQLiteJobStore().list_jobs()[0]
    assert job.channel == "whatsapp"
    assert job.recipient == "66812345678"


def test_remind_list_and_cancel(tmp_path, monkeypatch):
    _setup_temp_env(tmp_path, monkeypatch)
    _dispatch("in 30m first", channel_name="baileys", context={"chat_id": "66811111111@s.whatsapp.net"})
    reply2 = _dispatch(
        "tomorrow 08:00 second",
        channel_name="baileys",
        context={"chat_id": "66811111111@s.whatsapp.net"},
    )
    short2 = reply2.rsplit("job id ", 1)[1].rstrip(")")

    listing = _dispatch("list")
    assert "first" in listing and "second" in listing

    cancel_reply = _dispatch(f"cancel {short2}")
    assert "ยกเลิก" in cancel_reply
    store = SQLiteJobStore()
    assert len(store.list_jobs()) == 1
    assert "second" not in _dispatch("list")

    assert "ไม่พบ job id" in _dispatch("cancel zz99")


# --- delivery through the scheduler runner --------------------------------

class FakeAgent:
    def __init__(self, answer: str = "reminder: drink water"):
        self.answer = answer
        self.calls = 0

    async def run(self, user_input: str):
        self.calls += 1
        return SimpleNamespace(
            answer=self.answer,
            stop_reason="final_answer",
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
    def __init__(self, adapters: dict):
        self._adapters = adapters

    def get(self, name: str):
        return self._adapters.get(name)


def _make_runner(store, agent, channels):
    runner = SchedulerRunner(store=store, channels=channels)

    async def factory(job):
        return agent, None

    runner.agent_factory = factory
    return runner


def test_reminder_is_delivered_once_to_recipient(tmp_path, monkeypatch):
    _setup_temp_env(tmp_path, monkeypatch)
    reply = _dispatch(
        "in 30m drink water",
        channel_name="baileys",
        context={"chat_id": "66812345678@s.whatsapp.net"},
    )
    short_id = reply.rsplit("job id ", 1)[1].rstrip(")")
    store = SQLiteJobStore()
    job = [j for j in store.list_jobs() if j.id.startswith(short_id)][0]

    # Force it due now for the runner test.
    store.update(job.id, {}, next_run_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())

    channel = FakeChannel()
    agent = FakeAgent()
    runner = _make_runner(store, agent, FakeChannels({"baileys": channel}))

    results = asyncio.run(runner.run_due())
    assert len(results) == 1 and results[0]["status"] == "final_answer"
    assert len(channel.sent) == 1
    assert channel.sent[0].chat_id == "66812345678@s.whatsapp.net"
    assert "drink water" in channel.sent[0].text
    assert agent.calls == 1

    # One-shot: disabled and never rescheduled.
    fired = store.get(job.id)
    assert fired is not None
    assert fired.enabled is False
    assert fired.next_run_at is None
    assert asyncio.run(runner.run_due()) == []
