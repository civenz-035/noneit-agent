"""Tests for the interactive encrypted Vault manager (API, core and UI)."""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import vault as vault_core
from app.main import app

SECRET_ONE = "dummy-value-one-111"
SECRET_TWO = "dummy-value-two-222"


@pytest.fixture(autouse=True)
def _isolated_vault(monkeypatch, tmp_path):
    monkeypatch.setenv("VAULT_STORE_PATH", str(tmp_path / "vault.json"))
    monkeypatch.delenv("VAULT_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    yield


def _create(client, key="STRIPE_API_KEY", value=SECRET_ONE, description="Stripe payments"):
    return client.put(
        f"/api/vault/{key}",
        json={"value": value, "description": description},
    )


def test_create_list_rotate_description_and_delete_no_plaintext_leak(tmp_path):
    with TestClient(app) as client:
        created = _create(client)
        assert created.status_code == 200
        body = created.json()
        assert body["ok"] is True
        item = body["item"]
        assert item["key"] == "STRIPE_API_KEY"
        assert item["description"] == "Stripe payments"
        assert item["length"] == len(SECRET_ONE)
        assert item["placeholder"] == "${VAULT:STRIPE_API_KEY}"
        assert "updated_at" in item and item["updated_at"]
        assert SECRET_ONE not in created.text
        assert "ciphertext" not in item

        listing = client.get("/api/vault")
        assert listing.status_code == 200
        data = listing.json()
        assert data["available"] is True
        assert data["unlocked"] is True
        assert len(data["items"]) == 1
        keys = set(data["items"][0])
        assert {"key", "description", "updated_at", "length", "placeholder", "hint"} <= keys
        assert SECRET_ONE not in listing.text

        store_file = tmp_path / "vault.json"
        raw_store = store_file.read_text(encoding="utf-8")
        assert SECRET_ONE not in raw_store
        stored = json.loads(raw_store)
        assert stored["items"]["STRIPE_API_KEY"]["description"] == "Stripe payments"
        assert stored["items"]["STRIPE_API_KEY"]["ciphertext"]

        key_file = tmp_path / "vault.json.key"
        assert key_file.is_file()
        if os.name != "nt":
            assert key_file.stat().st_mode & 0o777 == 0o600

        updated = client.put("/api/vault/STRIPE_API_KEY", json={"description": "Updated note"})
        assert updated.status_code == 200
        assert updated.json()["item"]["description"] == "Updated note"
        assert updated.json()["item"]["length"] == len(SECRET_ONE)
        assert vault_core.get_secret("STRIPE_API_KEY") == SECRET_ONE
        assert SECRET_ONE not in updated.text

        rotated = client.put(
            "/api/vault/STRIPE_API_KEY",
            json={"value": SECRET_TWO, "description": "Rotated"},
        )
        assert rotated.status_code == 200
        assert rotated.json()["item"]["length"] == len(SECRET_TWO)
        assert SECRET_TWO not in rotated.text
        assert vault_core.get_secret("STRIPE_API_KEY") == SECRET_TWO
        assert SECRET_ONE not in store_file.read_text(encoding="utf-8")
        assert SECRET_TWO not in store_file.read_text(encoding="utf-8")

        deleted = client.delete("/api/vault/STRIPE_API_KEY")
        assert deleted.status_code == 200
        assert deleted.json() == {"ok": True, "deleted": "STRIPE_API_KEY"}
        assert client.get("/api/vault").json()["items"] == []
        assert client.delete("/api/vault/STRIPE_API_KEY").status_code == 404


def test_key_normalization_post_endpoint_and_validation():
    with TestClient(app) as client:
        res = client.put("/api/vault/  db_password  ", json={"value": "p@ss", "description": ""})
        assert res.status_code == 200
        assert res.json()["item"]["key"] == "DB_PASSWORD"
        assert client.get("/api/vault").json()["items"][0]["key"] == "DB_PASSWORD"

        post_res = client.post(
            "/api/vault",
            json={"key": "openai_key", "value": "dummy-new", "description": "LLM"},
        )
        assert post_res.status_code == 200
        assert post_res.json()["item"]["key"] == "OPENAI_KEY"

        for bad_key in ["1BAD", "HAS-DASH", "bad key", "A" * 65, "../TRAVERSAL"]:
            bad = _create(client, key=bad_key)
            assert bad.status_code in (400, 404), bad_key

        missing_value = client.put("/api/vault/NEW_EMPTY_KEY", json={"description": "x"})
        assert missing_value.status_code == 400
        empty_value = client.put("/api/vault/NEW_EMPTY_KEY", json={"value": "   "})
        assert empty_value.status_code == 400
        long_desc = client.put(
            "/api/vault/DB_PASSWORD",
            json={"description": "x" * 201},
        )
        assert long_desc.status_code in (400, 422)
        assert "p@ss" not in long_desc.text


def test_auth_roles_for_vault_endpoints(monkeypatch):
    monkeypatch.setenv("PAR_API_TOKEN", "admin-token-vault")
    monkeypatch.setenv("PAR_READONLY_TOKEN", "reader-token-vault")

    with TestClient(app) as client:
        assert client.get("/api/vault").status_code == 401
        auth_admin = {"Authorization": "Bearer admin-token-vault"}
        auth_reader = {"Authorization": "Bearer reader-token-vault"}

        created = client.put(
            "/api/vault/API_TOKEN",
            json={"value": "dummy-secret", "description": "token"},
            headers=auth_admin,
        )
        assert created.status_code == 200

        read = client.get("/api/vault", headers=auth_reader)
        assert read.status_code == 200
        assert "dummy-secret" not in read.text

        denied_put = client.put(
            "/api/vault/API_TOKEN",
            json={"value": "dummy-new"},
            headers=auth_reader,
        )
        assert denied_put.status_code == 403
        denied_delete = client.delete("/api/vault/API_TOKEN", headers=auth_reader)
        assert denied_delete.status_code == 403


def test_placeholder_resolution_handles_unknown_and_special_chars():
    with TestClient(app) as client:
        secret = "line1\n$dollar\\slash & ampersand"
        assert _create(client, key="MULTI_SECRET", value=secret).status_code == 200

    resolved = vault_core.resolve_vault_placeholders(
        "a=${VAULT:MULTI_SECRET} unknown=${VAULT:MISSING_KEY}"
    )
    assert resolved == f"a={secret} unknown=${{VAULT:MISSING_KEY}}"
    assert vault_core.resolve_vault_placeholders("no placeholders") == "no placeholders"


def test_vault_ui_and_style_contracts_and_line_budgets():
    root = Path(__file__).resolve().parent.parent
    vault_ui = root / "web" / "js" / "vault_ui.js"
    vault_css = root / "web" / "css" / "vault_ux.css"
    settings_extra = root / "web" / "js" / "settings_extra.js"

    js = vault_ui.read_text(encoding="utf-8")
    css = vault_css.read_text(encoding="utf-8")
    hook = settings_extra.read_text(encoding="utf-8")

    for token in [
        "Search keys or descriptions",
        "Add secret",
        "Rotate",
        "Delete",
        "Insert placeholder",
        "/api/vault",
        "credentials: \"same-origin\"",
        "Secret value",
        "description",
    ]:
        assert token in js, token
    assert "innerHTML" not in js
    assert "PARVaultUI" in hook
    assert "/ui/js/vault_ui.js" in hook
    assert "/ui/css/vault_ux.css" in hook
    assert "vault-ux-css" in hook
    assert ".vault-card" in css and ".vault-search" in css
    assert "@media (max-width: 720px)" in css

    for rel in [
        "app/core/vault.py",
        "app/api/routes/vault.py",
        "web/js/vault_ui.js",
        "web/css/vault_ux.css",
        "web/js/settings_extra.js",
        "app/main.py",
    ]:
        lines = len((root / rel).read_text(encoding="utf-8").splitlines())
        assert lines < 600, f"{rel} has {lines} lines"
