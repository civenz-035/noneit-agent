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
} from "./core.js";

export async function loadSessions() {
  const response = await api("/api/agent/sessions");
  const data = await response.json();
  const list = $("#session-list");
  list.replaceChildren();

  const sessions = data.sessions || [];
  if (sessions.length === 0) {
    list.appendChild(el("li", "empty", "ยังไม่มีเซสชัน"));
    return;
  }

  for (const session of sessions) {
    const item = el("li", "session-item");
    if (session.session_id === state.sessionId) item.classList.add("active");

    const open = el("button", "session-open");
    open.type = "button";
    open.appendChild(el("span", "sid", shortId(session.session_id, 18)));
    open.appendChild(
      el(
        "span",
        "meta",
        `${session.message_count || 0} ข้อความ · ${formatTime(session.updated_at)}`
      )
    );
    open.addEventListener("click", () => openSession(session.session_id));

    const remove = el("button", "delete-btn", "×");
    remove.type = "button";
    remove.title = "ลบเซสชัน";
    remove.addEventListener("click", () => deleteSession(session.session_id));

    item.append(open, remove);
    list.appendChild(item);
  }
}

export async function openSession(sessionId, silent = false) {
  if (state.busy) return false;
  try {
    const response = await api(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}`
    );
    const data = await response.json();
    state.sessionId = sessionId;
    rememberSession(sessionId);
    $("#session-title").textContent = "เซสชันเดิม";
    $("#session-id-label").textContent = sessionId;
    actions.renderHistory(data.messages || []);
    await loadSessions();
    if (window.innerWidth < 900) closeSidebar();
    return true;
  } catch (error) {
    if (!silent) setStatus(`เปิดเซสชันไม่ได้: ${error.message}`, "error");
    return false;
  }
}

export async function restoreLastSession() {
  const last = localStorage.getItem(LAST_SESSION_KEY);
  if (!last) return;
  const opened = await openSession(last, true);
  if (!opened) {
    rememberSession(null);
    setStatus("พร้อม", "idle");
  }
}

export async function deleteSession(sessionId) {
  if (!window.confirm(`ลบเซสชัน ${shortId(sessionId, 18)} ?`)) return;
  try {
    await api(`/api/agent/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    });
    if (state.sessionId === sessionId) newSession();
    await loadSessions();
  } catch (error) {
    setStatus(`ลบไม่ได้: ${error.message}`, "error");
  }
}

export function newSession() {
  state.sessionId = null;
  state.pendingBubble = null;
  rememberSession(null);
  $("#session-title").textContent = "แชทใหม่";
  $("#session-id-label").textContent = "ยังไม่ได้ระบุ session";
  $("#chat").replaceChildren(actions.buildWelcome());
  $("#prompt").value = "";
  $("#prompt").focus();
  document
    .querySelectorAll(".session-item.active")
    .forEach((node) => node.classList.remove("active"));
  if (window.innerWidth < 900) closeSidebar();
}
