/* Chat transcript rendering and SSE streaming client. */
import {
  $,
  actions,
  api,
  el,
  formatTime,
  openApprovals,
  pretty,
  preview,
  renderMarkdown,
  scrollChat,
  setBusy,
  state,
  t,
  uiLocale,
} from "./core.js";
import {
  ensureSession,
  getClientId,
  postSharedMessage,
} from "./sync.js";

const BRAND_MARK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 4.5 7.5v9L12 21l7.5-4.5v-9L12 3Z"/><path d="m8.5 12 2.4 2.4 4.6-4.8"/></svg>`;

const SUGGESTION_ICONS = {
  clock: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>`,
  calc: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="3.5" width="14" height="17" rx="2.5"/><path d="M8.5 8h7M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 15.5h.01M12 15.5h.01M15.5 15.5h.01"/></svg>`,
  folder: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 7.5A2 2 0 0 1 5.5 5.5h4l2 2h7a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-9Z"/></svg>`,
  note: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5h9l3.5 3.5v13.5H6V3.5Z"/><path d="M9 10h6M9 13.5h6M9 17h4"/></svg>`,
  preview: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="m4.5 17 4.5-4.5 3.5 3.5 3-2.5 4 4"/></svg>`,
  mic: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3.5" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v2.5M8.5 20.5h7"/></svg>`,
};

function brandNode(className) {
  const node = el("div", className);
  node.innerHTML = BRAND_MARK;
  return node;
}

export function removeWelcome() {
  const welcome = document.querySelector(".welcome");
  if (welcome) welcome.remove();
}

export function addUserMessage(text) {
  removeWelcome();
  const root = el("div", "msg user");
  root.appendChild(el("div", "text", text));
  const time = formatTime(new Date().toISOString());
  if (time) root.appendChild(el("div", "msg-meta", time));
  $("#chat").appendChild(root);
  scrollChat(true);
}

function logStatus(kind, isError) {
  if (isError) return "error";
  if (kind === "wait") return "waiting";
  if (kind === "result") return "done";
  if (kind === "note") return "note";
  return "running";
}

export function addLogEntry(bubble, kind, label, payload, isError = false) {
  const line = el("div", `log-line ${kind}${isError ? " error" : ""}`);
  line.dataset.status = logStatus(kind, isError);
  line.dataset.kind = kind || "note";
  const dot = el("span", "log-dot");
  dot.setAttribute("aria-hidden", "true");
  line.appendChild(dot);
  line.appendChild(el("span", "log-name", label));
  if (payload !== undefined && payload !== null && payload !== "") {
    const details = document.createElement("details");
    details.className = "log-details";
    const summary = document.createElement("summary");
    summary.textContent = preview(payload);
    summary.setAttribute("aria-expanded", "false");
    details.addEventListener("toggle", () => {
      summary.setAttribute("aria-expanded", String(details.open));
    });
    details.appendChild(summary);
    details.appendChild(el("pre", null, pretty(payload)));
    line.appendChild(details);
  }
  bubble.log.appendChild(line);
  bubble.refreshSummary();
  scrollChat();
}

