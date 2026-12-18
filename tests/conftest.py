"""Shared pytest fixtures for test environment isolation."""
import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def _isolate_auth_env(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Ensure host shell auth tokens and runtime settings do not leak into tests."""
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    monkeypatch.delenv("APPROVAL_MODE", raising=False)
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
