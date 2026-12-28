"""Tests for UX Pack 1: auto-scaling preview viewport, compact mobile topbar,
rich bilingual dropdown menus, and the web/js/files_ops.js split (<450 lines)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
VIEWPORT_JS = (WEB / "js" / "preview_viewport.js").read_text(encoding="utf-8")
PREVIEW_JS = (WEB / "js" / "preview_app.js").read_text(encoding="utf-8")
INSPECTOR_DOM_JS = (WEB / "js" / "inspector_dom.js").read_text(encoding="utf-8")
WORKSPACE_JS = (WEB / "js" / "workspace.js").read_text(encoding="utf-8")
WORKSPACE_CONTROLS_JS = (WEB / "js" / "workspace_controls.js").read_text(encoding="utf-8")
OPS_JS = (WEB / "js" / "files_ops.js").read_text(encoding="utf-8")
DIALOGS_JS = (WEB / "js" / "files_ops_dialogs.js").read_text(encoding="utf-8")
UX_CSS = (WEB / "css" / "ux_pack1.css").read_text(encoding="utf-8")
EN_JS = (WEB / "js" / "locales" / "en.js").read_text(encoding="utf-8")


def test_preview_viewport_module_contract():
    assert "window.PARPreviewViewport" in VIEWPORT_JS
    for name in ("init", "setDevice", "setScaleMode", "fit", "getState", "destroy"):
        assert f"{name}" in VIEWPORT_JS
    for preset in ("fit", "mobile", "tablet", "desktop"):
        assert f'"{preset}"' in VIEWPORT_JS
    for dims in ("390", "844", "820", "1180", "1280", "800"):
        assert dims in VIEWPORT_JS
    assert "is-fit" in VIEWPORT_JS
    assert "ResizeObserver" in VIEWPORT_JS
    assert "par:preview-viewport-change" in VIEWPORT_JS
    assert "preview-scale-badge" in VIEWPORT_JS
    assert "GUTTER" in VIEWPORT_JS or "24" in VIEWPORT_JS


def test_preview_viewport_script_order_and_controls():
    assert "/ui/js/preview_viewport.js" in INDEX
    assert "/ui/js/preview_app.js" in INDEX
    assert INDEX.index("/ui/js/preview_viewport.js") < INDEX.index("/ui/js/preview_app.js")
    assert 'id="preview-device-fit"' in INDEX
    assert 'id="preview-scale-badge"' in INDEX
    assert 'id="preview-viewport-presets"' in INDEX
    for mode in ("fit", "mobile", "tablet", "desktop"):
        assert f'data-viewport-mode="{mode}"' in INDEX
    assert 'id="preview-device-mobile"' in INDEX
    assert 'id="preview-device-tablet"' in INDEX
    assert 'id="preview-device-desktop"' in INDEX


def test_preview_app_wires_viewport_and_scale_state():
    assert "PARPreviewViewport" in PREVIEW_JS
    assert "getViewportTransformState" in PREVIEW_JS
    for field in ("scale", "deviceWidth", "deviceHeight", "frameRect", "mode"):
        assert field in PREVIEW_JS
    assert "device: \"mobile\"" in PREVIEW_JS
    assert "390" in PREVIEW_JS and "844" in PREVIEW_JS
    assert "820" in PREVIEW_JS and "1180" in PREVIEW_JS
    assert "1280" in PREVIEW_JS and "800" in PREVIEW_JS


def test_inspector_reads_scale_and_refreshes_on_preset_change():
    assert "deviceWidth" in INSPECTOR_DOM_JS
    assert "deviceHeight" in INSPECTOR_DOM_JS
    assert "scale" in INSPECTOR_DOM_JS
    inspector_js = (WEB / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "par:preview-viewport-change" in inspector_js


def test_ux_pack1_css_linked_and_has_mobile_topbar_and_rich_menus():
    assert "/ui/css/ux_pack1.css" in INDEX
    assert "@media (max-width: 560px)" in UX_CSS
    assert "flex-wrap: nowrap" in UX_CSS
    assert "overflow-x: auto" in UX_CSS
    assert ".topbar" in UX_CSS
    assert "preview-viewport-presets" in UX_CSS
    assert "preview-scale-badge" in UX_CSS
    assert ".ux-menu-text" in UX_CSS
    assert ".ux-menu-title" in UX_CSS
    assert ".ux-menu-sub" in UX_CSS
    assert ".ux-menu-icon" in UX_CSS
    assert ".ux-menu-kbd" in UX_CSS
    assert ".attach-item" in UX_CSS
    assert ".workspace-menu-item" in UX_CSS


def test_rich_dropdown_menus_with_bilingual_subtitles():
    attach_start = INDEX.index('id="attach-menu"')
    attach_end = INDEX.index("</div>", INDEX.index("dropdown-note", attach_start))
    attach = INDEX[attach_start:attach_end]
    for cls in ("ux-menu-text", "ux-menu-title", "ux-menu-sub", "ux-menu-icon", "ux-menu-kbd"):
        assert cls in attach
    for item_id in ("attach-file", "attach-open-folder", "attach-open-file"):
        assert f'id="{item_id}"' in attach
    assert "ux-menu-text" in WORKSPACE_CONTROLS_JS
    assert "ux-menu-title" in WORKSPACE_CONTROLS_JS
    assert "ux-menu-sub" in WORKSPACE_CONTROLS_JS
    assert 'sub:' in WORKSPACE_JS or "sub:" in WORKSPACE_JS
    for thai, english in (
        ("พอดีหน้าจอ", "Fit to screen"),
        ("เลือกไฟล์ในโปรเจกต์เพื่อแนบเป็น context", "Pick a file in the project to attach as context"),
        ("ตรวจรีวิว UI และคอมเมนต์บนหน้า", "Review the UI and comment on the page"),
        ("เปิดเว็บในเบราว์เซอร์ของ workspace", "Open a site in the workspace browser"),
        ("เปิดเทอร์มินัลในโปรเจกต์", "Open a terminal in the project"),
        ("เปิดไฟล์และโฟลเดอร์ใน workspace", "Open files and folders in the workspace"),
    ):
        assert f'"{thai}": "{english}"' in EN_JS


def test_files_ops_split_under_450_lines_and_load_order():
    ops_lines = len(OPS_JS.splitlines())
    dialogs_lines = len(DIALOGS_JS.splitlines())
    assert ops_lines < 450, f"files_ops.js has {ops_lines} lines"
    assert dialogs_lines < 450, f"files_ops_dialogs.js has {dialogs_lines} lines"
    assert "window.PARFilesOpsDialogs" in DIALOGS_JS
    assert "PARFilesOpsDialogs.create" in OPS_JS
    assert "window.PARFilesCore" in OPS_JS
    assert "/ui/js/files_ops_dialogs.js" in INDEX
    assert "/ui/js/files_ops.js" in INDEX
    assert INDEX.index("/ui/js/files_ops_dialogs.js") < INDEX.index("/ui/js/files_ops.js")
    assert INDEX.index("/ui/js/files_ops.js") < INDEX.index("/ui/js/files.js")
    # Preserved context-menu behavior expected by the existing explorer tests.
    assert "function goUpDir()" in OPS_JS
    assert "deepestExpandedDir()" in OPS_JS
    assert "syncUpButton();" in OPS_JS
    # Phase 2 scripts remain intact.
    for script in (
        "/ui/js/providers_standard.js",
        "/ui/js/settings_agent_ux.js",
        "/ui/js/providers_ui.js",
        "/ui/js/traces.js",
        "/ui/js/workspace.js",
        "/ui/js/workspace_controls.js",
    ):
        assert script in INDEX
