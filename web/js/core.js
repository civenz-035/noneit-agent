/* Shared UI state, DOM helpers, markdown renderer, scroll, chrome, and API client. */

export const $ = (sel) => document.querySelector(sel);

// ---------------------------------------------------------------- i18n
// i18n.js is a classic script loaded in <head>, so window.PARI18n exists
// before any module is evaluated. Fall back to the source string if not.
export function t(text, vars) {
  return window.PARI18n ? window.PARI18n.t(text, vars) : String(text ?? "");
}

export function uiLocale() {
  return window.PARI18n ? window.PARI18n.locale() : "th-TH";
}

export function setLang(lang) {
  if (window.PARI18n) window.PARI18n.set(lang);
}

export function getLang() {
  return window.PARI18n ? window.PARI18n.get() : "th";
}

export const state = {
  sessionId: null,
  busy: false,
  tools: [],
  pendingBubble: null,
  runId: null,
};

// Cross-module callbacks registered during init() to keep module imports acyclic.
export const actions = {
  loadSessions: async () => {},
  loadApprovals: async () => {},
  openSession: async () => false,
  buildWelcome: () => document.createElement("div"),
  renderHistory: () => {},
  requireAuth: async () => false,
};
// Expose actions globally for classic scripts that can't import
window.PARAppCore = window.PARAppCore || {};
window.PARAppCore.actions = actions;

const PREFS_KEY = "par_ui_prefs";
export const LAST_SESSION_KEY = "par_last_session";
export const DEFAULT_MAX_STEPS = 100;
export const MAX_STEPS_LIMIT = 500;

export function clampSteps(raw) {
  const value = Number(raw);
  if (!Number.isFinite(value)) return DEFAULT_MAX_STEPS;
  return Math.min(MAX_STEPS_LIMIT, Math.max(1, Math.round(value)));
}

export function readPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

export function savePref(key, value) {
  const prefs = readPrefs();
  prefs[key] = value;
  localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
}

export function rememberSession(sessionId) {
  if (sessionId) localStorage.setItem(LAST_SESSION_KEY, sessionId);
  else localStorage.removeItem(LAST_SESSION_KEY);
}

export function applyPrefs() {
  const prefs = readPrefs();
  // One-time lift from the old 1–20 ceiling, which was too tight for long tasks.
  if (!prefs.maxStepsV2) {
    if (Number(prefs.maxSteps) >= 20) prefs.maxSteps = DEFAULT_MAX_STEPS;
    prefs.maxStepsV2 = true;
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {
      /* ignore storage quota / privacy errors */
    }
  }
  const maxStepsEl = $("#max-steps");
  if (maxStepsEl && prefs.maxSteps) {
    maxStepsEl.value = clampSteps(prefs.maxSteps);
  }
  const meshEl = $("#enable-mesh");
  if (meshEl && typeof prefs.mesh === "boolean") meshEl.checked = prefs.mesh;
  if (window.innerWidth >= 900 && prefs.sidebarOpen === false) {
    document.body.classList.remove("sidebar-open");
  }
}

// ---------------------------------------------------------------- helpers

export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function shortId(id, len = 14) {
  if (!id) return "-";
  return id.length > len ? `${id.slice(0, len)}…` : id;
}

