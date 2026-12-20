/* Session sidebar list, open, restore, delete, and new session. */
import {
  $,
  LAST_SESSION_KEY,
  actions,
  api,
  closeSidebar,
  el,
  formatTime,
  rememberSession,
  setStatus,
  shortId,
  state,
  t,
} from "./core.js";
import {
  attachSessionSnapshot,
  detachSession,
  deleteSharedSession,
  getSharedSnapshot,
} from "./sync.js";
import { resetSharedView } from "./stream.js";

const GROUP_DEFS = [
  { key: "today", label: "วันนี้" },
  { key: "yesterday", label: "เมื่อวาน" },
  { key: "week", label: "7 วันก่อน" },
  { key: "old", label: "เก่า" },
];

let cachedSessions = [];
let searchBound = false;

function startOfDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function groupKey(value) {
  if (!value) return "old";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "old";
  const days = Math.round(
    (startOfDay(new Date()) - startOfDay(date)) / 86400000
  );
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days <= 7) return "week";
  return "old";
}

function sessionTimestamp(session) {
  return session.updated_at || session.created_at || null;
}

function sessionMeta(session) {
  return t("{count} ข้อความ · {time}", {
    count: session.message_count || 0,
    time: formatTime(sessionTimestamp(session)),
  });
}

function matchesQuery(session, query) {
  if (!query) return true;
  const haystack = [
    session.title,
    session.preview,
    session.session_id,
    shortId(session.session_id, 18),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return haystack.includes(query);
}

function sessionWorkspaceBadge(workspace) {
  if (!workspace || !workspace.root) return null;
  const folder = String(workspace.root).replace(/[\\/]+$/, "").split(/[\\/]/).pop() || workspace.root;
  const isRemote = workspace.kind === "ssh" && workspace.node;
  const label = isRemote ? `🌐 ${workspace.node}` : `💻 ${folder}`;
  const badge = el("span", `session-ws-badge${isRemote ? " is-remote" : ""}`, label);
  badge.title = isRemote ? `ssh://${workspace.node}:${workspace.root}` : workspace.root;
  return badge;
}

function buildSessionItem(session) {
  const item = el("li", "session-item");
  if (session.session_id === state.sessionId) item.classList.add("active");

  const open = el("button", "session-open");
  open.type = "button";
  open.appendChild(el("span", "sid", shortId(session.session_id, 18)));
  open.appendChild(el("span", "meta", sessionMeta(session)));
  const wsBadge = sessionWorkspaceBadge(session.workspace);
  if (wsBadge) open.appendChild(wsBadge);
  open.addEventListener("click", () => openSession(session.session_id));

  const remove = el("button", "delete-btn", "×");
  remove.type = "button";
  remove.title = t("ลบเซสชัน");
  remove.setAttribute(
    "aria-label",
    t("ลบเซสชัน {id}", { id: shortId(session.session_id, 18) })
  );
  remove.addEventListener("click", () => deleteSession(session.session_id));

  item.append(open, remove);
  return item;
}

function renderSessions() {
  const list = $("#session-list");
  if (!list) return;
  const query = ($("#session-search")?.value || "").trim().toLowerCase();
  list.replaceChildren();

  if (cachedSessions.length === 0) {
    list.appendChild(el("li", "empty", t("ยังไม่มีเซสชัน")));
    return;
  }

  const visible = cachedSessions.filter((session) =>
    matchesQuery(session, query)
  );
  if (visible.length === 0) {
    list.appendChild(el("li", "empty", t("ไม่พบเซสชันที่ค้นหา")));
    return;
  }

  const grouped = new Map(GROUP_DEFS.map((group) => [group.key, []]));
  for (const session of visible) {
    grouped.get(groupKey(sessionTimestamp(session))).push(session);
  }

  for (const group of GROUP_DEFS) {
    const items = grouped.get(group.key);
    if (!items || items.length === 0) continue;
    list.appendChild(el("li", "session-group-label", t(group.label)));
    for (const session of items) list.appendChild(buildSessionItem(session));
  }
}

function bindSearch() {
  const input = $("#session-search");
  if (!input || searchBound) return;
  searchBound = true;
  input.addEventListener("input", renderSessions);
  input.addEventListener("search", renderSessions);
}

export async function loadSessions() {
  const response = await api("/api/shared/sessions");
  const data = await response.json();
  cachedSessions = Array.isArray(data.sessions) ? data.sessions : [];
  bindSearch();
  renderSessions();
}

export async function openSession(sessionId, silent = false) {
  if (state.busy) return false;
  try {
    const data = await getSharedSnapshot(sessionId);
    resetSharedView();
    state.sessionId = sessionId;
    rememberSession(sessionId);
    $("#session-title").textContent = t("เซสชันเดิม");
    $("#session-id-label").textContent = sessionId;
    actions.renderHistory(data.messages || []);
    if (data.active_turn && typeof actions.onSharedActiveTurn === "function") {
      actions.onSharedActiveTurn(data);
    }
    attachSessionSnapshot(sessionId, data);
    if (window.PARWorkspacePicker) {
      window.PARWorkspacePicker.syncSession(sessionId, data.workspace);
    }
    await loadSessions();
    if (window.innerWidth < 900) closeSidebar();
    return true;
  } catch (error) {
    if (!silent)
      setStatus(t("เปิดเซสชันไม่ได้: {message}", { message: error.message }), "error");
    return false;
  }
}

export async function restoreLastSession() {
  const last = localStorage.getItem(LAST_SESSION_KEY);
  if (!last) return;
  const opened = await openSession(last, true);
  if (!opened) {
    rememberSession(null);
    setStatus(t("พร้อม"), "idle");
  }
}

export async function deleteSession(sessionId) {
  if (!window.confirm(t("ลบเซสชัน {id} ?", { id: shortId(sessionId, 18) }))) return;
  try {
    await deleteSharedSession(sessionId);
    if (state.sessionId === sessionId) detachSession();
    if (state.sessionId === sessionId) newSession();
    await loadSessions();
  } catch (error) {
    setStatus(t("ลบไม่ได้: {message}", { message: error.message }), "error");
  }
}

export function newSession() {
  detachSession();
  resetSharedView();
  state.sessionId = null;
  state.pendingBubble = null;
  rememberSession(null);
  if (window.PARWorkspacePicker) {
    window.PARWorkspacePicker.syncSession(null, null);
  }
  $("#session-title").textContent = t("แชทใหม่");
  $("#session-id-label").textContent = t("ยังไม่ได้ระบุ session");
  $("#chat").replaceChildren(actions.buildWelcome());
  $("#prompt").value = "";
  $("#prompt").focus();
  const search = $("#session-search");
  if (search && search.value) {
    search.value = "";
    renderSessions();
  }
  document
    .querySelectorAll(".session-item.active")
    .forEach((node) => node.classList.remove("active"));
  if (window.innerWidth < 900) closeSidebar();
}

// Re-render group labels and meta lines when the UI language changes.
document.addEventListener("par:langchange", () => {
  if ($("#session-list")) renderSessions();
});
