"""Regression tests for Code Zone Phase 2: No-CDN editor, Selection-to-Chat,
open-file rename/delete sync, desktop resizer arrows, and line-budget refactors.
"""
from pathlib import Path
import shutil
import subprocess

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
EDITOR_JS = (WEB / "js" / "editor.js").read_text(encoding="utf-8")
EDITOR_CSS = (WEB / "css" / "editor_highlight.css").read_text(encoding="utf-8")
SEL_CTX_JS = (WEB / "js" / "editor_selection_context.js").read_text(encoding="utf-8")
FILES_JS = (WEB / "js" / "files.js").read_text(encoding="utf-8")
FILES_SYNC_JS = (WEB / "js" / "files_path_sync.js").read_text(encoding="utf-8")
FILES_MENU_JS = (WEB / "js" / "files_context_menu.js").read_text(encoding="utf-8")
FILES_LAYOUT_JS = (WEB / "js" / "files_layout.js").read_text(encoding="utf-8")
PREVIEW_APP_JS = (WEB / "js" / "preview_app.js").read_text(encoding="utf-8")


def test_editor_has_no_external_cdn_and_has_gutter_css():
    assert "cdn.jsdelivr.net" not in EDITOR_JS
    assert "MONACO_BASE" not in EDITOR_JS
    assert "loadMonaco" not in EDITOR_JS
    assert "files-editor-gutter" in EDITOR_JS
    assert "files-editor-gutter" in EDITOR_CSS
    assert "files-editor-code-pane" in EDITOR_CSS
    assert "window.monaco && window.monaco.editor" in EDITOR_JS
    assert "files_path_sync.js" in INDEX
    assert INDEX.index("/ui/js/files_path_sync.js") < INDEX.index("/ui/js/files.js")


def test_editor_indent_outdent_and_textarea_selection_in_node():
    node = shutil.which("node")
    assert node, "node is required to exercise editor helpers"
    harness = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");
const sandbox = {
  window: {},
  document: { documentElement: { dataset: { theme: "dark" } } },
  navigator: { userAgent: "Test" },
};
vm.runInNewContext(code, sandbox);
const ed = sandbox.window.PAREditor;

