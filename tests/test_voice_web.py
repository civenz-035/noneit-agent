"""Web voice chat: settings persistence, /voice command and HTTP routes."""
import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.commands import CommandRegistry
from app.commands.voice import handle_voice_command
from app.config import AppSettings, get_settings, validate_settings
from app.main import app
from app.settings_store import CATALOG, VOICE_GENDERS, apply_overrides


@pytest.fixture()
def voice_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    monkeypatch.setenv("COMMANDS_DIR", str(tmp_path / "commands"))
    monkeypatch.setenv("PROMPTS_DIR", str(tmp_path / "prompts"))
    monkeypatch.setenv("SESSION_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("APPROVALS_DB_PATH", str(tmp_path / "approvals.db"))
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("VOICE_ENABLED", "true")
    monkeypatch.setenv("VOICE_GENDER", "female")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_voice_defaults_and_validation(voice_env):
    cfg = get_settings()
    assert cfg.voice_enabled is True
    assert cfg.voice_gender == "female"
    assert validate_settings(cfg).voice_gender == "female"


def test_voice_gender_rejects_unknown_value(voice_env):
    cfg = get_settings()
    broken = AppSettings(**{**cfg.__dict__, "voice_gender": "robot"})
    with pytest.raises(ValueError):
        validate_settings(broken)


def test_voice_settings_are_in_the_catalog():
    envs = {spec.env for spec in CATALOG}
    assert {"VOICE_ENABLED", "VOICE_GENDER"} <= envs
    assert VOICE_GENDERS == ("female", "male")


def test_voice_overrides_apply_on_top_of_env(voice_env, tmp_path: Path):
    (tmp_path / "settings.json").write_text(
        '{"VOICE_ENABLED": "false", "VOICE_GENDER": "male"}', encoding="utf-8"
    )
    cfg = apply_overrides(AppSettings.from_env())
    assert cfg.voice_enabled is False
    assert cfg.voice_gender == "male"


def test_voice_command_toggles_and_resets(voice_env):
    assert "เปิด" in handle_voice_command("")
    assert "ปิด" in handle_voice_command("off")
    assert get_settings().voice_enabled is False

    assert get_settings().voice_gender == "female"
    assert "male" in handle_voice_command("male")
    assert get_settings().voice_gender == "male"

    reply = handle_voice_command("reset")
    assert "รีเซ็ต" in reply
    cfg = get_settings()
    assert cfg.voice_enabled is True
    assert cfg.voice_gender == "female"

    assert "ไม่รู้จัก" in handle_voice_command("robot")


def test_voice_command_is_registered(voice_env):
    registry = CommandRegistry()
    registry.ensure_defaults()
    result = asyncio.run(registry.dispatch("/voice off", session_id="s-voice"))
    assert result.handled is True
    assert get_settings().voice_enabled is False


def test_voice_http_route_roundtrip(voice_env):
    client = TestClient(app)

    read = client.get("/api/settings/voice")
    assert read.status_code == 200
    assert read.json()["enabled"] is True
    assert read.json()["gender"] == "female"

    off = client.post("/api/settings/voice", json={"enabled": False})
    assert off.status_code == 200
    assert off.json()["enabled"] is False
    assert off.json()["sources"]["enabled"] == "override"

    male = client.post("/api/settings/voice", json={"gender": "male"})
    assert male.status_code == 200
    assert male.json()["gender"] == "male"

    bad = client.post("/api/settings/voice", json={"gender": "robot"})
    assert bad.status_code == 400

    reset = client.post("/api/settings/voice", json={"reset": True})
    assert reset.status_code == 200
    assert reset.json()["enabled"] is True
    assert reset.json()["gender"] == "female"
    assert reset.json()["sources"]["gender"] == "env"
