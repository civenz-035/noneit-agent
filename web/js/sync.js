/* Shared API client + live session event stream (multi-client sync). */
import { actions } from "./core.js";

const CLIENT_KEY = "par_client_id";

function loadClientId() {
  let id = "";
  try {
    id = sessionStorage.getItem(CLIENT_KEY) || "";
  } catch {
    id = "";
  }
  if (!id) {
    id = `web-${Math.random().toString(36).slice(2, 10)}`;
    try {
      sessionStorage.setItem(CLIENT_KEY, id);
    } catch {
      /* storage unavailable: per-tab id still works */
    }
  }
  return id;
}

const clientId = loadClientId();

let eventHandler = null;
let attachedSession = null;
let lastEventId = 0;
let generation = 0;
let stopped = true;
let controller = null;
let reconnectDelay = 500;
let lastState = "detached";

export function getClientId() {
  return clientId;
}

export function setSharedHandler(fn) {
  eventHandler = fn;
}

export function getSharedState() {
  return {
    sessionId: attachedSession,
    lastEventId,
    state: lastState,
  };
}

export async function sharedFetch(path, options = {}, _retried = false) {
  const token = localStorage.getItem("par_api_token") || "";
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      ...options,
      headers,
    });
  } catch (error) {
    throw new Error(`เชื่อมต่อเซิร์ฟเวอร์ไม่ได้: ${error.message}`);
  }
  if (response.headers.get("www-authenticate") && !_retried) {
    const ok = await actions.requireAuth();
    if (ok) return sharedFetch(path, options, true);
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    let parsed = null;
    try {
      parsed = await response.json();
      if (parsed && parsed.detail) {
        detail =
          typeof parsed.detail === "string"
            ? parsed.detail
            : parsed.detail.message || JSON.stringify(parsed.detail);
      }
    } catch {
      /* keep status text */
    }
    const error = new Error(detail);
    error.status = response.status;
    error.detail = parsed && parsed.detail ? parsed.detail : null;
    throw error;
  }
  return response;
}

function parseEnvelopeFrame(raw) {
  let event = "message";
  let frameId = null;
  const dataLines = [];
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("id:")) {
      const value = Number.parseInt(line.slice(3).trim(), 10);
      if (!Number.isNaN(value)) frameId = value;
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (dataLines.length === 0) return null;
  let envelope;
  try {
    envelope = JSON.parse(dataLines.join("\n"));
  } catch {
    return null;
  }
  if (!envelope || typeof envelope !== "object") return null;
  if (frameId === null && Number.isInteger(envelope.event_id)) {
    frameId = envelope.event_id;
  }
  return { event, frameId, envelope };
}

async function connectLoop(gen) {
  while (!stopped && gen === generation) {
    controller = new AbortController();
    try {
      lastState = "connecting";
      const url = `/api/shared/sessions/${encodeURIComponent(
        attachedSession
      )}/events?after=${lastEventId}`;
      const response = await sharedFetch(url, {
        method: "GET",
        headers: { Accept: "text/event-stream" },
        signal: controller.signal,
      });
      lastState = "connected";
      reconnectDelay = 500;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (!stopped && gen === generation) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const parsed = parseEnvelopeFrame(frame);
          if (parsed) {
            if (parsed.event === "end") {
              lastState = "ended";
              return;
            }
            const envelope = parsed.envelope;
            const eid =
              typeof envelope.event_id === "number"
                ? envelope.event_id
                : parsed.frameId;
            if (typeof eid === "number" && eid > lastEventId) lastEventId = eid;
            if (eventHandler) {
              try {
                eventHandler(envelope);
              } catch (error) {
                console.error("shared event handler failed", error);
              }
            }
          }
          boundary = buffer.indexOf("\n\n");
        }
      }
      if (!stopped && gen === generation) lastState = "reconnecting";
    } catch (error) {
      if (stopped || gen !== generation) return;
      if (error && (error.status === 400 || error.status === 403 || error.status === 404)) {
        lastState = "error";
        return;
      }
      lastState = "reconnecting";
    }
    if (stopped || gen !== generation) return;
    await new Promise((resolve) => setTimeout(resolve, reconnectDelay));
    reconnectDelay = Math.min(reconnectDelay * 2, 5000);
  }
}

export function detachSession() {
  stopped = true;
  generation += 1;
  if (controller) {
    try {
      controller.abort();
    } catch {
      /* ignore */
    }
    controller = null;
  }
  attachedSession = null;
  lastEventId = 0;
  lastState = "detached";
}

export function attachSessionSnapshot(sessionId, snapshot) {
  detachSession();
  attachedSession = sessionId;
  const active = snapshot && snapshot.active_turn;
  if (active && active.start_event_id) {
    lastEventId = Math.max(0, Number(active.start_event_id) - 1);
  } else {
    lastEventId = Number((snapshot && snapshot.last_event_id) || 0);
  }
  stopped = false;
  const gen = generation;
  connectLoop(gen);
}

