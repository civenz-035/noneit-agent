"""Regression tests for upstream Workspace Shell Unification.

Verifies:
1. Unified < 900px / >= 900px #workspace-pane visibility and inner drawer neutralization.
2. Dual-controller elimination (PARFiles/PARPreview delegate to PARWorkspace.openTab).
3. Files lifecycle registration in PARFiles.init() and ensureMounted(active) on reload.
4. PARWorkspaceHttp Bearer header + WS token propagation exercised in Node.
5. browser.js session_id discovery query param + /ui/ self-frame guard.
6. Cross-session workspace state reset in files.js on par:session-workspace-change.
"""
from pathlib import Path
import shutil
import subprocess

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
WORKSPACE_JS = (WEB / "js" / "workspace.js").read_text(encoding="utf-8")
CONTROLS_JS = (WEB / "js" / "workspace_controls.js").read_text(encoding="utf-8")
HTTP_JS = (WEB / "js" / "workspace_http.js").read_text(encoding="utf-8")
FILES_JS = (WEB / "js" / "files.js").read_text(encoding="utf-8")
FILES_OPS_JS = (WEB / "js" / "files_ops.js").read_text(encoding="utf-8")
FILES_MENU_JS = (WEB / "js" / "files_context_menu.js").read_text(encoding="utf-8")
PREVIEW_JS = (WEB / "js" / "preview.js").read_text(encoding="utf-8")
PREVIEW_APP_JS = (WEB / "js" / "preview_app.js").read_text(encoding="utf-8")
BROWSER_JS = (WEB / "js" / "browser.js").read_text(encoding="utf-8")
TERMINAL_JS = (WEB / "js" / "terminal.js").read_text(encoding="utf-8")
PICKER_JS = (WEB / "js" / "workspace_picker.js").read_text(encoding="utf-8")
WORKSPACE_CSS = (WEB / "css" / "workspace.css").read_text(encoding="utf-8")
WORKSPACE_FILES_CSS = (WEB / "css" / "workspace_files.css").read_text(encoding="utf-8")


def test_workspace_http_loaded_before_consumers():
    http_pos = INDEX.index("/ui/js/workspace_http.js")
    assert http_pos < INDEX.index("/ui/js/files_ops_dialogs.js")
    assert http_pos < INDEX.index("/ui/js/files_ops.js")
    assert http_pos < INDEX.index("/ui/js/files_context_menu.js")
    assert http_pos < INDEX.index("/ui/js/terminal.js")
    assert http_pos < INDEX.index("/ui/js/workspace_picker.js")
    for src in (FILES_OPS_JS, FILES_MENU_JS, TERMINAL_JS, PICKER_JS, PREVIEW_JS, PREVIEW_APP_JS, BROWSER_JS):
        assert "PARWorkspaceHttp" in src


def test_workspace_http_bearer_ws_token_and_self_ui_guard_in_node():
    node = shutil.which("node")
    assert node, "node is required to exercise PARWorkspaceHttp"
    harness = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");
const store = { par_api_token: "test-token-123" };
const calls = [];
const sandbox = {
  window: { location: { origin: "http://198.51.100.10:8000" } },
  localStorage: { getItem: (k) => store[k] || null },
  fetch: (url, opts) => { calls.push({ url, opts }); return Promise.resolve({ ok: true }); },
  URL,
};
vm.runInNewContext(code, sandbox);
const http = sandbox.window.PARWorkspaceHttp;
if (!http) throw new Error("PARWorkspaceHttp missing");

http.fetch("/api/agent/workspace/tree?path=.", { method: "POST", body: "{}" });
if (calls[0].opts.credentials !== "same-origin") throw new Error("missing credentials");
if (calls[0].opts.headers.Authorization !== "Bearer test-token-123") throw new Error("missing Bearer header");
if (calls[0].opts.headers["Content-Type"] !== "application/json") throw new Error("missing json content-type");

const wsUrl = http.appendWsToken("ws://198.51.100.10:8000/api/agent/workspace/terminal/ws?cols=80&rows=24");
if (!wsUrl.includes("token=test-token-123")) throw new Error("missing ws token: " + wsUrl);
if (http.appendWsToken(wsUrl + "&x=1").split("token=").length !== 2) throw new Error("duplicate token");

const blocked = [
  "",
  "http://198.51.100.10:8000/ui",
  "http://198.51.100.10:8000/ui/",
  "http://198.51.100.10:8000/ui/index.html",
  "/ui/",
  "javascript:alert(1)",
];
for (const u of blocked) {
  if (!http.isSelfUiUrl(u)) throw new Error("expected blocked: " + u);
}
if (http.isSelfUiUrl("http://198.51.100.10:5173/")) throw new Error("unexpected block");
if (http.isSelfUiUrl("/api/agent/workspace/preview-static/index.html")) throw new Error("unexpected block static");

