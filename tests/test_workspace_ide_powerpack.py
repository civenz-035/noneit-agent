"""Workspace IDE powerpack: review tab removal, selection attach, terminal profiles, split pane."""
import re
from pathlib import Path

from app.workspace import terminal_profiles as tp

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
WORKSPACE_JS = (WEB / "js" / "workspace.js").read_text(encoding="utf-8")
CONTROLS_JS = (WEB / "js" / "workspace_controls.js").read_text(encoding="utf-8")
EDITOR_CTX_JS = (WEB / "js" / "editor_selection_context.js").read_text(encoding="utf-8")
SNIPPETS_JS = (WEB / "js" / "composer_snippets.js").read_text(encoding="utf-8")
EDITOR_JS = (WEB / "js" / "editor.js").read_text(encoding="utf-8")
FILES_JS = (WEB / "js" / "files.js").read_text(encoding="utf-8")
TERMINAL_JS = (WEB / "js" / "terminal.js").read_text(encoding="utf-8")
SPLIT_JS = (WEB / "js" / "workspace_split.js").read_text(encoding="utf-8")
SPLIT_CSS = (WEB / "css" / "workspace_split.css").read_text(encoding="utf-8")
EN_JS = (WEB / "js" / "locales" / "en.js").read_text(encoding="utf-8")


def test_ui_review_tab_removed_from_markup_menu_and_persisted_state():
    assert "workspace-panel-review" not in INDEX
    assert "/ui/js/review.js" not in INDEX
    assert "/ui/css/review.css" not in INDEX
    assert 'id="review-close"' not in INDEX
    assert "UI review" not in WORKSPACE_JS
    assert '"review"' not in WORKSPACE_JS.split("const SHORTCUTS")[0]
    assert "SHORTCUTS = { b:" in WORKSPACE_JS
    assert "CTRL ALT R" not in WORKSPACE_JS and "ctrl+alt+r" not in WORKSPACE_JS.lower()
    assert not re.search(r"(?<![a-z])review-close", CONTROLS_JS)
    assert "raw.active" in WORKSPACE_JS
    assert 'raw.active === "review"' in WORKSPACE_JS
    # Workspace tab order still covers the four real tools.
    for tab in ("preview", "files", "approvals", "browser", "terminal"):
        assert f'"{tab}"' in WORKSPACE_JS


