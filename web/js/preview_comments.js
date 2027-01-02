/* Phase M2A: Visual Element Commenting on Preview. */
(() => {
  "use strict";
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  let pickerMode = false;
  let drafts = [];
  let hoverOverlay = null;
  let hoverLabel = null;
  let commentPopover = null;
  let draftsPopover = null;
  let toastEl = null;
  let boundIframe = null;
  let boundIframeDoc = null;
  let currentTarget = null;
  let sessionId = null;

  const MAX_TEXT_SNIPPET = 120;
  const MAX_SELECTOR_LEN = 80;
  const COMMENT_KEY = "par_preview_comment_drafts";

  function escapeHtml(str) {
    return String(str || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function truncate(str, max) {
    const s = String(str || "").trim();
    return s.length > max ? s.slice(0, max - 1) + "…" : s;
  }
  function getViewportLabel() {
    const st = window.PARPreviewViewport?.getState?.() || {};
    if (st.mode === "fit") return "Fit";
    const device = { mobile: "Mobile 390×844", tablet: "Tablet 820×1180", desktop: "Desktop 1280×800" };
    return device[st.device] || "Desktop 1280×800";
  }
  function getActiveIframe() {
    const drawer = $("#preview-drawer");
    if (!drawer) return null;
    if (drawer.classList.contains("has-live-app-url") || drawer.classList.contains("show-app-preview")) return $("#preview-app-iframe");
    if (drawer.classList.contains("has-file-preview")) return $("#preview-iframe");
    return null;
  }
  function sameOriginAccess(iframe) {
    if (!iframe) return null;
    try {
      const doc = iframe.contentDocument || iframe.contentWindow?.document;
      if (!doc) return null;
      void doc.querySelector("body");
      return doc;
    } catch { return null; }
  }

  function buildSelector(el) {
    if (!el || el === el.ownerDocument?.body || el === el.ownerDocument?.documentElement) return null;
    const id = el.id;
    if (id && !/^\d/.test(id) && id.length < 40) return `#${CSS.escape(id)}`;
    const testId = el.getAttribute("data-testid");
    if (testId) return `[data-testid="${CSS.escape(testId)}"]`;
    return semanticPath(el);
  }
  function semanticPath(el) {
    if (!el || el.nodeType !== 1) return "";
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 4) {
      const tag = node.tagName.toLowerCase();
      let segment = tag;
      const id = node.id;
      if (id && !/^\d/.test(id) && id.length < 40) { segment = `#${CSS.escape(id)}`; parts.unshift(segment); break; }
      const testId = node.getAttribute("data-testid");
      if (testId) { segment = `[data-testid="${CSS.escape(testId)}"]`; parts.unshift(segment); break; }
      const parent = node.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter((c) => c.tagName === node.tagName);
        if (siblings.length > 1) segment = `${tag}:nth-of-type(${siblings.indexOf(node) + 1})`;
      }
      parts.unshift(segment);
      node = node.parentElement;
    }
    return parts.join(" > ");
  }

  function createHoverUI() {
    if (hoverOverlay) return;
    hoverOverlay = document.createElement("div");
    hoverOverlay.id = "preview-hover-overlay";
    hoverOverlay.setAttribute("aria-hidden", "true");
    hoverLabel = document.createElement("div");
    hoverLabel.id = "preview-hover-label";
    hoverOverlay.appendChild(hoverLabel);
    document.body.appendChild(hoverOverlay);
  }
  function updateHoverUI(rect, selector, tag) {
    if (!hoverOverlay || !hoverLabel) return;
    if (!rect || rect.width <= 0 || rect.height <= 0) { hoverOverlay.hidden = true; return; }
    hoverOverlay.hidden = false;
    hoverLabel.textContent = `<${tag}> ${truncate(selector || "", MAX_SELECTOR_LEN)}`;
    const iframe = getActiveIframe();
    const iframeRect = iframe?.getBoundingClientRect();
    if (!iframeRect) { hoverOverlay.hidden = true; return; }
    const scale = window.PARPreviewViewport?.getState?.()?.scale || 1;
    hoverOverlay.style.left = `${Math.round(iframeRect.left + rect.left * scale)}px`;
    hoverOverlay.style.top = `${Math.round(iframeRect.top + rect.top * scale)}px`;
    hoverOverlay.style.width = `${Math.round(rect.width * scale)}px`;
    hoverOverlay.style.height = `${Math.round(rect.height * scale)}px`;
  }
  function hideHoverUI() { if (hoverOverlay) hoverOverlay.hidden = true; }

  function createCommentPopover() {
    if (commentPopover) return;
    commentPopover = document.createElement("div");
    commentPopover.id = "preview-comment-popover";
    commentPopover.className = "preview-comment-popover";
    commentPopover.setAttribute("role", "dialog");
    commentPopover.hidden = true;
    commentPopover.innerHTML = `
      <div class="preview-comment-header"><span class="preview-comment-title"></span><button type="button" class="preview-comment-close" title="${t("ปิด")}" aria-label="${t("ปิด")}">✕</button></div>
      <div class="preview-comment-meta"></div>
      <textarea class="preview-comment-input" rows="3"></textarea>
      <div class="preview-comment-actions">
        <button type="button" class="preview-comment-cancel chip-btn ghost tiny">${t("ยกเลิก")}</button>
        <button type="button" class="preview-comment-draft chip-btn tiny">${t("เก็บเป็นฉบับร่าง")}</button>
        <button type="button" class="preview-comment-send chip-btn btn-primary tiny">${t("ส่ง")}</button>
      </div>`;
    document.body.appendChild(commentPopover);
    commentPopover.querySelector(".preview-comment-close")?.addEventListener("click", hideCommentPopover);
    commentPopover.querySelector(".preview-comment-cancel")?.addEventListener("click", hideCommentPopover);
    commentPopover.querySelector(".preview-comment-draft")?.addEventListener("click", saveDraft);
    commentPopover.querySelector(".preview-comment-send")?.addEventListener("click", sendNow);
    commentPopover.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); hideCommentPopover(); } });
  }
  function showCommentPopover(target, x, y) {
    if (!commentPopover) return;
    currentTarget = target;
    const title = commentPopover.querySelector(".preview-comment-title");
    const meta = commentPopover.querySelector(".preview-comment-meta");
    const input = commentPopover.querySelector(".preview-comment-input");
    if (title) title.textContent = `<${target.tag || "element"}> ${truncate(target.selector || "", MAX_SELECTOR_LEN)}`;
    if (meta) meta.innerHTML = `<span class="preview-comment-viewport">${escapeHtml(getViewportLabel())}</span>${target.textSnippet ? `<span class="preview-comment-snippet">"${escapeHtml(truncate(target.textSnippet, 60))}"</span>` : ""}`;
    if (input) { input.value = ""; input.placeholder = t("ถามหรือคอมเมนต์เกี่ยวกับ element นี้..."); }
    commentPopover.hidden = false;
    const rect = commentPopover.getBoundingClientRect();
    const w = rect.width || 340, h = rect.height || 200;
    commentPopover.style.left = `${Math.max(12, Math.min(x, window.innerWidth - w - 12))}px`;
    commentPopover.style.top = `${Math.max(12, Math.min(y, window.innerHeight - h - 12))}px`;
    input?.focus();
  }
  function hideCommentPopover() { if (commentPopover) commentPopover.hidden = true; currentTarget = null; }

  function saveDraft() {
    const input = commentPopover?.querySelector(".preview-comment-input");
    const comment = (input?.value || "").trim();
    if (!currentTarget) return;
    drafts.push({ id: Date.now(), selector: currentTarget.selector || "", tag: currentTarget.tag || "", textSnippet: currentTarget.textSnippet || "", viewport: getViewportLabel(), comment, capturedAt: new Date().toISOString() });
    persistDrafts();
    updateDraftsBadge();
    hideCommentPopover();
    showToast(t("เก็บฉบับร่างแล้ว ({n})", { n: drafts.length }));
  }
  function loadDrafts() { try { drafts = JSON.parse(localStorage.getItem(COMMENT_KEY)) || []; if (!Array.isArray(drafts)) drafts = []; } catch { drafts = []; } }
  function persistDrafts() { try { localStorage.setItem(COMMENT_KEY, JSON.stringify(drafts)); } catch {} }
  function clearDrafts() { drafts = []; persistDrafts(); updateDraftsBadge(); }
  function updateDraftsBadge() {
    const badge = $("#preview-drafts-badge");
    if (!badge) return;
    badge.hidden = drafts.length === 0;
    badge.textContent = drafts.length === 1 ? t("1 ฉบับร่าง") : t("{n} ฉบับร่าง", { n: drafts.length });
    badge.title = t("ฉบับร่าง");
    badge.setAttribute("aria-label", t("ฉบับร่าง"));
  }
  function formatCommentBlock(entry) {
    const lines = [`[UI Comment — ${entry.viewport}]`, `Target: \`${entry.selector}\` (<${entry.tag}>)`];
    if (entry.textSnippet) lines.push(`Text: "${entry.textSnippet}"`);
    lines.push(`Instruction: ${entry.comment}`);
    return lines.join("\n");
  }
  function sendNow() {
    if (!currentTarget) return;
    const input = commentPopover?.querySelector(".preview-comment-input");
    const comment = (input?.value || "").trim();
    if (!comment) { input?.focus(); return; }
    sendComment({ id: Date.now(), selector: currentTarget.selector || "", tag: currentTarget.tag || "", textSnippet: currentTarget.textSnippet || "", viewport: getViewportLabel(), comment, capturedAt: new Date().toISOString() });
    hideCommentPopover();
  }
  function openChatTab() {
    const chatTab = $("#view-tab-chat");
    if (chatTab && !chatTab.classList.contains("is-active")) chatTab.click();
  }
  async function deliverPayload(payload) {
    openChatTab();
    if (window.PARApp && typeof window.PARApp.submitPrompt === "function") {
      try {
        await window.PARApp.submitPrompt(payload);
        showToast(t("ส่งคอมเมนต์แล้ว"));
      } catch (e) {
        showToast(t("ส่งไม่สำเร็จ: {message}", { message: e?.message || String(e) }), "error");
      }
      return;
    }
    const state = window.PARApp?.state;
    if (state?.busy && state?.runId) {
      try {
        const r = await fetch(`/api/agent/runs/${encodeURIComponent(state.runId)}/steer`, { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "include", body: JSON.stringify({ text: payload }) });
        if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || "Steer failed"); }
        showToast(t("ส่งคอมเมนต์แล้ว"));
      } catch (e) { showToast(t("ส่งไม่สำเร็จ: {message}", { message: e.message }), "error"); }
      return;
    }
    const promptEl = $("#prompt");
    if (!promptEl) { showToast(t("ไม่พบช่องพิมพ์"), "error"); return; }
    promptEl.value = payload;
    promptEl.focus();
    promptEl.setSelectionRange(payload.length, payload.length);
    promptEl.dispatchEvent(new Event("input", { bubbles: true }));
    const composer = $("#composer");
    if (composer) composer.requestSubmit();
    showToast(t("ส่งคอมเมนต์แล้ว"));
  }
  async function sendComment(entry) {
    await deliverPayload(formatCommentBlock(entry));
  }
  async function sendAllDrafts() {
    if (!drafts.length) return;
    const combined = drafts.map(formatCommentBlock).join("\n\n---\n\n");
    clearDrafts();
    hideDraftsPopover();
    exitPickerMode();
    await deliverPayload(combined);
  }

  function createDraftsPopover() {
    if (draftsPopover) return;
    draftsPopover = document.createElement("div");
    draftsPopover.id = "preview-drafts-popover";
    draftsPopover.className = "preview-drafts-popover";
    draftsPopover.setAttribute("role", "dialog");
    draftsPopover.hidden = true;
    draftsPopover.innerHTML = `
      <div class="preview-drafts-head"><span id="preview-drafts-title">${t("ฉบับร่าง")}</span><button type="button" class="preview-drafts-close" title="${t("ปิด")}" aria-label="${t("ปิด")}">✕</button></div>
      <div class="preview-drafts-list"></div>
      <div class="preview-drafts-foot"><button type="button" class="preview-drafts-clear chip-btn ghost tiny">${t("ล้างทั้งหมด")}</button><button type="button" class="preview-drafts-send chip-btn btn-primary tiny">${t("ส่งทั้งหมด")}</button></div>`;
    document.body.appendChild(draftsPopover);
    draftsPopover.querySelector(".preview-drafts-close")?.addEventListener("click", hideDraftsPopover);
    draftsPopover.querySelector(".preview-drafts-clear")?.addEventListener("click", () => { clearDrafts(); renderDraftsList(); if (!drafts.length) hideDraftsPopover(); });
    draftsPopover.querySelector(".preview-drafts-send")?.addEventListener("click", sendAllDrafts);
    draftsPopover.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); hideDraftsPopover(); } });
    draftsPopover.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-draft-action]");
      if (!btn) return;
      const action = btn.dataset.draftAction, id = Number(btn.dataset.draftId);
      if (action === "delete") { drafts = drafts.filter((d) => d.id !== id); persistDrafts(); updateDraftsBadge(); renderDraftsList(); if (!drafts.length) hideDraftsPopover(); }
      else if (action === "send-one") { const draft = drafts.find((d) => d.id === id); if (draft) { sendComment(draft); drafts = drafts.filter((d) => d.id !== id); persistDrafts(); updateDraftsBadge(); renderDraftsList(); if (!drafts.length) hideDraftsPopover(); } }
    });
  }
  function showDraftsPopover() {
    if (!draftsPopover) return;
    renderDraftsList();
    draftsPopover.hidden = false;
    const badge = $("#preview-drafts-badge");
    const badgeRect = badge?.getBoundingClientRect();
    draftsPopover.style.left = `${Math.max(12, Math.min(badgeRect?.left || 12, window.innerWidth - 332))}px`;
    draftsPopover.style.top = `${(badgeRect?.bottom || 12) + 6}px`;
  }
  function hideDraftsPopover() { if (draftsPopover) draftsPopover.hidden = true; }
  function renderDraftsList() {
    const list = draftsPopover?.querySelector(".preview-drafts-list");
    if (!list) return;
    list.replaceChildren();
    if (!drafts.length) { list.innerHTML = `<div class="preview-drafts-empty">${t("ไม่มีฉบับร่าง")}</div>`; return; }
    drafts.forEach((d) => {
      const item = document.createElement("div");
      item.className = "preview-draft-item";
      item.innerHTML = `<div class="preview-draft-meta">&lt;${escapeHtml(d.tag)}&gt; ${escapeHtml(truncate(d.selector, 50))}</div><div class="preview-draft-preview">${escapeHtml(truncate(d.comment, 60))}</div><div class="preview-draft-actions"><button type="button" class="preview-draft-btn chip-btn ghost tiny" data-draft-action="delete" data-draft-id="${d.id}" title="${t("ลบ")}" aria-label="${t("ลบ")}">🗑</button><button type="button" class="preview-draft-btn chip-btn tiny" data-draft-action="send-one" data-draft-id="${d.id}" title="${t("ส่ง")}" aria-label="${t("ส่ง")}">↑</button></div>`;
      list.appendChild(item);
    });
  }

  function showToast(message, type = "success") {
    const container = $("#toast-container");
    if (!container) return;
    if (!toastEl) { toastEl = document.createElement("div"); toastEl.className = "toast"; container.appendChild(toastEl); }
    toastEl.textContent = message;
    toastEl.className = `toast toast-${type}`;
    toastEl.hidden = false;
    clearTimeout(toastEl._ttl);
    toastEl._ttl = setTimeout(() => { if (toastEl) { toastEl.classList.add("toast-out"); setTimeout(() => { if (toastEl) toastEl.hidden = true; }, 200); } }, type === "error" ? 6000 : 4000);
  }

  function enterPickerMode() {
    pickerMode = true;
    const toggleBtn = $("#preview-comment-toggle");
    if (toggleBtn) { toggleBtn.classList.add("is-active"); toggleBtn.setAttribute("aria-pressed", "true"); }
    createHoverUI();
    if (!bindIframeEvents()) { exitPickerMode(); return; }
    document.body.classList.add("preview-picker-active");
    document.addEventListener("keydown", handleKeydown);
    showToast(t("เปิดโหมดชี้คอมเมนต์ — คลิกที่ element เพื่อคอมเมนต์"));
  }
  function exitPickerMode() {
    pickerMode = false;
    const toggleBtn = $("#preview-comment-toggle");
    if (toggleBtn) { toggleBtn.classList.remove("is-active"); toggleBtn.setAttribute("aria-pressed", "false"); }
    hideHoverUI();
    unbindIframeEvents();
    hideCommentPopover();
    document.body.classList.remove("preview-picker-active");
    document.removeEventListener("keydown", handleKeydown);
  }
  function togglePickerMode() { if (pickerMode) exitPickerMode(); else enterPickerMode(); }
  function handleKeydown(e) {
    if (e.key === "Escape") { if (commentPopover && !commentPopover.hidden) hideCommentPopover(); else if (draftsPopover && !draftsPopover.hidden) hideDraftsPopover(); else exitPickerMode(); }
  }

  function bindIframeEvents() {
    const iframe = getActiveIframe();
    const doc = sameOriginAccess(iframe);
    if (!doc) { showToast(t("ต้องใช้พรีวิวแบบ same-origin (URL ภายใน) เท่านั้น"), "error"); return false; }
    boundIframe = iframe; boundIframeDoc = doc;
    doc.addEventListener("mousemove", handleIframeMouseMove, true);
    doc.addEventListener("click", handleIframeClick, true);
    doc.addEventListener("mouseleave", hideHoverUI, true);
    return true;
  }
  function unbindIframeEvents() {
    if (boundIframeDoc) { boundIframeDoc.removeEventListener("mousemove", handleIframeMouseMove, true); boundIframeDoc.removeEventListener("click", handleIframeClick, true); boundIframeDoc.removeEventListener("mouseleave", hideHoverUI, true); }
    boundIframe = null; boundIframeDoc = null;
  }
  function handleIframeMouseMove(e) {
    if (!pickerMode) return;
    const el = e.target;
    if (!el || el.nodeType !== 1 || el === boundIframeDoc?.body || el === boundIframeDoc?.documentElement) { hideHoverUI(); return; }
    const rect = el.getBoundingClientRect();
    updateHoverUI(rect, buildSelector(el), el.tagName?.toLowerCase() || "element");
  }
  function handleIframeClick(e) {
    if (!pickerMode) return;
    e.preventDefault(); e.stopPropagation();
    const el = e.target;
    if (!el || el.nodeType !== 1 || el === boundIframeDoc?.body || el === boundIframeDoc?.documentElement) return;
    const rect = el.getBoundingClientRect();
    const selector = buildSelector(el);
    const tag = el.tagName?.toLowerCase() || "element";
    const textContent = truncate((el.textContent || "").trim().replace(/\s+/g, " "), MAX_TEXT_SNIPPET);
    const target = { selector, tag, textSnippet: textContent, viewport: getViewportLabel() };
    const iframe = getActiveIframe();
    const iframeRect = iframe?.getBoundingClientRect();
    const scale = window.PARPreviewViewport?.getState?.()?.scale || 1;
    const mainX = iframeRect ? iframeRect.left + e.clientX * scale + rect.width * scale / 2 : e.clientX;
    const mainY = iframeRect ? iframeRect.top + e.clientY * scale + 20 : e.clientY;
    hideHoverUI();
    createCommentPopover();
    showCommentPopover(target, mainX, mainY);
  }

  function handleSessionChange(e) {
    const newSid = e?.detail?.sessionId || null;
    if (newSid !== sessionId) { sessionId = newSid; clearDrafts(); exitPickerMode(); }
  }
  function handleLangChange() { updateStaticLabels(); updateDraftsBadge(); renderDraftsList(); }

  function updateStaticLabels() {
    const toggleBtn = $("#preview-comment-toggle");
    if (toggleBtn) {
      const label = t("เปิดโหมดชี้คอมเมนต์");
      toggleBtn.title = label;
      toggleBtn.setAttribute("aria-label", label);
    }
    if (commentPopover) {
      const closeBtn = commentPopover.querySelector(".preview-comment-close");
      if (closeBtn) { closeBtn.title = t("ปิด"); closeBtn.setAttribute("aria-label", t("ปิด")); }
      const cancelBtn = commentPopover.querySelector(".preview-comment-cancel");
      if (cancelBtn) cancelBtn.textContent = t("ยกเลิก");
      const draftBtn = commentPopover.querySelector(".preview-comment-draft");
      if (draftBtn) draftBtn.textContent = t("เก็บเป็นฉบับร่าง");
      const sendBtn = commentPopover.querySelector(".preview-comment-send");
      if (sendBtn) sendBtn.textContent = t("ส่ง");
      const input = commentPopover.querySelector(".preview-comment-input");
      if (input) input.placeholder = t("ถามหรือคอมเมนต์เกี่ยวกับ element นี้...");
    }
    if (draftsPopover) {
      const titleEl = draftsPopover.querySelector("#preview-drafts-title");
      if (titleEl) titleEl.textContent = t("ฉบับร่าง");
      const closeBtn = draftsPopover.querySelector(".preview-drafts-close");
      if (closeBtn) { closeBtn.title = t("ปิด"); closeBtn.setAttribute("aria-label", t("ปิด")); }
      const clearBtn = draftsPopover.querySelector(".preview-drafts-clear");
      if (clearBtn) clearBtn.textContent = t("ล้างทั้งหมด");
      const sendBtn = draftsPopover.querySelector(".preview-drafts-send");
      if (sendBtn) sendBtn.textContent = t("ส่งทั้งหมด");
    }
  }

  function injectToolbarControls() {
    const bar = $(".preview-app-bar .preview-app-actions");
    if (!bar) return;
    let toggleBtn = $("#preview-comment-toggle");
    if (!toggleBtn) {
      const inspectBtn = $("#preview-inspect");
      toggleBtn = document.createElement("button");
      toggleBtn.id = "preview-comment-toggle";
      toggleBtn.type = "button";
      toggleBtn.className = "preview-app-btn";
      toggleBtn.innerHTML = "💬";
      toggleBtn.title = t("เปิดโหมดชี้คอมเมนต์");
      toggleBtn.setAttribute("aria-pressed", "false");
      toggleBtn.setAttribute("aria-label", t("เปิดโหมดชี้คอมเมนต์"));
      if (inspectBtn && inspectBtn.nextSibling) bar.insertBefore(toggleBtn, inspectBtn.nextSibling);
      else bar.insertBefore(toggleBtn, bar.firstChild);
      toggleBtn.addEventListener("click", togglePickerMode);
    }
    let draftsBadge = $("#preview-drafts-badge");
    if (!draftsBadge) {
      draftsBadge = document.createElement("span");
      draftsBadge.id = "preview-drafts-badge";
      draftsBadge.className = "preview-drafts-badge pill";
      draftsBadge.hidden = true;
      draftsBadge.setAttribute("role", "status");
      draftsBadge.setAttribute("aria-live", "polite");
      if (toggleBtn && toggleBtn.nextSibling) bar.insertBefore(draftsBadge, toggleBtn.nextSibling);
      else bar.appendChild(draftsBadge);
      draftsBadge.addEventListener("click", (e) => { e.stopPropagation(); createDraftsPopover(); if (draftsPopover?.hidden) showDraftsPopover(); else hideDraftsPopover(); });
    }
    updateDraftsBadge();
  }

  function bind() {
    document.addEventListener("par:session-change", handleSessionChange);
    document.addEventListener("par:langchange", handleLangChange);
    document.addEventListener("click", (e) => {
      if (commentPopover && !commentPopover.hidden && !commentPopover.contains(e.target) && !e.target.closest("#preview-hover-overlay")) hideCommentPopover();
      if (draftsPopover && !draftsPopover.hidden && !draftsPopover.contains(e.target) && !e.target.closest("#preview-drafts-badge")) hideDraftsPopover();
    });
    const appIframe = $("#preview-app-iframe");
    const fileIframe = $("#preview-iframe");
    if (appIframe) appIframe.addEventListener("load", () => { if (pickerMode) { unbindIframeEvents(); bindIframeEvents(); } });
    if (fileIframe) fileIframe.addEventListener("load", () => { if (pickerMode) { unbindIframeEvents(); bindIframeEvents(); } });
  }

  function init() { loadDrafts(); injectToolbarControls(); createDraftsPopover(); createCommentPopover(); updateStaticLabels(); bind(); }

  // Auto-initialize
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => setTimeout(init, 0));
  else setTimeout(init, 0);

  window.PARPreviewComments = { init, togglePickerMode, exitPickerMode, getDrafts: () => [...drafts], clearDrafts, sendAllDrafts };
})();