export function createAgentBubble() {
  removeWelcome();
  const root = el("div", "msg agent");
  root.appendChild(brandNode("avatar"));

  const body = el("div", "body");

  const details = document.createElement("details");
  details.className = "worklog";
  details.open = true;
  const summary = el("summary", null, t("กำลังทำงาน..."));
  const log = el("div", "worklog-body");
  details.append(summary, log);

  const text = el("div", "text thinking");
  for (let i = 0; i < 3; i += 1) text.appendChild(el("i"));
  text.appendChild(el("span", null, ` ${t("กำลังคิด...")}`));

  const meta = el("div", "msg-meta hidden");
  const copyBtn = el("button", "msg-copy", t("⧉ คัดลอก"));
  copyBtn.type = "button";
  copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(rawText);
      copyBtn.textContent = t("✓ คัดลอกแล้ว");
    } catch {
      copyBtn.textContent = t("คัดลอกไม่ได้");
    }
    window.setTimeout(() => {
      copyBtn.textContent = t("⧉ คัดลอก");
    }, 1200);
  });
  copyBtn.hidden = true;

  body.append(details, text, meta, copyBtn);
  root.appendChild(body);
  $("#chat").appendChild(root);
  scrollChat(true);

  let model = "";
  let streaming = false;
  let queue = "";
  let raf = null;
  let pendingFinal = null;

  const cancelTyping = () => {
    queue = "";
    pendingFinal = null;
    if (raf !== null) {
      cancelAnimationFrame(raf);
      raf = null;
    }
  };

  let rawText = "";

  const paint = () => {
    text.innerHTML = renderMarkdown(rawText) || t("(ไม่มีคำตอบ)");
  };

  const finalizeText = (value) => {
    streaming = false;
    rawText = value === undefined || value === null ? "" : String(value);
    text.className = "text";
    paint();
    copyBtn.hidden = !rawText.trim();
    scrollChat();
  };

  // Reads queued chunks a few characters per frame so even large SSE
  // chunks feel like live typing. Markdown is re-rendered per frame so the
  // text never flashes raw ** or ``` markers.
  const flush = () => {
    if (queue.length > 0) {
      const step = Math.max(1, Math.ceil(queue.length / 20));
      rawText += queue.slice(0, step);
      queue = queue.slice(step);
      paint();
      scrollChat();
      raf = requestAnimationFrame(flush);
      return;
    }
    raf = null;
    if (pendingFinal !== null) {
      const value = pendingFinal;
      pendingFinal = null;
      finalizeText(value);
    }
  };

  const showThinking = () => {
    cancelTyping();
    streaming = false;
    text.className = "text thinking";
    text.replaceChildren();
    for (let i = 0; i < 3; i += 1) text.appendChild(el("i"));
    text.appendChild(el("span", null, ` ${t("กำลังคิด...")}`));
    scrollChat();
  };

  const bubble = {
    root,
    log,
    summary,
    text,
    meta,
    setText(value) {
      cancelTyping();
      root.classList.toggle(
        "has-error",
        typeof value === "string" && value.trimStart().startsWith("❌")
      );
      finalizeText(value);
    },
    // Used by final_answer: let any queued characters finish first.
    setFinalText(value) {
      const content = value === undefined || value === null ? "" : String(value);
      if (raf !== null || queue.length > 0) {
        pendingFinal = content;
        return;
      }
      finalizeText(content);
    },
    appendToken(value) {
      if (!value) return;
      if (!streaming) {
        streaming = true;
        rawText = "";
        text.className = "text streaming";
        text.textContent = "";
      }
      queue += value;
      if (raf === null) raf = requestAnimationFrame(flush);
    },
    showThinking,
    addLog(label, kind = "note", payload) {
      addLogEntry(bubble, kind, label, payload);
    },
    commitStream() {
      const content = (rawText + queue).trim();
      if (streaming && content) {
        addLogEntry(bubble, "note", t("💬 ข้อความระหว่างทำงาน"), content);
      }
      rawText = "";
      showThinking();
    },
    setMeta(value) {
      if (!value) {
        meta.classList.add("hidden");
        return;
      }
      meta.textContent = value;
      meta.classList.remove("hidden");
    },
    setModel(value) {
      model = value || model;
    },
    refreshSummary() {
      const count = log.children.length;
      details.classList.remove("hidden");
      summary.textContent =
        count === 0
          ? t("กำลังทำงาน...")
          : t("รายละเอียดการทำงาน · {count} รายการ", { count });
    },
    finish() {
      details.open = false;
      details.classList.toggle("hidden", log.children.length === 0);
    },
    cancel(value) {
      cancelTyping();
      streaming = false;
      const partial = rawText.trim();
      const content = partial
        ? `${rawText.trimEnd()}\n\n${t("_หยุดโดยผู้ใช้_")}`
        : value || t("_หยุดโดยผู้ใช้_");
      finalizeText(content);
      meta.textContent = t("หยุดโดยผู้ใช้");
      meta.classList.remove("hidden");
      details.open = false;
      details.classList.toggle("hidden", log.children.length === 0);
    },
    get model() {
      return model;
    },
  };
  return bubble;
}

