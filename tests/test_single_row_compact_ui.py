"""Regression tests for responsive single-row toolbars and narrow Chat squeeze."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
WORKSPACE_JS = (WEB / "js" / "workspace.js").read_text(encoding="utf-8")
WORKSPACE_CSS = (WEB / "css" / "workspace.css").read_text(encoding="utf-8")
COMPACT_CSS = (WEB / "css" / "compact_single_row.css").read_text(encoding="utf-8")
COMPACT_JS = (WEB / "js" / "compact_bars.js").read_text(encoding="utf-8")


def test_workspace_resize_allows_chat_down_to_268px():
    assert "const CHAT_MIN_WIDTH = 268;" in WORKSPACE_JS
    assert "window.innerWidth - CHAT_MIN_WIDTH" in WORKSPACE_JS
    assert "CHAT_MIN_WIDTH," in WORKSPACE_JS
    assert "max-width: calc(100vw - 268px);" in WORKSPACE_CSS
    assert "max-width: calc(100vw - 268px);" in COMPACT_CSS


def test_compact_stylesheet_and_script_are_linked_in_order():
    assert "/ui/css/compact_single_row.css" in INDEX
    assert "/ui/js/compact_bars.js" in INDEX
    assert INDEX.index("/ui/css/compact_single_row.css") > INDEX.index("/ui/css/workspace.css")
    assert INDEX.index("/ui/css/compact_single_row.css") < INDEX.index("</head>")
    assert INDEX.index("/ui/js/compact_bars.js") < INDEX.index("/ui/js/workspace_picker_helpers.js")


def test_single_row_css_contracts_exist():
    assert "container-name: composer;" in COMPACT_CSS
    assert "container-type: inline-size;" in COMPACT_CSS
    assert "container-name: ws-panel;" in COMPACT_CSS
    assert ".composer-bar," in COMPACT_CSS
    assert "flex-wrap: nowrap;" in COMPACT_CSS
    assert ".browser-bar," in COMPACT_CSS
    assert ".terminal-toolbar" in COMPACT_CSS
    assert "@container composer (max-width: 479px)" in COMPACT_CSS
    assert "@container composer (max-width: 359px)" in COMPACT_CSS
    assert "@container ws-panel (max-width: 359px)" in COMPACT_CSS
    assert "@container ws-panel (max-width: 419px)" in COMPACT_CSS


def test_browser_device_dropdown_and_terminal_tooltip_contracts():
    assert 'class="browser-bar browser-toolbar preview-app-bar"' in INDEX
    for name in ("mobile", "tablet", "desktop"):
        assert f'id="browser-device-{name}"' in INDEX
        assert f'data-device="{name}"' in INDEX
    assert "browser-device-compact" in COMPACT_JS
    assert "browser-device-menu" in COMPACT_JS
    assert "Desktop (1280×800)" in COMPACT_JS
    assert "Tablet (820×1180)" in COMPACT_JS
    assert "Mobile (390×844)" in COMPACT_JS
    assert "syncTerminalTitle" in COMPACT_JS
    assert "status.title = full" in COMPACT_JS


def test_touched_files_stay_under_600_lines_and_compact_limits():
    assert len(COMPACT_CSS.splitlines()) < 280
    assert len(COMPACT_JS.splitlines()) < 160
    checked = [
        WEB / "js" / "workspace.js",
        WEB / "js" / "compact_bars.js",
        WEB / "js" / "browser.js",
        WEB / "js" / "terminal.js",
        WEB / "css" / "workspace.css",
        WEB / "css" / "compact_single_row.css",
        WEB / "css" / "app_composer_voice.css",
        WEB / "css" / "ux_pack1.css",
        WEB / "css" / "workspace_preview_terminal.css",
        Path(__file__),
    ]
    for path in checked:
        count = len(path.read_text(encoding="utf-8").splitlines())
        assert count < 600, f"{path.name} has {count} lines (ceiling is < 600)"
