"""Tests for standalone update status and safety guards."""
import re
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import get_settings
from app.core import updater
from app.main import app

VERSION_FILE = Path(updater.VERSION_FILE)


def test_read_local_version():
    assert updater.read_local_version() == VERSION_FILE.read_text(encoding="utf-8").strip()


def test_apply_update_refuses_dirty_tree():
    with patch.object(updater, "_run_git", return_value=(0, " M app/main.py", "")):
        res = updater.apply_update()
    assert res["ok"] is False
    assert "uncommitted" in res["error"].lower()


def test_updates_status_route(monkeypatch):
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    get_settings.cache_clear()
    client = TestClient(app)
    res = client.get("/api/updates/status")
    assert res.status_code == 200
    body = res.json()
    assert body["version"] == VERSION_FILE.read_text(encoding="utf-8").strip()
    assert "update_available" in body
    assert "branch" in body