export function renderHistory(messages) {
  const chat = $("#chat");
  chat.replaceChildren();

  const visible = messages.filter(
    (msg) =>
      (msg.role === "user" || msg.role === "assistant") &&
      typeof msg.content === "string" &&
      msg.content.trim().length > 0
  );

  if (visible.length === 0) {
    chat.appendChild(buildWelcome());
    return;
  }

  for (const msg of visible) {
    if (msg.role === "user") {
      const root = el("div", "msg user");
      root.appendChild(el("div", "text", msg.content));
      chat.appendChild(root);
    } else {
      const root = el("div", "msg agent");
      root.appendChild(brandNode("avatar"));
      const body = el("div", "body");
      const text = el("div", "text");
      text.innerHTML = renderMarkdown(msg.content);
      body.appendChild(text);
      root.appendChild(body);
      chat.appendChild(root);
    }
  }
  scrollChat(true);
}

export function buildWelcome() {
  const welcome = el("div", "welcome");
  welcome.appendChild(brandNode("welcome-mark"));
  welcome.appendChild(el("h2", null, t("วันนี้ให้ช่วยอะไรดีครับ")));
  welcome.appendChild(
    el("p", null, t("พิมพ์คำสั่ง แล้ว agent จะคิด ใช้เครื่องมือ และตอบกลับให้"))
  );

  const suggestions = el("div", "suggestions");
  const prompts = [
    { action: "preview", label: "พรีวิว", icon: "preview" },
    { action: "voice", label: "ตั้งค่าเสียง", icon: "mic" },
    {
      prompt: "ช่วยดูว่ามีไฟล์อะไรในโฟลเดอร์นี้บ้าง",
      label: "ดูไฟล์ในโฟลเดอร์",
      icon: "folder",
    },
    {
      prompt: "ช่วยสรุปว่าโปรเจกต์นี้มีอะไรบ้าง",
      label: "สรุปภาพรวมโปรเจกต์",
      icon: "note",
    },
  ];
  for (const item of prompts) {
    const button = el("button");
    button.type = "button";
    if (item.action) button.dataset.action = item.action;
    else button.dataset.prompt = item.prompt;
    const icon = el("span", "suggestion-icon");
    icon.setAttribute("aria-hidden", "true");
    icon.innerHTML = SUGGESTION_ICONS[item.icon] || "";
    const label = el("span", "suggestion-text", t(item.label || item.prompt));
    button.append(icon, label);
    suggestions.appendChild(button);
  }
  welcome.appendChild(suggestions);
  return welcome;
}

// ---------------------------------------------------------------- streaming

function parseFrame(frame) {
  let event = "message";
  const dataLines = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (dataLines.length === 0) return null;
  try {
    return { event, payload: JSON.parse(dataLines.join("\n")) };
  } catch {
    return null;
  }
}

// ------------------------------------------------- shared session sync

let localBubble = null;
let localSessionId = null;
let sharedBubble = null;
let pendingOwnMessages = new Set();
const sharedTurnWaiters = new Map();

function markSharedBusy(value) {
  setBusy(value);
  document.dispatchEvent(new CustomEvent("par:shared-busy"));
}

export function resetSharedView() {
  localBubble = null;
  localSessionId = null;
  sharedBubble = null;
  pendingOwnMessages.clear();
  for (const waiter of sharedTurnWaiters.values()) {
    if (waiter && typeof waiter.resolve === "function") waiter.resolve(null);
  }
  sharedTurnWaiters.clear();
}

function activeSharedBubble(sessionId, create = true) {
  if (!state.sessionId || sessionId !== state.sessionId) return null;
  if (localBubble && localSessionId === sessionId) {
    sharedBubble = localBubble;
    return localBubble;
  }
  if (sharedBubble) return sharedBubble;
  if (state.pendingBubble && !state.busy) {
    sharedBubble = state.pendingBubble;
    return sharedBubble;
  }
  if (!create) return null;
  sharedBubble = createAgentBubble();
  if (!state.busy) markSharedBusy(true);
  return sharedBubble;
}

