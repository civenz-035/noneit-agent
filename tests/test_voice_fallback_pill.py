"""Room 2: browser-voice fallback shows a calm, auto-dismissing info pill, not the red error banner."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
VOICE_JS_PATH = WEB / "js" / "voice.js"
VOICE_JS = VOICE_JS_PATH.read_text(encoding="utf-8")
VOICE_TTS_JS = (WEB / "js" / "voice_tts.js").read_text(encoding="utf-8")
VOICE_CSS_PATH = WEB / "css" / "voice_settings.css"
VOICE_CSS = VOICE_CSS_PATH.read_text(encoding="utf-8")
APP_JS = (WEB / "js" / "app.js").read_text(encoding="utf-8")


def test_tts_fallback_uses_info_notice():
    idx = VOICE_TTS_JS.index("เสียงจากเซิร์ฟเวอร์ใช้ไม่ได้")
    call = VOICE_TTS_JS[idx : idx + 260]
    assert 'kind: "info"' in call
    # Fatal errors (e.g. mic permission denied) must still go through the red error path.
    assert 'this.notify(t("ยังไม่ได้อนุญาตไมโครโฟน"), { kind: "info" })' not in (
        (WEB / "js" / "voice_recognition.js").read_text(encoding="utf-8")
    )


def test_info_notice_is_calm_bounded_and_auto_dismisses():
    assert "FALLBACK_NOTICE_MS = 4500" in VOICE_JS
    assert "FALLBACK_NOTICE_MS" in VOICE_JS
    assert "showFallbackNotice" in VOICE_JS
    assert 'kind === "info"' in VOICE_JS
    # Info notices bypass the red error callback wired in app.js.
    notify_start = VOICE_JS.index("notify(message")
    notify_body = VOICE_JS[notify_start : VOICE_JS.index("/** Calm, auto-dismissing pill", notify_start)]
    assert "this.onNotice(message)" in notify_body
    assert notify_body.index("showFallbackNotice") < notify_body.index("this.onNotice(message)")
    # Pill preserves base status classes instead of overwriting them.
    assert 'status.classList.add("info")' in VOICE_JS
    assert 'status.className = "status info"' not in VOICE_JS
    # Snapshot includes text, classes and tooltip, and all three are restored.
    assert "textContent: status.textContent" in VOICE_JS
    assert "className: status.className" in VOICE_JS
    assert 'title: status.getAttribute("title")' in VOICE_JS
    assert "status.textContent = restore.textContent" in VOICE_JS
    assert "status.className = restore.className" in VOICE_JS
    assert "status.removeAttribute(\"title\")" in VOICE_JS
    assert "status.title = restore.title" in VOICE_JS
    assert "this.noticeRestore" in VOICE_JS
    assert "window.setTimeout" in VOICE_JS


def test_language_check_and_exact_labels_and_tooltips():
    assert (
        'window.PARI18n && typeof window.PARI18n.getLang === "function"'
        in VOICE_JS
    )
    assert 'window.PARI18n.getLang()' in VOICE_JS
    assert 'document.documentElement.lang || "th"' in VOICE_JS
    assert '"Using browser voice"' in VOICE_JS
    assert '"ใช้เสียงเบราว์เซอร์"' in VOICE_JS
    assert (
        '"Server audio unavailable — switched to browser voice automatically"'
        in VOICE_JS
    )
    assert '"สลับมาใช้ระบบเสียงของเบราว์เซอร์อัตโนมัติ"' in VOICE_JS
    assert "status.title = tooltip" in VOICE_JS


def test_app_error_wiring_unchanged_for_real_errors():
    assert 'voice.onNotice = (message) => setStatus(message, "error");' in APP_JS


def test_calm_pill_css_is_bounded_and_not_danger():
    idx = VOICE_CSS.index(".status.info")
    block = VOICE_CSS[idx : VOICE_CSS.index("}", idx) + 1]
    assert "var(--info)" in block
    assert "--danger" not in block
    assert "max-width" in block
    assert "overflow: hidden" in block
    assert "white-space: nowrap" in block
    assert "text-overflow: ellipsis" in block


def test_touched_files_stay_under_line_budget():
    for path in (VOICE_JS_PATH, WEB / "js" / "voice_tts.js", VOICE_CSS_PATH):
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        assert line_count < 600, f"{path.relative_to(ROOT)} has {line_count} lines"


def test_fallback_notice_behaviour_in_node():
    script = """
