"""Regression tests for /api/agent/models safe fallback on provider setup errors."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_models_endpoint_falls_back_when_provider_cannot_be_created(monkeypatch):
    class BrokenProvider:
        default_model = "deepseek.v3.1"

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            raise ValueError("Invalid port: ':1]'")

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr("app.api.routes.agent.BedrockMantleProvider", BrokenProvider)
    resp = client.get("/api/agent/models")
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "fallback"
    assert data["default_model"] == "deepseek.v3.1"
    assert data["models"][0]["status"] == "fallback"