function finishSharedTurn(envelope, awaiting) {
  const sessionId = envelope.session_id;
  const bubble = activeSharedBubble(sessionId, false);
  if (bubble && awaiting) bubble.finish();
  const waiter = sharedTurnWaiters.get(sessionId);
  if (waiter) {
    sharedTurnWaiters.delete(sessionId);
    if (typeof waiter.resolve === "function") waiter.resolve(envelope);
  }
  localBubble = null;
  localSessionId = null;
  sharedBubble = null;
  if (awaiting) state.pendingBubble = bubble || state.pendingBubble;
  else state.pendingBubble = null;
  markSharedBusy(false);
  if (typeof actions.loadSessions === "function") {
    actions.loadSessions().catch(() => {});
  }
  if (typeof actions.loadApprovals === "function") {
    actions.loadApprovals().catch(() => {});
  }
}

export function handleSharedEvent(envelope) {
  const sessionId = envelope.session_id;
  if (!state.sessionId || sessionId !== state.sessionId) return;
  const name = envelope.event;
  const data = envelope.data || {};
  const payload = { data, step_number: data.step || 0, event_id: envelope.event_id };

  if (name === "user_message") {
    const messageId = data.message_id;
    if (messageId && pendingOwnMessages.has(messageId)) {
      pendingOwnMessages.delete(messageId);
      return;
    }
    addUserMessage(data.content || "");
    return;
  }

  if (name === "approval_resolved") {
    const bubble = state.pendingBubble || activeSharedBubble(sessionId);
    state.pendingBubble = bubble;
    sharedBubble = bubble;
    bubble.addLog(
      t(data.approved ? "✅ อนุมัติแล้ว" : "⛔ ปฏิเสธแล้ว"),
      data.approved ? "run" : "error"
    );
    bubble.setText(
      t(data.approved ? "▶ กำลังทำต่อหลังอนุมัติ..." : "⛔ ปฏิเสธคำสั่งแล้ว กำลังสรุปผล...")
    );
    bubble.setMeta("");
    if (!state.busy) markSharedBusy(true);
    return;
  }

  if (name === "turn_started") {
    voice.setTurnOwner(data.client_id === getClientId());
    const bubble = activeSharedBubble(sessionId);
    if (!bubble) return;
    const model =
      data.model || bubble.model || $("#model-select")?.value || undefined;
    handleAgentEvent(bubble, "run_started", {
      data: { ...data, model },
      step_number: 0,
    });
    return;
  }

  if (name === "token") {
    const bubble = activeSharedBubble(sessionId);
    if (bubble) handleAgentEvent(bubble, "token", payload);
    return;
  }

  if (name === "tool_start") {
    const bubble = activeSharedBubble(sessionId);
    if (bubble) handleAgentEvent(bubble, "tool_call", payload);
    return;
  }

  if (name === "tool_end") {
    const bubble = activeSharedBubble(sessionId);
    if (bubble) handleAgentEvent(bubble, "tool_result", payload);
    return;
  }

  if (name === "approval_required") {
    const bubble = activeSharedBubble(sessionId);
    if (bubble) {
      handleAgentEvent(bubble, "awaiting_approval", payload);
      if (typeof actions.loadApprovals === "function") {
        actions.loadApprovals().catch(() => {});
      }
    }
    return;
  }

  if (name === "turn_complete") {
    const stopReason = data.stop_reason || "complete";
    if (stopReason === "awaiting_approval") {
      finishSharedTurn(envelope, true);
      return;
    }
    const bubble = activeSharedBubble(sessionId, false);
    if (bubble) {
      if (stopReason === "max_steps") {
        handleAgentEvent(bubble, "max_steps", {
          ...payload,
          step_number: data.total_steps,
        });
      } else if (stopReason === "timeout") {
        handleAgentEvent(bubble, "timeout", payload);
      } else if (stopReason === "cancelled") {
        handleAgentEvent(bubble, "cancelled", payload);
      } else {
        handleAgentEvent(bubble, "final_answer", {
          ...payload,
          step_number: data.total_steps,
        });
      }
    }
    finishSharedTurn(envelope, false);
    return;
  }

  if (name === "turn_cancelled") {
    const bubble = activeSharedBubble(sessionId, false);
    if (bubble) handleAgentEvent(bubble, "cancelled", payload);
    finishSharedTurn(envelope, false);
    return;
  }

  if (name === "turn_error") {
    const bubble = activeSharedBubble(sessionId, false);
    if (bubble) handleAgentEvent(bubble, "error", payload);
    finishSharedTurn(envelope, false);
  }
}

