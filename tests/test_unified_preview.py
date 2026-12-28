"""Regression tests for unified preview (Room 1).

Covers the same-origin session file preview route (local and SSH backends),
the SSH open_preview path, the stacked-empty-card CSS contract, viewport
scaling across app and file preview stages, and PARInspector falling back to
the file preview iframe when no live app URL is running.
"""
import asyncio
from pathlib import Path
import re
import subprocess

from fastapi.testclient import TestClient
import pytest

from app.api.routes import preview_file, workspace_preview
from app.main import app
from app.tools.builtin import OpenPreviewTool
from app.workspace.local_backend import LocalWorkspaceBackend
from app.workspace.protocol import FileStat

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class _FakeSSHBackend:
    kind = "ssh"
    node_id = "termux"
    root_path = "/data/data/com.termux/files/home"
    display_uri = "ssh://termux:/data/data/com.termux/files/home"

    def __init__(self):
        self.dirs = {".", "site", "site/assets"}
        self.files = {
            "site/index.html": b'<html><head><link href="/style.css"></head><body><img src="assets/logo.svg"></body></html>',
            "site/style.css": b"body{color:red}",
            "site/assets/logo.svg": b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        }

    async def is_dir(self, rel):
        norm = "." if rel in ("", ".") else rel.strip("/")
        return norm in self.dirs

    async def stat(self, rel):
        norm = rel.strip("/")
        if norm in self.dirs:
            return FileStat(exists=True, is_dir=True)
        if norm in self.files:
            return FileStat(exists=True, is_file=True, size=len(self.files[norm]))
        return FileStat(exists=False)

    async def read_bytes(self, rel):
        return self.files[rel.strip("/")]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_preview, "AUTOSTART_STORE", tmp_path / "autostart.json")
    monkeypatch.setattr(workspace_preview, "REGISTRY_STORE", tmp_path / "registry.json")
    monkeypatch.setattr(workspace_preview, "_started", {})
    workspace_preview.clear_preview_override()
    with TestClient(app) as test_client:
        yield test_client
    workspace_preview.clear_preview_override()


def _use_backend(monkeypatch, backend):
    monkeypatch.setattr(
        preview_file,
        "resolve_session_backend",
        lambda **kwargs: (backend, None, False),
    )


def test_session_preview_file_serves_local_workspace_same_origin(client, monkeypatch, tmp_path):
    ws = tmp_path / "site"
    (ws / "assets").mkdir(parents=True)
    (ws / "index.html").write_text(
        '<html><head><link href="/style.css"></head><body><img src="assets/logo.svg"></body></html>',
        encoding="utf-8",
    )
    (ws / "style.css").write_text("body{color:red}", encoding="utf-8")
    (ws / "assets" / "logo.svg").write_text("<svg></svg>", encoding="utf-8")
    _use_backend(monkeypatch, LocalWorkspaceBackend(ws))

    page = client.get("/api/preview/session/sess-local/file/index.html")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "charset=utf-8" in page.headers["content-type"]
    assert page.headers["cache-control"] == "no-store"
    assert 'href="/style.css"' not in page.text
    assert "/api/preview/session/sess-local/file/style.css" in page.text
    # Relative asset URLs resolve under the same directory prefix.
    assert 'src="assets/logo.svg"' in page.text

    css = client.get("/api/preview/session/sess-local/file/style.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")

    svg = client.get("/api/preview/session/sess-local/file/assets/logo.svg")
    assert svg.status_code == 200
    assert svg.headers["content-type"].startswith("image/svg+xml")

    assert client.get("/api/preview/session/sess-local/file/missing.html").status_code == 404
    traversal = client.get("/api/preview/session/sess-local/file/%2e%2e%2fsecret.txt")
    assert traversal.status_code in (400, 404)
    sensitive = client.get("/api/preview/session/sess-local/file/.env")
    assert sensitive.status_code in (400, 403)


