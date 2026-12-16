"""Tests for the standalone UI Proposals MCP server under mcp-ui-proposals/."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

MCP_DIR = Path(__file__).resolve().parent.parent / "mcp-ui-proposals"
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

import server as mcp_server  # noqa: E402


def _variant(vid="variant-1", title="Light", code="<html><body>light</body></html>"):
    return {
        "id": vid,
        "title": title,
        "description": f"{title} design",
        "code_content": code,
    }


def _make_server(tmp_path, monkeypatch, port=0):
    monkeypatch.setenv("UI_PROPOSALS_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("UI_PROPOSALS_PROMPTS_DIR", str(tmp_path / "data" / "prompts"))
    monkeypatch.setenv("UI_PROPOSALS_STORE_PATH", str(tmp_path / ".ui-proposals" / "active.json"))
    monkeypatch.setenv("UI_PROPOSALS_PORT", str(port))
    monkeypatch.setenv("UI_PROPOSALS_OPEN_BROWSER", "0")
    srv = mcp_server.UIServer(mcp_server.Config())
    return srv


def _call(srv, name, arguments=None, req_id=1):
    msg = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    }
    return srv.handle_message(msg)


def _http(method, url, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_initialize_and_tools_list(tmp_path, monkeypatch):
    srv = _make_server(tmp_path, monkeypatch)
    init = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSION
    listed = srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in listed["result"]["tools"]]
    assert names == [
        "propose_ui_variants", "get_ui_proposal", "apply_ui_variant", "clear_ui_proposal"
    ]
    # notifications get no response
    assert srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_propose_validation(tmp_path, monkeypatch):
    srv = _make_server(tmp_path, monkeypatch)
    too_few = _call(srv, "propose_ui_variants", {
        "target_file_path": "web/index.html", "variants": [_variant()],
    })
    assert too_few["result"]["isError"] is True
    traversal = _call(srv, "propose_ui_variants", {
        "target_file_path": "../escape.html", "variants": [_variant(), _variant("variant-2")],
    })
    assert traversal["result"]["isError"] is True
    absolute = _call(srv, "propose_ui_variants", {
        "target_file_path": "/etc/passwd.html", "variants": [_variant(), _variant("variant-2")],
    })
    assert absolute["result"]["isError"] is True
    assert srv.store.get_proposal() is None


def test_propose_preview_and_confirm(tmp_path, monkeypatch):
    (tmp_path / "web").mkdir()
    target = tmp_path / "web" / "index.html"
    target.write_text("<html><body>old</body></html>", encoding="utf-8")
    srv = _make_server(tmp_path, monkeypatch)

    resp = _call(srv, "propose_ui_variants", {
        "target_file_path": "web/index.html",
        "variants": [_variant(), _variant("variant-2", "Dark", "<html><body>dark</body></html>")],
    })
    text = resp["result"]["content"][0]["text"]
    assert resp["result"]["isError"] is False
    assert "Preview and confirm at: http://127.0.0.1:" in text
    url = text.split("Preview and confirm at: ")[1].strip()

    status, html = _http("GET", url)
    assert status == 200 and "UI Proposals Preview" in html
    status, body = _http("GET", url + "proposal")
    assert status == 200
    proposal = json.loads(body)
    assert proposal["target_file_path"] == "web/index.html"
    assert len(proposal["variants"]) == 2

    got = _call(srv, "get_ui_proposal")
    assert json.loads(got["result"]["content"][0]["text"])["proposal_id"] == proposal["proposal_id"]

    # confirm the second variant through the preview HTTP endpoint
    status, body = _http("POST", url + "confirm", {
        "variant_id": "variant-2", "target_file_path": "web/index.html",
    })
    result = json.loads(body)
    assert status == 200 and result["status"] == "success"
    assert target.read_text(encoding="utf-8") == "<html><body>dark</body></html>"
    backup = tmp_path / result["backup_path"]
    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == "<html><body>old</body></html>"
    assert srv.store.get_proposal() is None
    srv.preview.stop()


def test_apply_guards_and_clear(tmp_path, monkeypatch):
    srv = _make_server(tmp_path, monkeypatch)
    (tmp_path / "data" / "prompts").mkdir(parents=True)
    no_proposal = _call(srv, "apply_ui_variant", {"variant_id": "variant-1"})
    assert no_proposal["result"]["isError"] is True

    # protected prompts dir: propose succeeds (path is inside workspace) but apply fails
    protected = _call(srv, "propose_ui_variants", {
        "target_file_path": "data/prompts/SOUL.md",
        "variants": [_variant(), _variant("variant-2")],
    })
    assert protected["result"]["isError"] is False
    denied = _call(srv, "apply_ui_variant", {"variant_id": "variant-1"})
    assert denied["result"]["isError"] is True
    assert "write-protected" in denied["result"]["content"][0]["text"]

    _call(srv, "clear_ui_proposal")
    assert srv.store.get_proposal() is None

    _call(srv, "propose_ui_variants", {
        "target_file_path": "web/new.html", "variants": [_variant(), _variant("variant-2")],
    })
    mismatch = _call(srv, "apply_ui_variant", {
        "variant_id": "variant-1", "target_file_path": "other.html",
    })
    assert mismatch["result"]["isError"] is True
    unknown = _call(srv, "apply_ui_variant", {"variant_id": "nope"})
    assert unknown["result"]["isError"] is True
    ok = _call(srv, "apply_ui_variant", {"variant_id": "variant-1"})
    result = json.loads(ok["result"]["content"][0]["text"])
    assert result["backup_path"] is None
    assert (tmp_path / "web" / "new.html").read_text(encoding="utf-8").startswith("<html>")
    if srv.preview is not None:
        srv.preview.stop()
