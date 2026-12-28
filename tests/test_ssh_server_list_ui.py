"""Static UI contract tests for the SSH server list manage panel."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_nodes_manage_markup_exists():
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    for marker in [
        'id="nodes-manage-btn"',
        'id="nodes-manager"',
        'id="nodes-search"',
        'id="nodes-test-all-btn"',
        'id="nodes-export-btn"',
        'id="nodes-import-file"',
        'id="nodes-select-all"',
        'id="nodes-delete-selected-btn"',
        'id="nodes-manager-list"',
        'id="nodes-summary"',
    ]:
        assert marker in html, marker
    assert html.index("/ui/js/settings_nodes_manage.js") < html.index("/ui/js/settings_custom_nodes.js")
    assert "/ui/js/settings_nodes_manage.js" in html
    assert "/ui/css/nodes_admin.css" in html


def test_nodes_manage_script_wires_existing_api_and_actions():
    js = (ROOT / "web/js/settings_nodes_manage.js").read_text(encoding="utf-8")
    for needle in [
        "/api/agent/workspace/nodes",
        "probe=true",
        "method: \"DELETE\"",
        "method: \"POST\"",
        "PARNodeListManager",
        "copySshCommand",
        "testAll",
        "deleteSelected",
        "exportNodes",
        "importFile",
        "bookmarks",
        "statusTarget",
        "#nodes-status",
        "มีเซิร์ฟเวอร์เดิม {count} รายการจะถูกเขียนทับ ดำเนินการต่อ?",
    ]:
        assert needle in js, needle


def test_import_export_roundtrip_includes_bookmarks_and_confirms_overwrite():
    js = (ROOT / "web/js/settings_nodes_manage.js").read_text(encoding="utf-8")
    assert 'const allowed = ["host", "port", "user", "key", "platform", "role", "bookmarks"];' in js
    assert "conflicts.size" in js
    assert 'window.confirm(' in js


def test_locale_has_new_manager_keys_without_duplicates():
    locale = (ROOT / "web/js/locales/en.js").read_text(encoding="utf-8")
    for key in [
        "พอร์ตเปิด",
        "ทดสอบ TCP เสร็จแล้ว: เปิด {ok} · ไม่ได้ {fail}",
        "มีเซิร์ฟเวอร์เดิม {count} รายการจะถูกเขียนทับ ดำเนินการต่อ?",
        "ตรวจสอบเฉพาะพอร์ต TCP ไม่ได้ตรวจสอบ SSH key หรือสิทธิ์",
    ]:
        assert locale.count(f'"{key}"') == 1, key


def test_settings_custom_nodes_uses_manager_and_summary():
    js = (ROOT / "web/js/settings_custom_nodes.js").read_text(encoding="utf-8")
    assert "window.PARNodeListManager?.init" in js
    assert "reloadMain: loadNodes" in js
    assert "renderSummary" in js
    assert 'id="nodes-manage-btn"' not in js  # markup lives in index.html
    assert 'nodes-summary' in js
    assert "actions.childNodes.length" in js


def test_new_ssh_ui_files_within_line_budget():
    for rel in [
        "web/js/settings_nodes_manage.js",
        "web/js/settings_custom_nodes.js",
        "web/css/nodes_admin.css",
    ]:
        lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
        assert len(lines) < 600, f"{rel} has {len(lines)} lines"