export async function getSharedSnapshot(sessionId) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(sessionId)}`
  );
  return response.json();
}

export async function ensureSession(sessionId) {
  if (attachedSession === sessionId && !stopped) {
    return { session_id: sessionId, last_event_id: lastEventId };
  }
  const snapshot = await getSharedSnapshot(sessionId);
  attachSessionSnapshot(sessionId, snapshot);
  return snapshot;
}

export async function postSharedMessage(sessionId, payload) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(sessionId)}/messages`,
    { method: "POST", body: JSON.stringify(payload) }
  );
  return response.json();
}

export async function cancelSharedSession(sessionId) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(sessionId)}/cancel`,
    { method: "POST", body: "{}" }
  );
  return response.json();
}

export async function resolveSharedApproval(sessionId, runId, approved, reason) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(
      sessionId
    )}/approvals/${encodeURIComponent(runId)}`,
    {
      method: "POST",
      body: JSON.stringify({
        approved,
        reason,
        client_id: clientId,
      }),
    }
  );
  return response.json();
}

export async function renameSharedSession(sessionId, title) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    }
  );
  return response.json();
}

export async function updateSharedSession(sessionId, patch) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }
  );
  return response.json();
}

export async function deleteSharedSession(sessionId) {
  const response = await sharedFetch(
    `/api/shared/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" }
  );
  return response.json();
}

export async function listSharedApprovals() {
  const response = await sharedFetch("/api/shared/approvals");
  return response.json();
}

// ---- Cross-session live stream (sidebar + approval badge) ----

const GLOBAL_CURSOR_KEY = "par_global_cursor";
let globalHandler = null;
let globalStopped = true;
let globalGeneration = 0;
let globalController = null;
let globalCursor = loadGlobalCursor();
let globalReconnectDelay = 500;

function loadGlobalCursor() {
  try {
    const raw = sessionStorage.getItem(GLOBAL_CURSOR_KEY);
    const value = Number.parseInt(raw || "", 10);
    return Number.isFinite(value) && value >= 0 ? value : null;
  } catch {
    return null;
  }
}

function saveGlobalCursor(cursor) {
  globalCursor = cursor;
  try {
    sessionStorage.setItem(GLOBAL_CURSOR_KEY, String(cursor));
  } catch {
    /* storage unavailable: cursor still lives in memory */
  }
}

async function globalConnectLoop(gen) {
  while (!globalStopped && gen === globalGeneration) {
    globalController = new AbortController();
    try {
      const query = globalCursor === null ? "" : `?after=${globalCursor}`;
      const response = await sharedFetch(`/api/shared/events${query}`, {
        method: "GET",
        headers: { Accept: "text/event-stream" },
        signal: globalController.signal,
      });
      globalReconnectDelay = 500;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (!globalStopped && gen === globalGeneration) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const parsed = parseEnvelopeFrame(frame);
          if (parsed) {
            if (parsed.event === "end") return;
            const envelope = parsed.envelope;
            const cursor =
              typeof envelope.cursor === "number"
                ? envelope.cursor
                : parsed.frameId;
            if (parsed.event === "resync") {
              if (typeof cursor === "number") saveGlobalCursor(cursor);
              if (globalHandler) {
                try {
                  globalHandler({ ...envelope, event: "resync" });
                } catch (error) {
                  console.error("global event handler failed", error);
                }
              }
              boundary = buffer.indexOf("\n\n");
              continue;
            }
            if (typeof cursor === "number" && cursor > (globalCursor ?? -1)) {
              saveGlobalCursor(cursor);
            }
            if (globalHandler) {
              try {
                globalHandler(envelope);
              } catch (error) {
                console.error("global event handler failed", error);
              }
            }
          }
          boundary = buffer.indexOf("\n\n");
        }
      }
    } catch (error) {
      if (globalStopped || gen !== globalGeneration) return;
      if (error && (error.status === 400 || error.status === 403 || error.status === 404)) {
        return;
      }
    }
    if (globalStopped || gen !== globalGeneration) return;
    await new Promise((resolve) => setTimeout(resolve, globalReconnectDelay));
    globalReconnectDelay = Math.min(globalReconnectDelay * 2, 5000);
  }
}

export function startGlobalStream(handler) {
  globalHandler = handler;
  if (!globalStopped) return;
  globalStopped = false;
  const gen = ++globalGeneration;
  globalConnectLoop(gen);
}

export function stopGlobalStream() {
  globalStopped = true;
  globalGeneration += 1;
  if (globalController) {
    try {
      globalController.abort();
    } catch {
      /* ignore */
    }
    globalController = null;
  }
}

export function resetGlobalStreamCursor() {
  globalCursor = null;
  try {
    sessionStorage.removeItem(GLOBAL_CURSOR_KEY);
  } catch {
    /* ignore */
  }
}
