/* Human-in-the-loop approval drawer and resume flow. */
import {
  $,
  actions,
  api,
  closeApprovals,
  el,
  openApprovals,
  pretty,
  setBusy,
  setStatus,
  shortId,
  state,
  t,
} from "./core.js";
import { createAgentBubble, usageLine } from "./stream.js";
import { saveApprovalSetting } from "./settings.js";
import { resolveSharedApproval } from "./sync.js";

function approvalCard(approval) {
  const card = el("div", "approval-card");
  const calls = approval.pending_tool_calls || [];

  for (const call of calls) {
    card.appendChild(el("div", "tool-name", call.name));
    card.appendChild(el("pre", null, pretty(call.arguments)));
  }
  if (calls.length === 0) {
    card.appendChild(el("div", "tool-name", t("รายการรออนุมัติ")));
  }
  card.appendChild(el("div", "run-id", `run ${shortId(approval.run_id, 16)}`));

  const cardActions = el("div", "approval-actions");

  const approve = el("button", "approve", t("อนุมัติ"));
  approve.type = "button";
  approve.addEventListener(
    "click",
    () => decideApproval(approval.run_id, true, approval.session_id)
  );

  const reject = el("button", "reject", t("ปฏิเสธ"));
  reject.type = "button";
  reject.addEventListener(
    "click",
    () => decideApproval(approval.run_id, false, approval.session_id)
  );

  cardActions.append(approve, reject);
  if (state.approvalMode !== "autopilot") {
    const autopilot = el("button", "approve-autopilot", t("อนุมัติ + Auto-pilot"));
    autopilot.type = "button";
    autopilot.addEventListener("click", async () => {
      await saveApprovalSetting("autopilot");
      await decideApproval(approval.run_id, true, approval.session_id);
    });
    cardActions.appendChild(autopilot);
  }
  card.appendChild(cardActions);
  return card;
}

export async function loadApprovals() {
  try {
    const response = await api("/api/agent/approvals");
    const data = await response.json();
    const approvals = data.approvals || [];
    const container = $("#pending-approvals");
    container.replaceChildren();

    $("#approval-count").textContent = String(approvals.length);
    $("#approvals-btn").classList.toggle("hidden", approvals.length === 0);

    if (approvals.length === 0) {
      container.appendChild(el("p", "empty", t("ไม่มีรายการ")));
      if (document.body.classList.contains("approvals-open")) closeApprovals();
      return;
    }
    for (const approval of approvals) {
      container.appendChild(approvalCard(approval));
    }
  } catch (error) {
    $("#pending-approvals").replaceChildren(
      el(
        "p",
        "empty",
        t("โหลดรายการไม่ได้: {message}", { message: error.message })
      )
    );
  }
}

// Resumed runs are blocking (no SSE), so replay their steps into the
// work log once the result comes back.
function renderResultSteps(bubble, result) {
  for (const step of result.steps || []) {
    bubble.addLog(`— step ${step.step_number}`, "step");
    const results = step.tool_results || [];
    for (const call of step.tool_calls || []) {
      bubble.addLog(`→ ${call.name}`, "tool", call.arguments);
      const record = results.find((r) => r.tool_call_id === call.id);
      if (record) {
        bubble.addLog(
          `← ${record.name}`,
          "result",
          record.output,
          Boolean(record.is_error)
        );
      }
    }
  }
}

function resultText(result) {
  if (result.stop_reason === "max_steps") {
    return t("⏹ หยุดเพราะใช้ครบจำนวน step ที่กำหนด — ลองเพิ่ม max step ในเมนูตั้งค่า");
  }
  return result.answer || t("(ไม่มีคำตอบ)");
}

export async function decideApproval(runId, approved, sessionId) {
  if (state.busy) return;
  const targetSession = sessionId || state.sessionId;
  if (!targetSession) {
    setStatus(t("ไม่พบเซสชันของรายการรออนุมัติ"), "error");
    return;
  }
  setBusy(true);

  // Continue inside the bubble that paused, instead of stacking a new one
  // for every approval round. Output arrives through the shared session stream.
  const bubble = state.pendingBubble || createAgentBubble();
  state.pendingBubble = bubble;
  bubble.addLog(
    t(approved ? "✅ อนุมัติแล้ว" : "⛔ ปฏิเสธแล้ว"),
    approved ? "run" : "error"
  );
  bubble.setText(
    t(approved ? "▶ กำลังทำต่อหลังอนุมัติ..." : "⛔ ปฏิเสธคำสั่งแล้ว กำลังสรุปผล...")
  );
  bubble.setMeta("");

  try {
    if (targetSession !== state.sessionId) {
      await actions.openSession(targetSession);
    }
    await resolveSharedApproval(
      targetSession,
      runId,
      approved,
      approved ? null : t("ผู้ใช้ปฏิเสธจาก Web UI")
    );
  } catch (error) {
    bubble.setText(t("❌ อนุมัติไม่สำเร็จ: {message}", { message: error.message }));
    bubble.finish();
    state.pendingBubble = null;
    setBusy(false);
    setStatus(t("อนุมัติไม่สำเร็จ"), "error");
  }
}
