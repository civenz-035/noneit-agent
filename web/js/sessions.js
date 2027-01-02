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
  renameSharedSession,
  sharedFetch,
  updateSharedSession,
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

document.addEventListener("par:mode-worker-change", (event) => {
  if (!state.sessionId) return;
  updateSharedSession(state.sessionId, event.detail).catch((error) => {
    setStatus(t("บันทึกโหมด/worker ไม่สำเร็จ: {message}", { message: error.message }), "error");
  });
});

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

function sessionTitle(session) {
  return session.custom_title || session.title || shortId(session.session_id, 18);
}

function sessionMeta(session) {
  return t("{id} · {count} ข้อความ · {time}", {
    id: shortId(session.session_id, 14),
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
  item.dataset.sessionId = session.session_id;
  if (session.session_id === state.sessionId) item.classList.add("active");

  const open = el("button", "session-open");
  open.type = "button";
  open.title = t("ทำต่อ (resume)");
  open.appendChild(el("span", "sid", sessionTitle(session)));
  open.appendChild(el("span", "meta", sessionMeta(session)));
  const wsBadge = sessionWorkspaceBadge(session.workspace);
  if (wsBadge) open.appendChild(wsBadge);
  open.addEventListener("click", () => openSession(session.session_id));

  const rename = el("button", "delete-btn rename-btn", "✎");
  rename.type = "button";
  rename.title = t("เปลี่ยนชื่อเซสชัน");
  rename.setAttribute("aria-label", t("เปลี่ยนชื่อเซสชัน"));
  rename.addEventListener("click", () =>
    openSessionManager(session.session_id)
  );

  const remove = el("button", "delete-btn", "×");
  remove.type = "button";
  remove.title = t("ลบเซสชัน");
  remove.setAttribute(
    "aria-label",
    t("ลบเซสชัน {id}", { id: shortId(session.session_id, 18) })
  );
  remove.addEventListener("click", () => deleteSession(session.session_id));

  item.append(open, rename, remove);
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
    $("#session-title").textContent = data.title || t("เซสชันเดิม");
    $("#session-id-label").textContent = sessionId;
    actions.renderHistory(data.messages || []);
    if (data.active_turn && typeof actions.onSharedActiveTurn === "function") {
      actions.onSharedActiveTurn(data);
    }
    attachSessionSnapshot(sessionId, data);
    if (window.PARComposerMode) {
      window.PARComposerMode.setSession(data.mode, data.worker);
    }
    if (window.PARWorkspacePicker) {
      window.PARWorkspacePicker.syncSession(sessionId, data.workspace);
    }
    document.dispatchEvent(
      new CustomEvent("par:session-change", { detail: { sessionId } })
    );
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
  const requested = new URLSearchParams(window.location.search).get("session");
  const last = requested || localStorage.getItem(LAST_SESSION_KEY);
  if (!last) return;
  const opened = await openSession(last, !requested);
  if (requested && window.history && window.history.replaceState) {
    const url = new URL(window.location.href);
    url.searchParams.delete("session");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }
  if (!opened && !requested) {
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
  if (window.PARComposerMode) window.PARComposerMode.reset();
  if (window.PARWorkspacePicker) {
    window.PARWorkspacePicker.syncSession(null, null);
  }
  document.dispatchEvent(
    new CustomEvent("par:session-change", { detail: { sessionId: null } })
  );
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

function sessionManagerModal() {
  return $("#sessions-modal");
}

async function loadStoragePath() {
  const node = $("#sessions-storage-path");
  if (!node) return;
  try {
    const response = await sharedFetch("/api/shared/status");
    const data = await response.json();
    node.textContent = t("ที่เก็บไฟล์เซสชัน: {path}", {
      path: data.sessions_db || "data/sessions.db",
    });
  } catch (error) {
    node.textContent = "";
  }
}

export async function renameSession(sessionId, title) {
  try {
    const data = await renameSharedSession(sessionId, title);
    if (state.sessionId === sessionId) {
      $("#session-title").textContent = data.title || t("เซสชันเดิม");
    }
    setStatus(t("บันทึกชื่อแล้ว"), "ok");
    await loadSessions();
    renderSessionManager();
    return data;
  } catch (error) {
    setStatus(t("เปลี่ยนชื่อไม่ได้: {message}", { message: error.message }), "error");
    return null;
  }
}

function managerRow(session) {
  const row = el("div", "session-manager-row");
  const input = el("input", "session-manager-input");
  input.type = "text";
  input.name = "session-manager-title";
  input.maxLength = 120;
  input.value = session.custom_title || session.title || "";
  input.placeholder = t("เปลี่ยนชื่อเซสชัน");
  input.setAttribute("aria-label", t("เปลี่ยนชื่อเซสชัน"));

  const meta = el("span", "muted tiny", sessionMeta(session));
  const resize = el("button", "chip-btn", t("บันทึก"));
  resize.type = "button";
  const save = async () => {
    const title = input.value.trim();
    resize.disabled = true;
    try {
      await renameSession(session.session_id, title);
    } finally {
      resize.disabled = false;
    }
  };
  resize.addEventListener("click", save);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      save();
    }
  });

  const resume = el("button", "chip-btn", t("ทำต่อ (resume)"));
  resume.type = "button";
  resume.addEventListener("click", async () => {
    closeSessionManager();
    await openSession(session.session_id);
  });

  const remove = el("button", "chip-btn danger", "×");
  remove.type = "button";
  remove.title = t("ลบเซสชัน");
  remove.addEventListener("click", async () => {
    await deleteSession(session.session_id);
    renderSessionManager();
  });

  const head = el("div", "session-manager-head");
  const titleWrap = el("div", "session-manager-title");
  titleWrap.append(input, meta);
  const actionsRow = el("div", "session-manager-actions");
  actionsRow.append(resume, resize, remove);
  head.append(titleWrap, actionsRow);
  row.appendChild(head);
  return row;
}

function renderSessionManager(focusId = null) {
  const list = $("#session-manager-list");
  if (!list) return;
  list.replaceChildren();
  const sessions = cachedSessions.slice();
  if (state.sessionId && !sessions.some((s) => s.session_id === state.sessionId)) {
    sessions.unshift({
      session_id: state.sessionId,
      title: t("แชทใหม่"),
      custom_title: "",
      message_count: 0,
      updated_at: null,
    });
  }
  if (!sessions.length) {
    list.appendChild(el("p", "muted tiny", t("ยังไม่มีเซสชัน")));
    return;
  }
  for (const session of sessions) {
    const row = managerRow(session);
    list.appendChild(row);
    if (focusId && session.session_id === focusId) {
      row.querySelector("input")?.focus();
    }
  }
}

export async function openSessionManager(focusId = null) {
  const modal = sessionManagerModal();
  if (!modal) return;
  if (!state.sessionId) {
    state.sessionId = `s-${Date.now().toString(36)}`;
    $("#session-id-label").textContent = state.sessionId;
    rememberSession(state.sessionId);
  }
  modal.hidden = false;
  await loadSessions();
  renderSessionManager(focusId);
  loadStoragePath();
}

export function closeSessionManager() {
  const modal = sessionManagerModal();
  if (modal) modal.hidden = true;
}

// Re-render group labels and meta lines when the UI language changes.
document.addEventListener("par:langchange", () => {
  if ($("#session-list")) renderSessions();
  if (sessionManagerModal() && !sessionManagerModal().hidden) {
    loadStoragePath();
    renderSessionManager();
  }
});

function bindSessionManager() {
  const modal = sessionManagerModal();
  if (!modal) return;
  $("#manage-sessions")?.addEventListener("click", () => openSessionManager());
  $("#sessions-modal-close")?.addEventListener("click", closeSessionManager);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeSessionManager();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !modal.hidden) closeSessionManager();
  });
}

bindSessionManager();