export async function streamRun(body, bubble) {
  const sessionId = body.session_id;
  localBubble = bubble && typeof bubble === "object" ? bubble : null;
  localSessionId = sessionId;
  if (localBubble) sharedBubble = localBubble;

  await ensureSession(sessionId);

  const messageId = `msg_${Date.now().toString(36)}${Math.random()
    .toString(36)
    .slice(2, 8)}`;
  pendingOwnMessages.add(messageId);
  const payload = {
    ...body,
    client_id: getClientId(),
    message_id: messageId,
  };
  delete payload.session_id;

  let resolveTurn;
  const turnDone = new Promise((resolve) => {
    resolveTurn = resolve;
  });
  sharedTurnWaiters.set(sessionId, { resolve: resolveTurn });

  try {
    await postSharedMessage(sessionId, payload);
  } catch (error) {
    sharedTurnWaiters.delete(sessionId);
    pendingOwnMessages.delete(messageId);
    localBubble = null;
    localSessionId = null;
    sharedBubble = null;
    throw error;
  }
  return turnDone;
}

export function usageLine(usage, steps) {
  if (!usage) return "";
  const total = usage.total_tokens || 0;
  const stepText = steps ? `${steps} step` : "";
  const tokenText = total ? `${total.toLocaleString(uiLocale())} tokens` : "";
  return [stepText, tokenText].filter(Boolean).join(" · ");
}

import voice from "./voice.js";

export function handleAgentEvent(bubble, eventName, payload) {
  const data = payload.data || {};
  switch (eventName) {
    case "run_started":
      voice.setRunId(data.run_id);
      state.runId = data.run_id;
      bubble.setModel(data.model);
      addLogEntry(
        bubble,
        "run",
        t("▶ เริ่มทำงาน ({model})", { model: data.model || "model" })
      );
      break;
    case "step_started":
      bubble.showThinking();
      addLogEntry(bubble, "step", `— step ${payload.step_number}`);
      break;
    case "token":
      bubble.appendToken(data.text);
      break;
    case "tool_call":
      bubble.commitStream();
      voice.pauseForTool();
      addLogEntry(bubble, "tool", `→ ${data.name}`, data.arguments);
      break;
    case "tool_result":
      addLogEntry(
        bubble,
        "result",
        `← ${data.name}`,
        data.output,
        Boolean(data.is_error)
      );
      if (
        data.name === "open_preview" &&
        !data.is_error &&
        window.PARPreviewApp &&
        typeof window.PARPreviewApp.refresh === "function"
      ) {
        window.PARPreviewApp.refresh({ open: true });
      }
      break;
    case "awaiting_approval":
      state.pendingBubble = bubble;
      voice.abort();
      addLogEntry(
        bubble,
        "wait",
        t("⏸ รออนุมัติ"),
        (data.pending_tool_calls || []).map((c) => c.name).join(", ") || ""
      );
      bubble.setText(t("⏸ หยุดรออนุมัติ — เปิดแผงด้านขวาเพื่อยืนยัน"));
      bubble.setMeta(t("รอการอนุมัติจากพี่โจ"));
      bubble.finish();
      openApprovals();
      break;
    case "final_answer":
      bubble.setFinalText(data.answer);
      voice.finish(data.answer);
      bubble.setMeta(
        [bubble.model, usageLine(data.usage, payload.step_number)]
          .filter(Boolean)
          .join(" · ")
      );
      bubble.finish();
      break;
    case "max_steps":
      bubble.setText(data.answer || t("หยุดเพราะใช้ครบจำนวน step ที่กำหนด"));
      bubble.setMeta(usageLine(data.usage, payload.step_number));
      voice.finish(data.answer);
      bubble.finish();
      break;
    case "cancelled":
      bubble.cancel(data.answer);
      voice.abort();
      break;
    case "timeout":
      bubble.setText(data.answer || t("หมดเวลา"));
      bubble.setMeta(t("หมดเวลา"));
      voice.abort();
      bubble.finish();
      break;
    case "error":
      bubble.root.classList.add("has-error");
      bubble.setText(
        t("❌ เกิดข้อผิดพลาด: {detail}", { detail: data.detail || "unknown error" })
      );
      voice.abort();
      bubble.finish();
      break;
    default:
      break;
  }
}
