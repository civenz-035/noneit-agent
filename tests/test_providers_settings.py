"""Tests for standalone provider presets, secret masking, and URL joining."""
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.providers.bedrock_mantle import BedrockMantleProvider


def test_provider_url_joining_avoids_double_v1():
    p_std = BedrockMantleProvider(base_url="https://api.openai.com/v1")
    assert p_std._api_url("models") == "https://api.openai.com/v1/models"
    assert p_std._build_endpoint("openai.gpt-5") == "https://api.openai.com/v1/chat/completions"

    p_gemini = BedrockMantleProvider(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai"
    )
    assert p_gemini._api_url("models") == "https://generativelanguage.googleapis.com/v1beta/openai/models"

    p_proxy = BedrockMantleProvider(base_url="http://127.0.0.1:4098")
    assert p_proxy._api_url("models") == "http://127.0.0.1:4098/v1/models"
    assert p_proxy._build_endpoint("deepseek.v3.1") == "http://127.0.0.1:4098/v1/chat/completions"


def test_providers_get_save_and_mask_secret(tmp_path: Path, monkeypatch):
    store_file = tmp_path / "settings.json"
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(store_file))
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    get_settings.cache_clear()

    client = TestClient(app)

    res = client.get("/api/settings/providers")
    assert res.status_code == 200
    body = res.json()
    preset_ids = {p["id"] for p in body["presets"]}
    assert {"openai", "openrouter", "gemini", "groq", "deepseek", "ollama", "lmstudio", "custom"} <= preset_ids

    save = client.post(
        "/api/settings/providers",
        json={
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test-secret-1234",
            "model_name": "gpt-4.1-mini",
            "thinking_mode": "low",
        },
    )
    assert save.status_code == 200
    saved = save.json()["active"]
    assert saved["preset"] == "openai"
    assert saved["base_url"] == "https://api.openai.com/v1"
    assert saved["model_name"] == "gpt-4.1-mini"
    assert saved["api_key"]["set"] is True
    assert saved["api_key"]["preview"] == "••••1234"
    assert "sk-test-secret-1234" not in str(saved)

    get_settings.cache_clear()


def test_provider_test_endpoint_parses_models(monkeypatch):
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    get_settings.cache_clear()

    class _FakeResp:
        status_code = 200
        reason_phrase = "OK"
        text = ""

        @staticmethod
        def json():
            return {"data": [{"id": "model-b"}, {"id": "model-a"}]}

    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client
    fake_client.get.return_value = _FakeResp()

    with patch("app.api.routes.settings_providers.httpx.AsyncClient", return_value=fake_client):
        client = TestClient(app)
        res = client.post(
            "/api/settings/providers/test",
            json={"base_url": "https://api.openai.com/v1", "api_key": "sk-abc"},
        )
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["models"] == ["model-a", "model-b"]
    assert data["url"] == "https://api.openai.com/v1/models"


def test_settings_overview_masks_secrets(tmp_path: Path, monkeypatch):
    store_file = tmp_path / "settings.json"
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(store_file))
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    get_settings.cache_clear()

    client = TestClient(app)
    res = client.post(
        "/api/settings/overview",
        json={"values": {"BRAVE_SEARCH_API_KEY": "bs-secret-9999", "MAX_RUN_TOKENS": 5000}},
    )
    assert res.status_code == 200
    items = {item["env"]: item for item in res.json()["items"]}
    assert items["MAX_RUN_TOKENS"]["value"] == 5000
    assert items["BRAVE_SEARCH_API_KEY"]["value"] == ""
    assert items["BRAVE_SEARCH_API_KEY"]["secret_state"]["preview"] == "••••9999"
    get_settings.cache_clear()
