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
        resolve_url(None, environ={"PAR_URL": "http://env.test:8000/"})
        == "http://env.test:8000"
    )


def test_resolve_url_reads_node_file_and_local_dotenv(tmp_path: Path):
    node_env = tmp_path / "node.node.env"
    node_env.write_text("NODE_IP=192.0.2.10\nAPP_PORT=8100\n", encoding="utf-8")
    assert resolve_url(None, environ={"NONEIT_NODE_FILE": str(node_env)}, cwd=tmp_path) == "http://192.0.2.10:8100"

    work = tmp_path / "work"
    work.mkdir()
    (work / ".env").write_text("PAR_URL=http://dotenv.test:8200\n", encoding="utf-8")
    assert resolve_url(None, environ={}, cwd=work) == "http://dotenv.test:8200"

    host_port = tmp_path / "host_port"
    host_port.mkdir()
    (host_port / ".env").write_text("APP_HOST=100.119.5.0\nAPP_PORT=8000\n", encoding="utf-8")
    assert resolve_url(None, environ={}, cwd=host_port) == "http://100.119.5.0:8000"

    wildcard = tmp_path / "wildcard"
    wildcard.mkdir()
    (wildcard / ".env").write_text("APP_HOST=0.0.0.0\nAPP_PORT=8100\n", encoding="utf-8")
    assert resolve_url(None, environ={}, cwd=wildcard) == "http://127.0.0.1:8100"


def test_resolve_url_defaults_to_loopback(tmp_path: Path):
    assert resolve_url(None, environ={}, cwd=tmp_path) == "http://127.0.0.1:8000"
    assert resolve_url(None, environ={"NONEIT_URL": "http://neutral.test:9000/"}, cwd=tmp_path) == "http://neutral.test:9000"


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
