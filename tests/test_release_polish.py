"""Release polish regression tests: /ui/ cache headers, session title, version & settings."""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parent.parent


def test_ui_static_assets_send_no_cache_header() -> None:
    client = TestClient(app)
    for asset in ("/ui/index.html", "/ui/js/settings.js", "/ui/css/settings_extra.css"):
        response = client.get(asset)
        assert response.status_code == 200, asset
        assert response.headers.get("cache-control") == "no-cache", asset


def test_create_shared_session_sets_custom_title_from_trimmed_title() -> None:
    client = TestClient(app)
    session_id = f"test-title-{uuid4().hex[:8]}"
    created = client.post(
        "/api/shared/sessions",
        json={"session_id": session_id, "title": "  Release Polish Check  "},
    )
    assert created.status_code == 201
    payload = created.json()
    assert payload["custom_title"] == "Release Polish Check"
    assert payload["title"] == "Release Polish Check"

    fetched = client.get(f"/api/shared/sessions/{session_id}")
    assert fetched.status_code == 200
    assert fetched.json()["custom_title"] == "Release Polish Check"


def test_create_shared_session_ignores_blank_title() -> None:
    client = TestClient(app)
    session_id = f"test-blank-{uuid4().hex[:8]}"
    created = client.post(
        "/api/shared/sessions",
        json={"session_id": session_id, "title": "   "},
    )
    assert created.status_code == 201
    payload = created.json()
    assert payload["custom_title"] == ""
    assert payload["title"] == session_id


def test_web_version_labels_have_no_duplicate_id_or_stale_v050() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "v0.5.0" not in html
    assert html.count('id="app-version-label"') == 1
    assert html.count("data-app-version") >= 2

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'await (await api("/api/health")).json()' in app_js
    assert "data-app-version" in app_js


def test_settings_modal_selects_effective_tab_and_extra_loader_wires_event() -> None:
    settings_js = (ROOT / "web" / "js" / "settings.js").read_text(encoding="utf-8")
    assert "selectSettingsTab(effectiveTabId" in settings_js
    assert "active.blur()" in settings_js
    assert "lastSettingsTrigger.focus" in settings_js
    assert 'detail: { tabId, tab: tabId }' in settings_js

    extra_js = (ROOT / "web" / "js" / "settings_extra.js").read_text(encoding="utf-8")
    assert '"par:settingstab"' in extra_js
    assert "inFlight" in extra_js