const k = http.workspaceKey({ sessionId: "s1", workspace: { kind: "ssh", node: "n1", root: "/srv/app" } });
if (k !== "s1|ssh|n1|/srv/app") throw new Error("bad workspaceKey: " + k);
console.log("ok");
"""
    res = subprocess.run([node, "-e", harness, str(WEB / "js" / "workspace_http.js")], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr or res.stdout
    assert res.stdout.strip() == "ok"


def test_narrow_and_desktop_css_unification():
    narrow_block = WORKSPACE_CSS[WORKSPACE_CSS.index("@media (max-width: 899px)"):]
    assert "body.workspace-open .workspace-pane" in narrow_block
    assert "position: fixed;" in narrow_block
    assert "height: 100dvh;" in narrow_block
    assert "z-index: 35;" in narrow_block
    assert "display: contents;" not in narrow_block
    assert ".workspace-resizer" in narrow_block
    assert "#workspace-split-toggle" in narrow_block
    assert "#workspace-split-orient" in narrow_block
    assert ".workspace-tabbar {\n    display: flex;\n  }" in narrow_block or ".workspace-tabbar {\r\n    display: flex;\r\n  }" in narrow_block

    # Inner drawer & files-split neutralization applies at ALL viewport widths (before max-width: 899px).
    pre_narrow = WORKSPACE_CSS[:WORKSPACE_CSS.index("@media (max-width: 899px)")]
    assert "body .workspace-pane .drawer" in pre_narrow
    assert "position: static !important;" in pre_narrow
    assert "transform: none !important;" in pre_narrow
    assert "visibility: visible !important;" in pre_narrow
    assert "body .workspace-pane .files-split" in pre_narrow
    assert "#workspace-pane .files-split" in WORKSPACE_FILES_CSS
    assert "position: static;" in WORKSPACE_FILES_CSS


def test_files_lifecycle_registered_in_init_and_mount_on_reload():
    init_pos = FILES_JS.index("init()")
    reg_pos = FILES_JS.index("registerWorkspaceLifecycle();", init_pos)
    assert reg_pos > init_pos
    assert "onMount()" in FILES_JS and "onActivate()" in FILES_JS
    assert '!files.dirs.has("")' in FILES_JS
    assert "editor.layout()" in FILES_JS

    # workspace_controls.js mounts active tab (and slotB in split mode) when state.open on boot.
    init_block = CONTROLS_JS[CONTROLS_JS.index("function init()"):]
    assert "ensureMounted(active)" in init_block
    assert "slotB" in init_block and "ensureMounted(slotB)" in init_block
    assert "openTab," in CONTROLS_JS
    assert "bindCaptureRouting()" in CONTROLS_JS
    assert "handleShellClose" in CONTROLS_JS


def test_single_controller_delegation_and_backdrop_cleanup():
    assert 'window.PARWorkspace.openTab("files")' in FILES_JS
    assert 'window.PARWorkspace.openTab("preview")' in PREVIEW_JS
    assert "fromWorkspace: true" in WORKSPACE_JS
    assert "syncBackdrop()" in WORKSPACE_JS
    assert "if (!mounted.has(id))" in WORKSPACE_JS
    assert "window.innerWidth >= 900 && window.PARWorkspace" not in PREVIEW_APP_JS


def test_browser_session_id_and_self_frame_guard_and_terminal_ws_token():
    assert "session_id=" in BROWSER_JS
    assert "isSelfUiUrl" in BROWSER_JS
    assert "`${window.location.origin}/ui/`" not in BROWSER_JS
    assert "appendWsToken" in TERMINAL_JS


def test_files_resets_stale_state_on_session_workspace_change():
    sync_js = (WEB / "js" / "files_path_sync.js").read_text(encoding="utf-8")
    assert "PARFilesPathSync" in FILES_JS
    assert "handleSessionChange" in FILES_JS
    assert "lastWorkspaceKey" in sync_js
    assert "workspaceKey" in sync_js
    assert "files.view = null" in sync_js
    assert "files.dirty.clear()" in sync_js
    assert "files.mtimes.clear()" in sync_js
    assert "files.expanded.clear()" in sync_js
    assert "disposeEditor" in sync_js
    assert "renderViewer" in sync_js
    assert "loadTree({ force: true })" in sync_js


def test_modified_files_stay_under_600_lines():
    checked = [
        WEB / "js" / "workspace_http.js",
        WEB / "js" / "workspace.js",
        WEB / "js" / "workspace_controls.js",
        WEB / "js" / "workspace_split.js",
        WEB / "js" / "files.js",
        WEB / "js" / "files_ops.js",
        WEB / "js" / "files_context_menu.js",
        WEB / "js" / "preview.js",
        WEB / "js" / "preview_app.js",
        WEB / "js" / "browser.js",
        WEB / "js" / "terminal.js",
        WEB / "js" / "workspace_picker.js",
        WEB / "css" / "workspace.css",
        WEB / "css" / "workspace_files.css",
        Path(__file__),
    ]
    for path in checked:
        count = len(path.read_text(encoding="utf-8").splitlines())
        assert count < 600, f"{path.name} has {count} lines (ceiling is < 600)"