export function formatTime(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(uiLocale(), {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function preview(value, limit = 90) {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  const flat = (text || "").replace(/\s+/g, " ").trim();
  return flat.length > limit ? `${flat.slice(0, limit)}…` : flat;
}

export function pretty(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  return JSON.stringify(value, null, 2);
}

// Tiny markdown renderer: enough for model output, no CDN, no innerHTML risk
// (everything is escaped before tags are re-inserted).
function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function renderInline(text) {
  let html = escapeHtml(text);
  html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  return html;
}

const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*)$/;
const BULLET_RE = /^\s{0,3}[-*+]\s+(.*)$/;
const NUMBER_RE = /^\s{0,3}\d+[.)]\s+(.*)$/;
const TABLE_ROW_RE = /^\s*\|.*\|\s*$/;
const TABLE_SEP_RE = /^\s*\|?(?:[\s:|]*-[\s:|-]*)\|?\s*$/;

function splitTableRow(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function renderTable(lines, headerIndex) {
  const header = splitTableRow(lines[headerIndex]);
  const rows = [];
  let i = headerIndex + 2; // header + |---| separator
  while (i < lines.length && TABLE_ROW_RE.test(lines[i])) {
    rows.push(splitTableRow(lines[i]));
    i += 1;
  }
  const th = header.map((cell) => `<th>${renderInline(cell)}</th>`).join("");
  const body = rows
    .map((cells) =>
      header
        .map((_, idx) => `<td>${renderInline(cells[idx] ?? "")}</td>`)
        .join("")
    )
    .map((cells) => `<tr>${cells}</tr>`)
    .join("");
  return {
    html: `<div class="md-table-wrap"><table><thead><tr>${th}</tr></thead><tbody>${body}</tbody></table></div>`,
    next: i,
  };
}

// Groups consecutive list lines (blank lines between them allowed) into
// real <ul>/<ol> so the transcript stays compact instead of showing every
// item separated by an empty line.
function renderBlocks(text) {
  const lines = text.split("\n");
  const out = [];
  let orderedCount = 0;
  let i = 0;

  while (i < lines.length) {
    if (
      TABLE_ROW_RE.test(lines[i]) &&
      i + 1 < lines.length &&
      TABLE_SEP_RE.test(lines[i + 1])
    ) {
      const table = renderTable(lines, i);
      out.push(table.html);
      i = table.next;
      continue;
    }

    const heading = lines[i].match(HEADING_RE);
    if (heading) {
      const level = heading[1].length;
      out.push(`<h${level}>${renderInline(heading[2].trim())}</h${level}>`);
      i += 1;
      continue;
    }

    const ordered = NUMBER_RE.test(lines[i]) && !BULLET_RE.test(lines[i]);
    const matcher = ordered ? NUMBER_RE : BULLET_RE;

    if (matcher.test(lines[i])) {
      const items = [];
      while (i < lines.length) {
        const match = lines[i].match(matcher);
        if (match) {
          items.push(`<li>${renderInline(match[1].replace(/\s+$/, ""))}</li>`);
          i += 1;
          continue;
        }
        if (lines[i].trim() === "" && i + 1 < lines.length && matcher.test(lines[i + 1])) {
          i += 1;
          continue;
        }
        break;
      }
      if (ordered) {
        // Models often restart numbering at 1 on every item; number the list
        // sequentially instead and keep counting across paragraphs.
        out.push(`<ol start="${orderedCount + 1}">${items.join("")}</ol>`);
        orderedCount += items.length;
      } else {
        out.push(`<ul>${items.join("")}</ul>`);
      }
      continue;
    }

    out.push(renderInline(lines[i]));
    i += 1;
  }

  return out.join("\n");
}

export function renderMarkdown(raw) {
  if (!raw) return "";
  const segments = String(raw).split("```");
  let html = "";
  for (let i = 0; i < segments.length; i += 1) {
    const segment = segments[i];
    if (i % 2 === 1) {
      // Odd segments are fenced code; an unclosed fence while streaming is
      // still shown as code so the text never jumps around.
      const body = segment.replace(/^[\w+#-]*\n?/, "").replace(/\n$/, "");
      html += `<div class="code-block"><button class="code-copy" type="button" title="${t(
        "คัดลอกโค้ด"
      )}" aria-label="${t("คัดลอกโค้ด")}">⧉</button><pre><code>${escapeHtml(
        body
      )}</code></pre></div>`;
    } else {
      html += renderBlocks(segment);
    }
  }
  return html;
}

export function setStatus(text, kind = "idle") {
  const status = $("#status");
  status.textContent = text;
  status.className = `status ${kind}`;
}

export function setBusy(value) {
  state.busy = value;
  if (!value) state.runId = null;
  $("#send").disabled = value;
  $("#prompt").disabled = value;
  setStatus(t(value ? "กำลังทำงาน..." : "พร้อม"), value ? "busy" : "idle");
}

// ------------------------------------------------------------ chat scroll
// Auto-follow stays on until the reader scrolls up; after that incoming
// tokens never yank the view back to the bottom.

let autoFollow = true;
let ignoreScrollUntil = 0;

export function getAutoFollow() {
  return autoFollow;
}

export function setAutoFollow(value) {
  autoFollow = value;
}

export function getIgnoreScrollUntil() {
  return ignoreScrollUntil;
}

export function distanceFromBottom() {
  const chat = $("#chat");
  return chat.scrollHeight - chat.scrollTop - chat.clientHeight;
}

export function updateScrollHint() {
  const button = $("#scroll-bottom");
  if (button) button.classList.toggle("hidden", distanceFromBottom() < 80);
}

export function scrollChat(force = false) {
  const chat = $("#chat");
  if (force) autoFollow = true;
  if (!autoFollow) {
    updateScrollHint();
    return;
  }
  ignoreScrollUntil = performance.now() + 200;
  chat.scrollTop = chat.scrollHeight;
  updateScrollHint();
}

export async function api(path, options = {}, _retried = false) {
  const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
  const headers = {
    ...(isForm ? {} : { "Content-Type": "application/json" }),
    ...(options.headers || {}),
  };

  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  if (response.status === 401 && !_retried) {
    const ok = await actions.requireAuth();
    if (ok) {
      return api(path, options, true);
    }
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body && body.detail) {
        detail =
          typeof body.detail === "string"
            ? body.detail
            : JSON.stringify(body.detail);
      }
    } catch {
      /* keep the status text */
    }
    throw new Error(detail);
  }
  return response;
}

// ---------------------------------------------------------------- chrome

export function closeMenus() {
  for (const [button, menu] of [["#settings-btn", "#settings-menu"]]) {
    const menuEl = $(menu);
    const btnEl = $(button);
    if (menuEl) menuEl.hidden = true;
    if (btnEl) btnEl.setAttribute("aria-expanded", "false");
  }
}

export function toggleMenu(buttonSel, menuSel) {
  const menu = $(menuSel);
  const willOpen = menu.hidden;
  closeMenus();
  menu.hidden = !willOpen;
  $(buttonSel).setAttribute("aria-expanded", String(willOpen));
}

export function openSidebar() {
  document.body.classList.add("sidebar-open");
  if (window.innerWidth >= 900) savePref("sidebarOpen", true);
  syncBackdrop();
}

export function closeSidebar() {
  document.body.classList.remove("sidebar-open");
  if (window.innerWidth >= 900) savePref("sidebarOpen", false);
  syncBackdrop();
}

export function openApprovals() {
  document.body.classList.add("approvals-open");
  syncBackdrop();
}

export function closeApprovals() {
  document.body.classList.remove("approvals-open");
  syncBackdrop();
}

export function syncBackdrop() {
  const shelfOpen =
    document.body.classList.contains("sidebar-open") &&
    window.innerWidth < 900;
  const drawerOpen =
    document.body.classList.contains("approvals-open") ||
    document.body.classList.contains("traces-open") ||
    document.body.classList.contains("scheduler-open") ||
    document.body.classList.contains("files-open") ||
    document.body.classList.contains("preview-open");
  $("#backdrop").hidden = !(shelfOpen || drawerOpen);
}
