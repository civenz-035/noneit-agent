"""The app preview frame must never load empty or self-UI (/ui/) URLs.

Runs the real `isBlockedFrameUrl` function extracted from web/js/preview_app.js
in Node so the guard is exercised, not just pattern-matched.
"""
import shutil
import subprocess
from pathlib import Path

WEB_JS = Path(__file__).resolve().parents[1] / "web" / "js"

NODE_HARNESS = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8");
const start = src.indexOf("function isBlockedFrameUrl(url)");
if (start < 0) { console.error("isBlockedFrameUrl not found"); process.exit(2); }
let depth = 0;
let end = -1;
for (let i = src.indexOf("{", start); i < src.length; i++) {
  if (src[i] === "{") depth++;
  else if (src[i] === "}") { depth--; if (depth === 0) { end = i + 1; break; } }
}
if (end < 0) { console.error("unterminated function"); process.exit(2); }
const fn = new Function("window", "return (" + src.slice(start, end) + ");")(
  { location: { origin: "http://127.0.0.1:8000" } }
);
const cases = [
  ["", true],
  ["   ", true],
  [null, true],
  ["about:blank", true],
  ["javascript:alert(1)", true],
  ["http://127.0.0.1:8000/ui/", true],
  ["http://127.0.0.1:8000/ui", true],
  ["http://127.0.0.1:8000/ui/index.html", true],
  ["/ui/", true],
  ["/ui/settings", true],
  ["http://127.0.0.1:8000/app/", false],
  ["/preview/demo", false],
  ["https://example.com/", false],
];
for (const [url, expected] of cases) {
  const got = fn(url);
  if (got !== expected) {
    console.error("mismatch for", JSON.stringify(url), "got", got, "expected", expected);
    process.exit(1);
  }
}
console.log("ok", cases.length);
"""


def test_is_blocked_frame_url_rejects_empty_and_self_ui():
    node = shutil.which("node")
    assert node, "node is required to exercise the preview frame guard"
    result = subprocess.run(
        [node, "-e", NODE_HARNESS, str(WEB_JS / "preview_app.js")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok 13"


def test_show_app_and_reload_use_the_guard():
    source = (WEB_JS / "preview_app.js").read_text(encoding="utf-8")
    show_app = source.index("function showApp(url)")
    assert "if (isBlockedFrameUrl(url))" in source[show_app:show_app + 200]
    reload_fn = source.index("function reload()")
    assert "!isBlockedFrameUrl(state.appUrl)" in source[reload_fn:reload_fn + 300]


def test_session_manager_input_has_name_and_aria_label():
    source = (WEB_JS / "sessions.js").read_text(encoding="utf-8")
    row = source.index("function managerRow(session)")
    block = source[row:row + 800]
    assert 'input.name = "session-manager-title"' in block
    assert "aria-label" in block