// Single-cursor Tab
const t1 = ed.computeIndentEdit("abc", 1, 1, false);
if (t1.value !== "a  bc" || t1.selectionStart !== 3 || t1.selectionEnd !== 3) {
  throw new Error("single tab failed: " + JSON.stringify(t1));
}
// Multi-line Tab
const multi = "line1\nline2\nline3";
const t2 = ed.computeIndentEdit(multi, 0, multi.length, false);
if (t2.value !== "  line1\n  line2\n  line3") {
  throw new Error("multi tab failed: " + JSON.stringify(t2));
}
// Multi-line Shift+Tab
const t3 = ed.computeIndentEdit(t2.value, t2.selectionStart, t2.selectionEnd, true);
if (t3.value !== multi) {
  throw new Error("multi shift+tab failed: " + JSON.stringify(t3));
}
// Single-line selection calculation
const s1 = ed.computeTextareaSelection("a\nb\nc\n", 2, 3, "demo.py");
if (!s1 || s1.startLine !== 2 || s1.endLine !== 2 || s1.text !== "b" || s1.language !== "python") {
  throw new Error("s1 failed: " + JSON.stringify(s1));
}
// Multi-line trailing newline excluded
const s2 = ed.computeTextareaSelection("l1\nl2\nl3\n", 0, 6, "app.js");
if (!s2 || s2.startLine !== 1 || s2.endLine !== 2 || s2.text !== "l1\nl2") {
  throw new Error("s2 failed: " + JSON.stringify(s2));
}
console.log("ok");
"""
    res = subprocess.run([node, "-e", harness, str(WEB / "js" / "editor.js")], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr or res.stdout
    assert res.stdout.strip() == "ok"


def test_selection_to_chat_supports_local_editor():
    assert "getSelectionRange" in EDITOR_JS
    assert "onSelectionChange" in EDITOR_JS
    assert "Alt" in EDITOR_JS or "event.altKey" in EDITOR_JS
    assert "onSelectionChange" in SEL_CTX_JS
    assert "getSelectionRange" in SEL_CTX_JS
    assert "sendActiveSelectionToChat" in SEL_CTX_JS
    assert "files-insert-chat" in SEL_CTX_JS
    assert "แนบ L{range}" in SEL_CTX_JS


def test_files_path_sync_rename_and_delete_in_node():
    node = shutil.which("node")
    assert node, "node is required to exercise PARFilesPathSync"
    harness = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");
const sandbox = { window: { location: { origin: "http://198.51.100.10:8000" } }, document: { dispatchEvent() {} } };
vm.runInNewContext(code, sandbox);
const sync = sandbox.window.PARFilesPathSync;

const files = {
  dirty: new Map([["src/a.py", "print(1)"], ["src/sub/b.py", "print(2)"], ["other.py", "ok"]]),
  mtimes: new Map([["src/a.py", 10], ["src/sub/b.py", 20], ["other.py", 30]]),
  expanded: new Set(["src"]),
  view: { path: "src/sub/b.py", name: "b.py", content: "print(2)", isBinary: false, isMd: false },
};
let pathSet = "";
let disposed = false;
let rendered = false;
const ctx = {
  files,
  renderBreadcrumb(p) { pathSet = p; },
  updateLangBadge() {},
  updateHeader() {},
  getEditor: () => ({ setPath(p) { pathSet = p; } }),
  disposeEditor() { disposed = true; },
  renderViewer() { rendered = true; },
  renderTree() {},
};

sync.applyRename("src", "lib", ctx);
if (files.view.path !== "lib/sub/b.py" || pathSet !== "lib/sub/b.py") {
  throw new Error("rename view failed: " + JSON.stringify(files.view));
}
if (!files.dirty.has("lib/a.py") || !files.dirty.has("lib/sub/b.py") || files.dirty.has("src/a.py")) {
  throw new Error("rename dirty failed");
}
if (!files.mtimes.has("lib/sub/b.py") || files.mtimes.get("other.py") !== 30) {
  throw new Error("rename mtimes failed");
}

sync.applyDelete("lib/sub", ctx);
if (files.view !== null || !disposed || !rendered) {
  throw new Error("delete view cleanup failed");
}
if (files.dirty.has("lib/sub/b.py") || !files.dirty.has("lib/a.py")) {
  throw new Error("delete dirty cleanup failed");
}
console.log("ok");
"""
    res = subprocess.run([node, "-e", harness, str(WEB / "js" / "files_path_sync.js")], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr or res.stdout
    assert res.stdout.strip() == "ok"


def test_context_menu_delegates_rename_delete_and_resizer_arrow_direction():
    assert "_applyRename" in FILES_MENU_JS
    assert "_applyDelete" in FILES_MENU_JS
    assert "const treeOnRight = window.innerWidth >= 900;" in FILES_LAYOUT_JS
    assert 'event.key === "ArrowLeft") next = treeOnRight ? state.width + step : state.width - step' in FILES_LAYOUT_JS
    assert 'event.key === "ArrowRight") next = treeOnRight ? state.width - step : state.width + step' in FILES_LAYOUT_JS


def test_phase2_line_budgets():
    files_lines = len(FILES_JS.splitlines())
    sync_lines = len(FILES_SYNC_JS.splitlines())
    preview_lines = len(PREVIEW_APP_JS.splitlines())
    assert files_lines < 520, f"files.js={files_lines}"
    assert sync_lines < 165, f"files_path_sync.js={sync_lines}"
    assert preview_lines < 550, f"preview_app.js={preview_lines}"
    for p in (
        WEB / "js" / "editor.js",
        WEB / "js" / "editor_selection_context.js",
        WEB / "js" / "files_context_menu.js",
        WEB / "js" / "files_layout.js",
        WEB / "css" / "editor_highlight.css",
        Path(__file__),
    ):
        assert len(p.read_text(encoding="utf-8").splitlines()) < 600, p.name
