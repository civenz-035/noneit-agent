"""Local no-CDN syntax highlighter for the Open file editor (Electron CSP safe)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
EDITOR_JS = (WEB / "js" / "editor.js").read_text(encoding="utf-8")
HIGHLIGHT_JS = (WEB / "js" / "editor_highlight.js").read_text(encoding="utf-8")
HIGHLIGHT_CSS = (WEB / "css" / "editor_highlight.css").read_text(encoding="utf-8")
SECURITY_JS = (ROOT / "desktop" / "src" / "lib" / "security-policy.js").read_text(encoding="utf-8")


def test_editor_highlight_loaded_before_editor():
    assert "/ui/css/editor_highlight.css" in INDEX
    hl_idx = INDEX.index("/ui/js/editor_highlight.js")
    ed_idx = INDEX.index("/ui/js/editor.js")
    assert hl_idx < ed_idx


def test_editor_highlight_api_and_electron_guard():
    assert "window.PAREditorHighlight = { highlight }" in HIGHLIGHT_JS
    assert "files-editor-highlight" in EDITOR_JS
    assert "syncHighlight" in EDITOR_JS
    assert "Electron" in EDITOR_JS
    assert "files-editor-highlight" in HIGHLIGHT_CSS
    assert ".tok-keyword" in HIGHLIGHT_CSS
    assert ':root[data-theme="light"]' in HIGHLIGHT_CSS


def test_desktop_csp_stays_strict_without_jsdelivr():
    assert "cdn.jsdelivr.net" not in SECURITY_JS


def test_editor_files_under_line_budget():
    for path in (
        WEB / "js" / "editor.js",
        WEB / "js" / "editor_highlight.js",
        WEB / "css" / "editor_highlight.css",
    ):
        line_count = sum(1 for _ in path.open(encoding="utf-8"))
        assert line_count < 600, f"{path} exceeded 600 lines ({line_count})"