def test_session_preview_file_serves_ssh_backend_same_origin(client, monkeypatch):
    fake = _FakeSSHBackend()
    _use_backend(monkeypatch, fake)

    page = client.get("/api/preview/session/sess-ssh/file/site/index.html")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["cache-control"] == "no-store"
    assert "/api/preview/session/sess-ssh/file/site/style.css" in page.text
    assert 'href="/style.css"' not in page.text

    css = client.get("/api/preview/session/sess-ssh/file/site/style.css")
    assert css.status_code == 200
    assert css.text == "body{color:red}"

    asset = client.get("/api/preview/session/sess-ssh/file/site/assets/logo.svg")
    assert asset.status_code == 200
    assert asset.headers["content-type"].startswith("image/svg+xml")


def test_open_preview_tool_works_on_ssh_workspace(tmp_path):
    fake = _FakeSSHBackend()
    tool = OpenPreviewTool(workspace_root=tmp_path, workspace_backend=fake)

    result = asyncio.run(tool.run("site/index.html"))
    assert "site/index.html" in result
    assert "Error" not in result
    entry = workspace_preview._preview_override.get(fake.display_uri)
    assert entry is not None
    assert entry["path"] == "site/index.html"
    assert entry["url"].startswith("/api/agent/workspace/preview-static/r/")

    missing = asyncio.run(tool.run("site/nope.html"))
    assert missing.startswith("Error:")
    outside = asyncio.run(tool.run("../secret.txt"))
    assert outside.startswith("Error:")


def test_stacked_empty_card_css_and_switcher_contract():
    css = (WEB / "css" / "ux_pack1.css").read_text(encoding="utf-8")
    assert ".has-file-preview:not(.has-live-app-url)" in css
    assert "#preview-app-empty" in css
    collapsed = re.search(
        r"\.has-file-preview:not\(\.has-live-app-url\):not\(\.show-app-preview\)[^{]*#preview-app-empty[^{]*\{[^}]*display:\s*none",
        css,
        re.S,
    )
    assert collapsed, "collapsed empty card must be hidden via CSS"
    assert ".preview-app-switch" in css
    assert ".show-app-preview .preview-body" in css
    assert "#preview-content .iframe-container" in css

    js = (WEB / "js" / "preview.js").read_text(encoding="utf-8")
    assert 'classList.toggle("has-file-preview"' in js
    assert "syncFilePreviewState(false)" in js
    assert "syncFilePreviewState(true)" in js
    assert "preview-app-switch" in js
    assert 'allow-same-origin' in js
    assert "javascript:" in js  # sanitized before same-origin rendering