Object.defineProperty(globalThis, "navigator", {
  value: { language: "th-TH" },
  configurable: true,
});
let scheduled = null;
const attrs = {};
const classSet = new Set(["status", "live"]);
const status = {
  textContent: "พร้อม",
  className: "status live",
  classList: {
    add(c) { classSet.add(c); status.className = [...classSet].join(" "); },
    remove(c) { classSet.delete(c); status.className = [...classSet].join(" "); },
    contains(c) { return classSet.has(c); },
  },
  get title() { return attrs.title || ""; },
  set title(v) { attrs.title = String(v); },
  getAttribute(k) { return k in attrs ? attrs[k] : null; },
  setAttribute(k, v) { attrs[k] = String(v); },
  removeAttribute(k) { delete attrs[k]; },
};
const langState = { value: "en" };
globalThis.window = {
  PARI18n: {
    t: (s) => s,
    locale: () => "th-TH",
    get: () => langState.value,
    getLang: () => langState.value,
  },
  addEventListener() {},
  speechSynthesis: undefined,
  setTimeout(fn, ms) { scheduled = { fn, ms }; return 1; },
  clearTimeout() {},
};
globalThis.document = {
  addEventListener() {},
  querySelector(sel) { return sel === "#status" ? status : null; },
  documentElement: { lang: "th" },
  readyState: "loading",
};
const { voice } = await import("./web/js/voice.js");

voice.notify("ignored message", { kind: "info" });
const en = {
  label: status.textContent,
  title: status.title,
  className: status.className,
  ms: scheduled && scheduled.ms,
};
scheduled.fn();
const restored = {
  textContent: status.textContent,
  title: "title" in attrs ? attrs.title : null,
  className: status.className,
  hasTitleAttr: "title" in attrs,
};

attrs.title = "idle tip";
langState.value = "th";
scheduled = null;
voice.notify("ignored message", { kind: "info" });
const th = {
  label: status.textContent,
  title: status.title,
  className: status.className,
  ms: scheduled && scheduled.ms,
};
scheduled.fn();
const restoredTh = {
  textContent: status.textContent,
  title: attrs.title,
  className: status.className,
};

delete window.PARI18n.getLang;
document.documentElement.lang = "en";
voice.notify("ignored message", { kind: "info" });
const fallbackLang = {
  label: status.textContent,
  title: status.title,
};
scheduled.fn();

console.log(JSON.stringify({ en, restored, th, restoredTh, fallbackLang }));
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout.strip().splitlines()[-1])
    assert data["en"] == {
        "label": "Using browser voice",
        "title": "Server audio unavailable — switched to browser voice automatically",
        "className": "status live info",
        "ms": 4500,
    }
    assert data["restored"] == {
        "textContent": "พร้อม",
        "title": None,
        "className": "status live",
        "hasTitleAttr": False,
    }
    assert data["th"] == {
        "label": "ใช้เสียงเบราว์เซอร์",
        "title": "สลับมาใช้ระบบเสียงของเบราว์เซอร์อัตโนมัติ",
        "className": "status live info",
        "ms": 4500,
    }
    assert data["restoredTh"] == {
        "textContent": "พร้อม",
        "title": "idle tip",
        "className": "status live",
    }
    assert data["fallbackLang"] == {
        "label": "Using browser voice",
        "title": "Server audio unavailable — switched to browser voice automatically",
    }