def test_preview_and_browser_inspect_remain_intact():
    for marker in (
        'id="preview-inspect"',
        'id="browser-inspect"',
        "/ui/js/inspector.js",
        "/ui/js/inspector_dom.js",
        "/ui/js/preview.js",
        "/ui/js/browser.js",
    ):
        assert marker in INDEX, marker
    assert 'PARInspector.register("browser"' in (WEB / "js" / "browser.js").read_text(encoding="utf-8")
    assert "window.PARInspector" in (WEB / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "PARInspector" in (WEB / "js" / "preview.js").read_text(encoding="utf-8")


def test_selection_attach_action_dynamic_label_and_composer_chip():
    assert "noneit.attachSelectionToChat" in EDITOR_CTX_JS
    for marker in (
        "precondition: \"editorHasSelection\"",
        "contextMenuGroupId: \"navigation\"",
        "contextMenuOrder: 1.1",
        "Alt",
        "KeyL",
        "Shift",
        "onDidChangeCursorSelection",
        "endColumn === 1",
        "แนบ L{range}",
        "แนบเป็น context",
        "attachSnippet",
    ):
        assert marker in EDITOR_CTX_JS, marker
    # Controller hooks required by the selection module.
    assert "onReady(callback)" in EDITOR_JS
    assert "getEditor()" in EDITOR_JS
    assert "readyCallbacks" in EDITOR_JS
    assert "PAREditorSelectionContext" in FILES_JS
    assert ".attach?.(" in FILES_JS
    assert ".detach(" in FILES_JS
    # Snippet chip + serialized outgoing context.
    for marker in (
        "attach-snippet-chip",
        "chipLabel",
        "state.snippets",
        "startLine",
        "endLine",
        "language",
        "attachSnippet",
    ):
        assert marker in SNIPPETS_JS, marker
    assert "attachSnippet" in FILES_JS or "attachSnippet" in EDITOR_CTX_JS
    attachments_js = (WEB / "js" / "composer_attachments.js").read_text(encoding="utf-8")
    assert "PARComposerSnippets" in attachments_js
    assert "snippets" in attachments_js
    assert "getWorkspaceContext" in attachments_js
    assert "snippets" in (WEB / "js" / "composer.js").read_text(encoding="utf-8")
    # Load order: composer before snippets, editor before selection context, both before files.
    composer = INDEX.index("/ui/js/composer.js")
    snippets = INDEX.index("/ui/js/composer_snippets.js")
    editor = INDEX.index("/ui/js/editor.js")
    selection = INDEX.index("/ui/js/editor_selection_context.js")
    files = INDEX.index("/ui/js/files.js")
    assert composer < snippets < editor < selection < files


def test_terminal_profile_dropdown_and_ws_profile_wiring():
    assert 'id="terminal-profile-select"' in INDEX
    assert "โปรไฟล์เชลล์" in INDEX
    assert "/api/agent/workspace/terminal/profiles" in TERMINAL_JS
    assert "profile=" in TERMINAL_JS
    assert "localStorage" in TERMINAL_JS
    assert "terminal-profile-select" in TERMINAL_JS
    assert "restart" in TERMINAL_JS
    route_js = (Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "workspace_terminal.py").read_text(encoding="utf-8")
    assert '"/agent/workspace/terminal/profiles"' in route_js
    assert 'profile_id = (websocket.query_params.get("profile")' in route_js
    assert "build_local_launch" in route_js
    # Window CSS keeps the dropdown compact next to the toolbar actions.
    term_css = (WEB / "css" / "workspace_preview_terminal.css").read_text(encoding="utf-8")
    assert ".terminal-profile-select" in term_css
    assert ".terminal-profile-wrap" in term_css


def test_split_pane_module_and_styles_wiring():
    assert "/ui/js/workspace_split.js" in INDEX
    assert "/ui/css/workspace_split.css" in INDEX
    assert 'id="workspace-split-toggle"' in INDEX
    assert 'id="workspace-split-orient"' in INDEX
    assert INDEX.index("/ui/css/workspace_split.css") < INDEX.index("/ui/js/app.js")
    assert INDEX.index("/ui/js/terminal.js") < INDEX.index("/ui/js/workspace_split.js")
    assert INDEX.index("/ui/js/workspace_split.js") < INDEX.index("/ui/js/app.js")
    for marker in (
        "PARWorkspaceSplit",
        "TOOLS = [\"files\", \"preview\", \"browser\", \"terminal\"]",
        "MIN_RATIO = 0.25",
        "MAX_RATIO = 0.75",
        "MOBILE_MAX = 768",
        "pointerdown",
        "pointermove",
        "pointerup",
        "PARWorkspace?.ensureMounted",
        "PARFiles?._layoutEditor",
        "PARTerminal?.fit",
        "localStorage",
        "dataset.orientation",
        "slotB",
        "defaultSlotB",
        "swap",
    ):
        assert marker in SPLIT_JS, marker
    assert "cloneNode" not in SPLIT_JS
    assert "flex-direction: row" in SPLIT_CSS
    assert "flex-direction: column" in SPLIT_CSS
    assert "max-width: 768px" in SPLIT_CSS
    assert "--accent" in SPLIT_CSS
    # Workspace renders panels through the split module and boots it once.
    assert "PARWorkspaceSplit.sync()" in WORKSPACE_JS
    assert "PARWorkspaceSplit" in CONTROLS_JS
    assert "PARWorkspaceSplit.init()" in CONTROLS_JS
    assert "ensureMounted" in WORKSPACE_JS
    # Split is not allowed to grow past its module budget.
    assert len(SPLIT_JS.splitlines()) < 320
    assert len(SPLIT_CSS.splitlines()) < 200


def test_new_controls_have_english_translations():
    keys = set()
    for match in re.finditer(r'^\s*"((?:[^"\\]|\\.)*)"\s*:', EN_JS, re.MULTILINE):
        keys.add(match.group(1).replace("\\\\", "\\"))
    required = [
        "Open file",
        "แยกแผงทำงาน",
        "สลับแนวนอน/แนวตั้ง",
        "สลับเป็นบน/ล่าง",
        "สลับเป็นซ้าย/ขวา",
        "แผง {slot}",
        "เครื่องมือของแผง {slot}",
        "ลากเพื่อปรับขนาดแผง",
        "เชลล์",
        "โปรไฟล์เชลล์",
        "แนบ L{range}",
        "แนบส่วนที่เลือกเข้าแชท",
        "ส่วนที่เลือกจาก {file} บรรทัด {range}",
        "เอาส่วนที่เลือกออก",
        "ข้อความที่แนบจากตัวแก้ไข:",
    ]
    missing = [key for key in required if key not in keys]
    assert not missing, missing
    for key in required:
        assert tp.ps_quote  # backend module import stays healthy alongside locale audit


def test_profiles_helper_avoids_bare_lf_startup_and_uses_env_for_git_bash():
    assert tp.windows_startup_bytes('cd "C:/Work/demo"').endswith(b"\r")
    assert b"\n" not in tp.windows_startup_bytes('cd "C:/Work/demo"')
    profiles = tp.windows_profiles_from_probe({"git-bash": r"C:\Program Files\Git\bin\bash.exe"})
    argv, env = tp.build_local_launch("git-bash", r"C:\Work\demo", profiles, "windows")
    assert env["CHERE_INVOKING"] == "1"
    assert argv[0].endswith("bash.exe")
