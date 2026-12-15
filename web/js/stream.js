/* Chat transcript rendering and SSE streaming client. */
import {
  $,
  api,
  el,
  openApprovals,
  pretty,
  preview,
  renderMarkdown,
  scrollChat,
  state,
} from "./core.js";

export function removeWelcome() {
  const welcome = document.querySelector(".welcome");
  if (welcome) welcome.remove();
}

export function addUserMessage(text) {
  removeWelcome();
  const root = el("div", "msg user");
  root.appendChild(el("div", "text", text));
  $("#chat").appendChild(root);
  scrollChat(true);
}

export function addLogEntry(bubble, kind, label, payload, isError = false) {
  const line = el("div", `log-line ${kind}${isError ? " error" : ""}`);
  line.appendChild(el("span", "log-name", label));
  if (payload !== undefined && payload !== null && payload !== "") {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = preview(payload);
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
  root.appendChild(el("div", "avatar", "💘"));

  const body = el("div", "body");

  const details = document.createElement("details");
  details.className = "worklog";
  details.open = true;
  const summary = el("summary", null, "กำลังทำงาน...");
  const log = el("div", "worklog-body");
  details.append(summary, log);

  const text = el("div", "text thinking");
  for (let i = 0; i < 3; i += 1) text.appendChild(el("i"));
  text.appendChild(el("span", null, " กำลังคิด..."));

  const meta = el("div", "msg-meta hidden");
  const copyBtn = el("button", "msg-copy", "⧉ คัดลอก");
  copyBtn.type = "button";
  copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(rawText);
      copyBtn.textContent = "✓ คัดลอกแล้ว";
    } catch {
      copyBtn.textContent = "คัดลอกไม่ได้";
    }
    window.setTimeout(() => {
      copyBtn.textContent = "⧉ คัดลอก";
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
    text.innerHTML = renderMarkdown(rawText) || "(ไม่มีคำตอบ)";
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
    text.appendChild(el("span", null, " กำลังคิด..."));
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
        addLogEntry(bubble, "note", "💬 ข้อความระหว่างทำงาน", content);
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
        count === 0 ? "กำลังทำงาน..." : `รายละเอียดการทำงาน · ${count} รายการ`;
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
        ? `${rawText.trimEnd()}\n\n_หยุดโดยผู้ใช้_`
        : value || "_หยุดโดยผู้ใช้_";
      finalizeText(content);
      meta.textContent = "หยุดโดยผู้ใช้";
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
      root.appendChild(el("div", "avatar", "💘"));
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
  welcome.appendChild(el("div", "welcome-mark", "💘"));
  welcome.appendChild(el("h2", null, "วันนี้ให้ช่วยอะไรดีครับ"));
  welcome.appendChild(
    el("p", null, "พิมพ์คำสั่ง แล้ว agent จะคิด ใช้เครื่องมือ และตอบกลับให้")
  );

  const suggestions = el("div", "suggestions");
  const prompts = [
    "ตอนนี้กี่โมงแล้ว",
    "ช่วยคำนวณ 347 คูณ 29 ให้หน่อย",
    "ช่วยดูว่ามีไฟล์อะไรในโฟลเดอร์นี้บ้าง",
  ];
  for (const prompt of prompts) {
    const button = el("button", null, prompt);
    button.type = "button";
    button.dataset.prompt = prompt;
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

export async function streamRun(body, onEvent) {
  const response = await api("/api/agent/run/stream", {
    method: "POST",
    body: JSON.stringify(body),
  });

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const parsed = parseFrame(frame);
      if (parsed) onEvent(parsed.event, parsed.payload || {});
      boundary = buffer.indexOf("\n\n");
    }
  }
}

export function usageLine(usage, steps) {
  if (!usage) return "";
  const total = usage.total_tokens || 0;
  const stepText = steps ? `${steps} step` : "";
  const tokenText = total ? `${total.toLocaleString("th-TH")} tokens` : "";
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
      addLogEntry(bubble, "run", `▶ เริ่มทำงาน (${data.model || "model"})`);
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
      break;
    case "awaiting_approval":
      state.pendingBubble = bubble;
      voice.abort();
      addLogEntry(
        bubble,
        "wait",
        "⏸ รออนุมัติ",
        (data.pending_tool_calls || []).map((c) => c.name).join(", ") || ""
      );
      bubble.setText("⏸ หยุดรออนุมัติ — เปิดแผงด้านขวาเพื่อยืนยัน");
      bubble.setMeta("รอการอนุมัติจากพี่โจ");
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
      bubble.setText(data.answer || "หยุดเพราะใช้ครบจำนวน step ที่กำหนด");
      bubble.setMeta(usageLine(data.usage, payload.step_number));
      voice.finish(data.answer);
      bubble.finish();
      break;
    case "cancelled":
      bubble.cancel(data.answer);
      voice.abort();
      break;
    case "timeout":
      bubble.setText(data.answer || "หมดเวลา");
      bubble.setMeta("หมดเวลา");
      voice.abort();
      bubble.finish();
      break;
    case "error":
      bubble.setText(`❌ เกิดข้อผิดพลาด: ${data.detail || "unknown error"}`);
      voice.abort();
      bubble.finish();
      break;
    default:
      break;
  }
}
