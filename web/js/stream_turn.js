/* Shared-session turn sync and SSE streaming client for the chat transcript. */
import { $, actions, setBusy, state, t, uiLocale } from "./core.js";
import {
  ensureSession,
  getClientId,
  postSharedMessage,
} from "./sync.js";
import voice from "./voice.js";
import {
  addUserMessage,
  createAgentBubble,
  handleAgentEvent,
} from "./stream.js";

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
    return;
  }

  if (name === "plan_update") {
    const bubble = activeSharedBubble(sessionId, false);
    if (bubble) handleAgentEvent(bubble, "plan_update", payload);
    return;
  }

  if (name === "cost_warning") {
    const bubble = activeSharedBubble(sessionId, false);
    if (bubble) handleAgentEvent(bubble, "cost_warning", payload);
  }

  if (name === "task_output_update") {
    document.dispatchEvent(
      new CustomEvent("par:task-output-update", { detail: envelope.data || {} })
    );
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
