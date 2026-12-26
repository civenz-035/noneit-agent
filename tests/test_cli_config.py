"""Tests for par CLI config resolution and URL normalization."""
from __future__ import annotations

from pathlib import Path

import pytest

from par.config import (
    ConfigError,
    load_config,
    normalize_url,
    parse_env_file,
    resolve_model,
    resolve_token,
    resolve_url,
)


def test_resolve_url_precedence_and_normalization(tmp_path: Path):
    assert resolve_url("example.test:9000/", environ={}) == "http://example.test:9000"
    assert (
        resolve_url(None, environ={"PAR_URL": "http://env.test:8000/", "PA_URL": "http://pa.test"})
        == "http://env.test:8000"
    )
    assert resolve_url(None, environ={"PA_URL": "https://pa.test/base/"}) == "https://pa.test/base"


def test_resolve_url_reads_ssot_node_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ssot = tmp_path / "ssot"
    node_env = ssot / "bootstrap" / "nodes" / "dice-lab.node.env"
    node_env.parent.mkdir(parents=True)
    node_env.write_text("TAILSCALE_IP=100.64.0.7\nAPP_PORT=8100\n", encoding="utf-8")
    monkeypatch.setenv("SSOT", str(ssot))
    assert resolve_url(None, environ={}) == "http://100.64.0.7:8100"


def test_resolve_url_rejects_credentials_and_bad_scheme():
    with pytest.raises(ConfigError, match="credentials"):
        normalize_url("http://user:pass@example.test")
    with pytest.raises(ConfigError, match="http"):
        normalize_url("ftp://example.test")
    with pytest.raises(ConfigError, match="empty"):
        normalize_url("   ")


def test_resolve_token_precedence(tmp_path: Path):
    home = tmp_path / "home"
    token_file = home / ".config" / "par" / "token"
    token_file.parent.mkdir(parents=True)
    token_file.write_text("file-token\n", encoding="utf-8")
    cwd = tmp_path / "work"
    cwd.mkdir()
    (cwd / ".env").write_text("PAR_API_TOKEN=dotenv-token\n", encoding="utf-8")

    assert resolve_token("explicit", environ={"PAR_API_TOKEN": "env"}, cwd=cwd, home=home) == "explicit"
    assert resolve_token(None, environ={"PAR_TOKEN": "p", "PAR_API_TOKEN": "a"}, cwd=cwd, home=home) == "p"
    assert resolve_token(None, environ={"PAR_API_TOKEN": "a"}, cwd=cwd, home=home) == "a"
    assert (
        resolve_token(None, environ={"PAR_READONLY_TOKEN": "ro"}, cwd=cwd, home=home)
        == "ro"
    )
    assert resolve_token(None, environ={}, cwd=cwd, home=home) == "file-token"

    token_file.unlink()
    assert resolve_token(None, environ={}, cwd=cwd, home=home) == "dotenv-token"


def test_resolve_model_and_load_config(tmp_path: Path):
    assert resolve_model("explicit", environ={"PAR_MODEL": "env-model"}) == "explicit"
    assert resolve_model(None, environ={"PAR_MODEL": "env-model"}) == "env-model"
    assert resolve_model(None, environ={}) is None

    config = load_config(
        url=None,
        token=None,
        model=None,
        environ={"PAR_URL": "http://agent.local:8000/", "PAR_API_TOKEN": "tok", "PAR_MODEL": "m1"},
        cwd=tmp_path,
        home=tmp_path,
    )
    assert config.url == "http://agent.local:8000"
    assert config.token == "tok"
    assert config.model == "m1"


def test_parse_env_file_supports_quotes_comments_and_expansion(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nexport BASE=\"http://host\"\nPAR_URL=${BASE}/api # trailing\nTOKEN='abc#123'\nFALLBACK=${MISSING:-fallback}",
        encoding="utf-8",
    )
    parsed = parse_env_file(env_file)
    assert parsed["PAR_URL"] == "http://host/api"
    assert parsed["TOKEN"] == "abc#123"
    assert parsed["FALLBACK"] == "fallback"