def test_viewport_scaling_and_inspector_target_resolution_in_node():
    script = r"""
const fs = require("fs");
const vm = require("vm");
function el(id, rect) {
  const classes = new Set();
  return {
    id,
    hidden: false,
    dataset: {},
    style: {
      props: {},
      set width(v) { this.props.width = v; },
      get width() { return this.props.width || ""; },
      set height(v) { this.props.height = v; },
      get height() { return this.props.height || ""; },
      set transform(v) { this.props.transform = v; },
      get transform() { return this.props.transform || ""; },
      removeProperty(name) { delete this.props[name]; },
    },
    rect,
    classList: {
      add: (...c) => c.forEach((x) => classes.add(x)),
      remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle(c, force) {
        const on = force === undefined ? !classes.has(c) : Boolean(force);
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
      contains: (c) => classes.has(c),
    },
    setAttribute() {},
    addEventListener() {},
    appendChild() {},
    querySelector() { return null; },
    getBoundingClientRect() { return this.rect; },
  };
}
const drawer = el("preview-drawer", { width: 640, height: 800 });
const appViewport = el("preview-app-viewport", { width: 0, height: 0 });
const appFrame = el("preview-app-frame", { width: 0, height: 0 });
const fileViewport = el("file-viewport", { width: 500, height: 600 });
const fileFrame = el("preview-iframe", { width: 500, height: 600 });
const badge = el("preview-scale-badge", { width: 0, height: 0 });
const content = { hidden: false, querySelector: (sel) => (sel === ".iframe-container" ? fileViewport : null) };
const byId = {
  "preview-drawer": drawer,
  "preview-app-viewport": appViewport,
  "preview-app-frame": appFrame,
  "preview-content": content,
  "preview-iframe": fileFrame,
  "preview-scale-badge": badge,
};
const document = {
  getElementById: (id) => byId[id] || null,
  querySelector: (sel) => {
    if (sel === "#preview-app-viewport") return appViewport;
    if (sel === "#preview-app-frame") return appFrame;
    if (sel === "#preview-content .iframe-container") return fileViewport;
    return null;
  },
  querySelectorAll: () => [],
  addEventListener() {},
  dispatchEvent() {},
};
const window = {
  addEventListener() {},
  requestAnimationFrame: (fn) => fn(),
  cancelAnimationFrame() {},
};
const sandbox = {
  window, document, ResizeObserver: undefined,
  CustomEvent: function CustomEvent(type, opts) { this.type = type; this.detail = opts && opts.detail; },
  requestAnimationFrame: (fn) => fn(),
  cancelAnimationFrame() {},
  console,
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.env.VIEWPORT_JS, "utf8"), sandbox);
const api = sandbox.window.PARPreviewViewport;

// File preview active, no live app URL: file iframe is the scaled target.
drawer.classList.add("has-file-preview");
api.init({ viewportEl: appViewport, frameEl: appFrame });
if (appFrame.style.width !== "" && appFrame.style.width !== "100%") throw new Error("app frame should not be scaled while file preview is active");
api.setScaleMode("mobile");
if (fileFrame.style.width !== "390px") throw new Error("file iframe should get mobile width, got " + fileFrame.style.width);
const st = api.getTransformState();
if (st.deviceWidth !== 390 || !(st.scale > 0 && st.scale <= 1)) throw new Error("bad transform state " + JSON.stringify(st));

// Zero-size container must not collapse to 25%.
fileViewport.rect = { width: 0, height: 0 };
api.fit();
const st2 = api.getTransformState();
if (st2.scale !== 1) throw new Error("zero-size viewport must keep scale 1, got " + st2.scale);
if (fileFrame.style.transform) throw new Error("zero-size viewport must reset transform");
if (badge.textContent !== "100%") throw new Error("badge should be 100%, got " + badge.textContent);

// Live app URL active: app frame becomes the target again.
fileViewport.rect = { width: 500, height: 600 };
appViewport.rect = { width: 500, height: 600 };
drawer.classList.add("has-live-app-url");
fileFrame.style.width = "777px";
api.setScaleMode("mobile");
if (appFrame.style.width !== "390px") throw new Error("app frame should be scaled when live app URL is running");
if (fileFrame.style.width !== "777px") throw new Error("inactive file frame must not be touched when app stage is active");
console.log("viewport-ok");
"""
    viewport_js = WEB / "js" / "preview_viewport.js"
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "VIEWPORT_JS": str(viewport_js)},
    )
    assert proc.returncode == 0, proc.stderr
    assert "viewport-ok" in proc.stdout

    inspector_src = (WEB / "js" / "inspector.js").read_text(encoding="utf-8")
    match = re.search(r"function resolvePreviewTarget\(provider\) \{[\s\S]*?\n  \}", inspector_src)
    assert match, "resolvePreviewTarget not found in inspector.js"
    harness = r"""
const resolvePreviewTarget = %s;
const content = { hidden: false };
const appFrame = { id: "preview-app-iframe" };
const fileFrame = { id: "preview-iframe" };
const document = {
  getElementById(id) {
    if (id === "preview-content") return content;
    if (id === "preview-iframe") return fileFrame;
    return null;
  },
};
let liveUrl = "";
const provider = { getIframe: () => appFrame, getUrl: () => liveUrl };
if (resolvePreviewTarget(provider) !== fileFrame) throw new Error("should fall back to file preview iframe");
liveUrl = "http://127.0.0.1:8000/";
if (resolvePreviewTarget(provider) !== appFrame) throw new Error("should use live app iframe when URL is running");
liveUrl = "";
content.hidden = true;
if (resolvePreviewTarget(provider) !== appFrame) throw new Error("should keep app iframe when file preview hidden");
console.log("inspector-ok");
""" % match.group(0)
    proc2 = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
    assert proc2.returncode == 0, proc2.stderr
    assert "inspector-ok" in proc2.stdout
