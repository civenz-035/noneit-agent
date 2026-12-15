"""Tests for Web UI cookie login, logout, status, and rate limiting."""
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.security.auth import SESSION_COOKIE_NAME, reset_login_rate_limit


@pytest.fixture(autouse=True)
def _clean_auth_env(monkeypatch):
    reset_login_rate_limit()
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    yield
    reset_login_rate_limit()


def test_auth_status_open_mode():
    with TestClient(app) as client:
        res = client.get("/api/auth/status")
        assert res.status_code == 200
        body = res.json()
        assert body["auth_required"] is False
        assert body["authenticated"] is True
        assert body["role"] == "admin"


def test_cookie_login_and_logout_flow(monkeypatch):
    monkeypatch.setenv("PAR_API_TOKEN", "secret-admin-123")
    monkeypatch.setenv("PAR_READONLY_TOKEN", "secret-reader-456")

    with TestClient(app) as client:
        # Unauthenticated status
        st = client.get("/api/auth/status")
        assert st.status_code == 200
        assert st.json()["auth_required"] is True
        assert st.json()["authenticated"] is False

        # Protected endpoint rejects without cookie or Bearer
        assert client.get("/api/agent/sessions").status_code == 401

        # Wrong token fails
        bad = client.post("/api/auth/login", json={"token": "wrong"})
        assert bad.status_code == 401

        # Valid admin token sets HttpOnly session cookie
        ok = client.post("/api/auth/login", json={"token": "secret-admin-123"})
        assert ok.status_code == 200
        assert ok.json()["role"] == "admin"
        assert SESSION_COOKIE_NAME in ok.cookies

        # Cookie works on protected endpoint without Authorization header
        assert client.get("/api/agent/sessions").status_code == 200
        st2 = client.get("/api/auth/status").json()
        assert st2["authenticated"] is True
        assert st2["role"] == "admin"

        # Logout clears cookie and blocks protected endpoint again
        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        assert client.get("/api/agent/sessions").status_code == 401


def test_readonly_cookie_enforces_role(monkeypatch):
    monkeypatch.setenv("PAR_API_TOKEN", "secret-admin-123")
    monkeypatch.setenv("PAR_READONLY_TOKEN", "secret-reader-456")

    with TestClient(app) as client:
        ok = client.post("/api/auth/login", json={"token": "secret-reader-456"})
        assert ok.status_code == 200
        assert ok.json()["role"] == "reader"

        # Reader can access read endpoints
        assert client.get("/api/agent/sessions").status_code == 200
        # Reader is forbidden from admin endpoints
        res = client.post(
            "/api/scheduler/jobs",
            json={"name": "t", "prompt": "hi", "interval_minutes": 10},
        )
        assert res.status_code == 403


def test_login_rate_limit(monkeypatch):
    monkeypatch.setenv("PAR_API_TOKEN", "secret-admin-123")

    with TestClient(app) as client:
        for _ in range(5):
            r = client.post("/api/auth/login", json={"token": "bad"})
            assert r.status_code == 401
        r6 = client.post("/api/auth/login", json={"token": "secret-admin-123"})
        assert r6.status_code == 429
