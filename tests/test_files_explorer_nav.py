"""File explorer: parent-folder back button and desktop right-pinned scrolling column."""
import pathlib

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
OPS = (WEB / "js" / "files_ops.js").read_text(encoding="utf-8")
FILES_JS = (WEB / "js" / "files.js").read_text(encoding="utf-8")
CSS = (WEB / "css" / "workspace_files.css").read_text(encoding="utf-8")
EN = (WEB / "js" / "locales" / "en.js").read_text(encoding="utf-8")


def test_files_up_button_in_explorer_head_and_wired():
    head = INDEX[INDEX.index("files-explorer-head"):INDEX.index("files-explorer-glyph")]
    assert 'id="files-up"' in head
    assert "disabled" in head
    assert 'aria-label="ขึ้นไปโฟลเดอร์ก่อนหน้า"' in head
    assert '"ขึ้นไปโฟลเดอร์ก่อนหน้า": "Go to parent folder"' in EN
    assert '$("#files-up")?.addEventListener("click"' in FILES_JS
    assert "function goUpDir()" in OPS
    assert "deepestExpandedDir()" in OPS
    assert "syncUpButton();" in OPS


def test_tree_rows_scroll_horizontally_instead_of_truncating():
    row = CSS[CSS.index(".files-split .tree-row {"):]
    row = row[:row.index("}")]
    assert "overflow: visible" in row
    assert "width: max-content" in row
    name = CSS[CSS.index(".files-split .tree-name {"):]
    name = name[:name.index("}")]
    assert "text-overflow: clip" in name
    assert "overflow: visible" in name


def test_desktop_file_column_pinned_right():
    media = CSS[CSS.index("@media (min-width: 900px)"):]
    media = media[:media.index("}\n}") + 3]
    assert "flex-direction: row-reverse" in media
    assert "border-left: 1px solid var(--border-soft)" in media
    assert "border-right: 0" in media
