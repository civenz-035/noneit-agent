/* Phase M1B/M1C: Tasks Tab & Highlight-to-Comment UI.
 * Self-contained module for viewing task output with line numbers,
 * task list sidebar, and text-selection popover for Comment/Quote.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  // State
  let currentSessionId = null;
  let tasks = [];
  let selectedTaskId = null;
  let bound = false;
  let lastSelectionRange = null;
  const taskCache = new Map();

  // Constants
  const STATUS_ICONS = { running: "⏳", completed: "✅", failed: "❌", pending: "⏸" };
  const STATUS_LABELS = {
    running: "กำลังทำงาน", completed: "เสร็จสิ้น", failed: "ล้มเหลว", pending: "รอดำเนินการ"
  };

  function getLineCount(task) {
    if (!task) return 0;
    if (typeof task.output_lines === "number") return task.output_lines;
    if (typeof task.line_count === "number") return task.line_count;
    if (typeof task.output === "string" && task.output) {
      return task.output.split("\n").length;
    }
    return 0;
  }

  function escapeHtml(str) {
    return typeof str !== "string" ? "" : str
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function syncStaticLabels() {
    const copyBtn = $("#task-copy-btn");
    if (copyBtn) copyBtn.textContent = t("คัดลอก");
    const sideHead = document.querySelector(".task-sidebar-head h4");
    if (sideHead) sideHead.textContent = t("รายการ task");
    const quoteBtn = document.querySelector('.task-popover-btn[data-action="quote"]');
    if (quoteBtn) quoteBtn.textContent = t("อ้างอิง");
    const commentBtn = document.querySelector('.task-popover-btn[data-action="comment"]');
    if (commentBtn) commentBtn.textContent = t("คอมเมนต์");
  }

  async function fetchTasks(sessionId) {
    if (!sessionId) return [];
    try {
      const r = await fetch(`/api/agent/sessions/${encodeURIComponent(sessionId)}/tasks`, { credentials: "include" });
      if (!r.ok) return [];
      const data = await r.json();
      return Array.isArray(data.tasks) ? data.tasks : [];
    } catch { return []; }
  }

  async function fetchTask(taskId) {
    if (!taskId) return null;
    try {
      const r = await fetch(`/api/agent/tasks/${encodeURIComponent(taskId)}`, { credentials: "include" });
      return r.ok ? await r.json() : null;
    } catch { return null; }
  }

  function getSelectionLineRange() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) return null;
    const anchor = sel.anchorNode, focus = sel.focusNode;
    if (!anchor || !focus) return null;
    const outputEl = $("#task-output-lines");
    if (!outputEl || !outputEl.contains(anchor) || !outputEl.contains(focus)) return null;

    const findLine = (node) => {
      let el = node.nodeType === Node.TEXT_NODE ? node.parentElement : node;
      while (el && !el.dataset?.line && el !== outputEl) el = el.parentElement;
      return el?.dataset?.line ? el : null;
    };

    const aEl = findLine(anchor), fEl = findLine(focus);
    if (!aEl || !fEl) return null;
    const s = Math.min(+aEl.dataset.line, +fEl.dataset.line);
    const e = Math.max(+aEl.dataset.line, +fEl.dataset.line);
    let text = "";
    if (s === e) {
      text = sel.toString().trim();
    } else {
      const domRange = sel.rangeCount ? sel.getRangeAt(0) : null;
      const lines = [];
      for (let n = s; n <= e; n += 1) {
        const contentEl = outputEl.querySelector(`.task-output-line[data-line="${n}"] .task-line-content`);
        if (!contentEl) continue;
        if (domRange) {
          const lineRange = document.createRange();
          lineRange.selectNodeContents(contentEl);
          if (domRange.compareBoundaryPoints(Range.START_TO_START, lineRange) > 0) {
            lineRange.setStart(domRange.startContainer, domRange.startOffset);
          }
          if (domRange.compareBoundaryPoints(Range.END_TO_END, lineRange) < 0) {
            lineRange.setEnd(domRange.endContainer, domRange.endOffset);
          }
          lines.push(lineRange.toString());
        } else {
          lines.push(contentEl.textContent || "");
        }
      }
      text = lines.join("\n").trim();
    }
    return text ? { startLine: s, endLine: e, selectedText: text } : null;
  }

  function showPopover(x, y) {
    const p = $("#task-popover");
    if (!p) return;
    p.hidden = false;
    const rect = p.getBoundingClientRect();
    const pw = rect.width || 148;
    const ph = rect.height || 38;
    const margin = 8;
    const clampedX = Math.max(margin, Math.min(x, window.innerWidth - pw - margin));
    const clampedY = Math.max(margin, Math.min(y, window.innerHeight - ph - margin));
    p.style.left = `${Math.round(clampedX)}px`;
    p.style.top = `${Math.round(clampedY)}px`;
  }

  function hidePopover() {
    const p = $("#task-popover");
    if (p) p.hidden = true;
  }

  function hideInlineComment() {
    const el = $("#task-inline-comment");
    if (el) { el.hidden = true; el.remove(); }
  }

  function insertToComposer(text) {
    const promptEl = $("#prompt");
    if (!promptEl) return;
    const chatTab = $("#view-tab-chat");
    if (chatTab && !chatTab.classList.contains("is-active")) chatTab.click();
    const cur = promptEl.value || "";
    promptEl.value = cur ? `${cur}\n\n${text}` : text;
    promptEl.focus();
    promptEl.setSelectionRange(promptEl.value.length, promptEl.value.length);
    promptEl.dispatchEvent(new Event("input", { bubbles: true }));
  }

  async function submitComment(quotedBlock, userComment) {
    const full = `${quotedBlock}\n\n${userComment}`;
    const state = window.PARApp?.state;
    if (state?.busy && state?.runId) {
      try {
        const r = await fetch(`/api/agent/runs/${encodeURIComponent(state.runId)}/steer`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ text: full })
        });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          throw new Error(d.detail || "Steer failed");
        }
      } catch (e) { console.error("[task_output_ui] steer error:", e); }
    } else {
      insertToComposer(full);
      const comp = $("#composer");
      if (comp) comp.requestSubmit();
    }
  }

  function renderTaskItem(task) {
    const isSel = task.task_id === selectedTaskId;
    const icon = STATUS_ICONS[task.status] || STATUS_ICONS.pending;
    const label = t(STATUS_LABELS[task.status] || task.status);
    const title = task.title || task.command || `Task ${task.task_id?.slice(0, 8)}`;
    const count = getLineCount(task);

    const item = document.createElement("div");
    item.className = `task-item${isSel ? " is-selected" : ""}`;
    item.dataset.taskId = task.task_id;
    item.setAttribute("role", "button");
    item.tabIndex = 0;
    item.innerHTML = `
      <span class="task-item-status" title="${escapeHtml(label)}">${icon}</span>
      <span class="task-item-title">${escapeHtml(title)}</span>
      <span class="task-item-lines">${count ? String(count) : ""}</span>`;
    item.addEventListener("click", () => selectTask(task.task_id));
    item.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectTask(task.task_id); }
    });
    return item;
  }

  function renderOutput(output) {
    const container = $("#task-output-lines");
    if (!container) return;
    container.replaceChildren();
    const lines = typeof output === "string" && output.length > 0 ? output.split("\n") : [];
    if (!lines.length) {
      container.innerHTML = `<div class="task-output-empty">${t("ยังไม่มีผลลัพธ์")}</div>`;
      return;
    }
    const frag = document.createDocumentFragment();
    lines.forEach((line, i) => {
      const row = document.createElement("div");
      row.className = "task-output-line";
      row.dataset.line = i + 1;
      row.innerHTML = `<span class="task-line-num">${i + 1}</span><span class="task-line-content">${escapeHtml(line) || " "}</span>`;
      frag.appendChild(row);
    });
    container.appendChild(frag);
  }

  async function selectTask(taskId) {
    if (!taskId) return;
    selectedTaskId = taskId;
    hidePopover();
    hideInlineComment();
    document.querySelectorAll(".task-item").forEach((el) => {
      el.classList.toggle("is-selected", el.dataset.taskId === taskId);
    });
    const cached = taskCache.get(taskId);
    if (cached) updateTaskHeader(cached);
    const task = await fetchTask(taskId);
    if (!task) { setStatus(t("โหลด task ไม่ได้"), "error"); return; }
    taskCache.set(taskId, task);
    updateTaskHeader(task);
    renderOutput(task.output || "");
  }

  function updateTaskHeader(task) {
    const titleEl = $("#task-output-title"), statusEl = $("#task-output-status");
    const metaEl = $("#task-output-meta"), cmdEl = $("#task-output-command");
    if (titleEl) titleEl.textContent = task.title || task.command || "Task";
    if (statusEl) {
      const icon = STATUS_ICONS[task.status] || STATUS_ICONS.pending;
      statusEl.textContent = `${icon} ${t(STATUS_LABELS[task.status] || task.status)}`;
      statusEl.className = `task-status-badge task-status-${task.status || "pending"}`;
    }
    if (metaEl) {
      const parts = [];
      const count = getLineCount(task);
      if (count) parts.push(t("{count} บรรทัด", { count }));
      if (task.exit_code != null) parts.push(t("exit: {code}", { code: task.exit_code }));
      if (task.duration_ms) parts.push(`${Math.round(task.duration_ms / 1000)}s`);
      metaEl.textContent = parts.join(" · ");
    }
    if (cmdEl) cmdEl.textContent = task.command || "";
  }

  function setStatus(msg, type = "note") {
    const el = $("#task-status-message");
    if (!el) return;
    el.textContent = msg;
    el.className = `task-status-message task-status-${type}`;
    el.hidden = false;
    setTimeout(() => { if (el.isConnected) el.hidden = true; }, 3000);
  }

  async function copyOutput() {
    const task = selectedTaskId ? taskCache.get(selectedTaskId) : null;
    if (!task?.output) { setStatus(t("คัดลอกไม่ได้"), "error"); return; }
    try { await navigator.clipboard.writeText(task.output); setStatus(t("คัดลอกแล้ว ✓")); }
    catch { setStatus(t("คัดลอกไม่ได้"), "error"); }
  }

  function renderEmpty() {
    const els = ["title", "status", "meta", "command"].map((s) => $(`#task-output-${s}`));
    if (els[0]) els[0].textContent = t("เลือก task เพื่อดูผลลัพธ์");
    if (els[1]) { els[1].textContent = ""; els[1].className = "task-status-badge"; }
    if (els[2]) els[2].textContent = "";
    if (els[3]) els[3].textContent = "";
    const lines = $("#task-output-lines");
    if (lines) lines.innerHTML = `<div class="task-output-empty">${t("ยังไม่มี task ในเซสชันนี้")}</div>`;
  }

  function renderSidebar() {
    const list = $("#task-sidebar-list");
    if (!list) return;
    list.replaceChildren();
    if (!tasks.length) {
      list.innerHTML = `<div class="task-sidebar-empty">${t("ยังไม่มี task")}</div>`;
      return;
    }
    // Backend returns newest-first; preserve order directly.
    tasks.forEach((task) => list.appendChild(renderTaskItem(task)));
  }

  async function refreshTasks(sessionId) {
    if (!sessionId) return;
    tasks = await fetchTasks(sessionId);
    currentSessionId = sessionId;
    renderSidebar();
    if (!selectedTaskId && tasks.length) await selectTask(tasks[0].task_id);
    else if (selectedTaskId) {
      if (tasks.some((item) => item.task_id === selectedTaskId)) await selectTask(selectedTaskId);
      else { selectedTaskId = null; renderEmpty(); }
    } else renderEmpty();
  }

  async function handleTaskOutputUpdate(event) {
    const p = event.detail;
    if (!p?.session_id) return;
    if (currentSessionId && p.session_id !== currentSessionId) return;
    const idx = tasks.findIndex((item) => item.task_id === p.task_id);
    const summary = {
      task_id: p.task_id,
      session_id: p.session_id,
      status: p.status,
      title: p.title,
      command: p.command,
      output_lines: typeof p.output_lines === "number" ? p.output_lines : p.line_count,
    };
    if (idx >= 0) tasks[idx] = { ...tasks[idx], ...summary };
    else tasks.unshift(summary);
    taskCache.delete(p.task_id);
    renderSidebar();
    if (selectedTaskId === p.task_id || (!selectedTaskId && tasks.length === 1)) await selectTask(p.task_id);
  }

  function handleSessionChange(event) {
    const newSid = event.detail?.sessionId;
    if (newSid === currentSessionId) return;
    tasks = []; selectedTaskId = null; taskCache.clear();
    lastSelectionRange = null;
    hidePopover();
    hideInlineComment();
    currentSessionId = newSid;
    if (newSid) refreshTasks(newSid);
    else { renderSidebar(); renderEmpty(); }
  }

  function showInlineComment(range, anchorEl) {
    hideInlineComment();
    const box = document.createElement("div");
    box.id = "task-inline-comment";
    box.className = "task-inline-comment";
    box.innerHTML = `
      <div class="task-comment-header"><span class="task-comment-range">${t("L{start}-{end}", { start: range.startLine, end: range.endLine })}</span></div>
      <textarea class="task-comment-input" placeholder="${t("ถามหรือคอมเมนต์เกี่ยวกับบรรทัดเหล่านี้...")}" rows="2"></textarea>
      <div class="task-comment-actions">
        <button type="button" class="task-comment-cancel chip-btn ghost tiny">${t("ยกเลิก")}</button>
        <button type="button" class="task-comment-send chip-btn tiny">${t("ส่ง")}</button>
      </div>`;
    const container = $("#task-output-container");
    if (container) {
      container.appendChild(box);
      const rect = anchorEl?.getBoundingClientRect();
      const cRect = container.getBoundingClientRect();
      const bRect = box.getBoundingClientRect();
      const pad = 8;
      const bw = bRect.width || 300;
      const bh = bRect.height || 140;
      const rawLeft = (rect ? rect.left - cRect.left : pad);
      const rawTop = (rect ? rect.bottom - cRect.top + 6 : pad);
      const left = Math.max(pad, Math.min(rawLeft, Math.max(pad, cRect.width - bw - pad)));
      const top = Math.max(pad, Math.min(rawTop, Math.max(pad, cRect.height - bh - pad)));
      box.style.left = `${Math.round(left)}px`;
      box.style.top = `${Math.round(top)}px`;
    }
    const ta = box.querySelector(".task-comment-input");
    if (ta) ta.focus();
    box.querySelector(".task-comment-cancel")?.addEventListener("click", () => {
      hideInlineComment(); window.getSelection()?.removeAllRanges();
    });
    box.querySelector(".task-comment-send")?.addEventListener("click", async () => {
      const comment = ta?.value?.trim();
      if (!comment) { ta?.focus(); return; }
      const task = taskCache.get(selectedTaskId);
      const title = task?.title || "Task";
      const quoted = `[${t("Task")}: ${title} (L${range.startLine}-${range.endLine})]\n\`\`\`\n${range.selectedText}\n\`\`\``;
      await submitComment(quoted, comment);
      hideInlineComment(); window.getSelection()?.removeAllRanges();
    });
  }

  function handleSelectionChange() {
    const range = getSelectionLineRange();
    if (!range) { hidePopover(); return; }
    lastSelectionRange = range;
    const sel = window.getSelection();
    if (sel?.rangeCount) {
      const rect = sel.getRangeAt(0).getBoundingClientRect();
      showPopover(rect.left, rect.bottom + 4);
    }
  }

  function handleQuote() {
    const range = getSelectionLineRange() || lastSelectionRange;
    if (!range) return;
    const task = taskCache.get(selectedTaskId);
    const title = task?.title || "Task";
    insertToComposer(`[${t("Task")}: ${title} (L${range.startLine}-${range.endLine})]\n\`\`\`\n${range.selectedText}\n\`\`\``);
    lastSelectionRange = null;
    hidePopover(); window.getSelection()?.removeAllRanges();
  }

  function handleComment() {
    const range = getSelectionLineRange() || lastSelectionRange;
    if (!range) return;
    let anchorEl = document.querySelector(`.task-output-line[data-line="${range.endLine}"]`);
    const sel = window.getSelection();
    if (sel?.rangeCount) {
      const node = sel.getRangeAt(0).endContainer;
      const candidate = node?.nodeType === Node.TEXT_NODE ? node.parentElement : node;
      if (candidate?.closest(".task-output-line")) anchorEl = candidate.closest(".task-output-line");
    }
    showInlineComment(range, anchorEl);
    hidePopover();
  }

  function bindEvents() {
    if (bound) return;
    bound = true;
    $("#task-copy-btn")?.addEventListener("click", copyOutput);
    const popover = $("#task-popover");
    if (popover) {
      // Escape container-type: inline-size containing block so position: fixed uses viewport coords.
      if (popover.parentElement !== document.body) document.body.appendChild(popover);
      popover.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-action]");
        if (!btn) return;
        if (btn.dataset.action === "quote") handleQuote();
        else if (btn.dataset.action === "comment") handleComment();
      });
    }
    const toast = $("#task-status-message");
    if (toast && toast.parentElement !== document.body) document.body.appendChild(toast);
    $("#task-output-lines")?.addEventListener("mouseup", () => {
      setTimeout(handleSelectionChange, 0);
    });
    document.addEventListener("selectionchange", handleSelectionChange);
    document.addEventListener("click", (e) => {
      const p = $("#task-popover");
      if (p && !p.hidden && !e.target.closest(".task-popover, #task-output-lines")) hidePopover();
    });
    document.addEventListener("par:session-change", handleSessionChange);
    document.addEventListener("par:task-output-update", handleTaskOutputUpdate);
    document.addEventListener("par:langchange", () => {
      syncStaticLabels();
      renderSidebar();
      const task = selectedTaskId ? taskCache.get(selectedTaskId) : null;
      if (task) updateTaskHeader(task); else renderEmpty();
    });
  }

  function init(sessionId) {
    bindEvents();
    syncStaticLabels();
    if (sessionId) refreshTasks(sessionId);
    else { renderSidebar(); renderEmpty(); }
  }

  window.PARTaskOutputUI = {
    init, refresh: refreshTasks, selectTask,
    handleTaskOutputUpdate, handleSessionChange
  };
})();
