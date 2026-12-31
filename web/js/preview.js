/* Preview panel: shows UI design variants proposed by the agent as sandboxed
 * iframes and sends feedback to the chat. Classic script (no build step),
 * loaded after files.js and before app.js. app.js calls PARPreview.init()
 * once auth is settled.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const POLL_MS = 2000;
  const TAILWIND_CDN = "https://cdn.tailwindcss.com";

  const preview = {
    proposal: null,
    selectedVariantId: null,
    timer: null,
    polling: false,
    lastAutoOpenedId: null,
  };

  function api(path, options = {}) {
    if (window.PARWorkspaceHttp?.fetch) return window.PARWorkspaceHttp.fetch(path, options);
    const token = localStorage.getItem("par_api_token") || "";
    const headers = { ...(options.headers || {}) };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (options.body) headers["Content-Type"] = "application/json";
    return fetch(path, { credentials: "same-origin", ...options, headers });
  }

  function currentTheme() {
    return document.documentElement.dataset.theme === "light" ? "light" : "dark";
  }

  // ------------------------------------------------------------ panel

  function syncActiveTab(activeId) {
    document.querySelectorAll(".view-tab").forEach((tab) => {
      tab.classList.toggle("is-active", tab.id === activeId);
    });
  }

  function syncBackdrop() {
    const backdrop = $("#backdrop");
    if (!backdrop) return;
    const shelfOpen =
      document.body.classList.contains("sidebar-open") && window.innerWidth < 900;
    const drawerOpen =
      document.body.classList.contains("approvals-open") ||
      document.body.classList.contains("traces-open") ||
      document.body.classList.contains("scheduler-open") ||
      document.body.classList.contains("files-open") ||
      document.body.classList.contains("preview-open");
    backdrop.hidden = !(shelfOpen || drawerOpen);
  }

  function openPanel(opts) {
    if (!opts?.fromWorkspace && window.PARWorkspace?.openTab) {
      window.PARWorkspace.openTab("preview");
      return;
    }
    document.body.classList.remove("files-open");
    document.body.classList.add("preview-open");
    syncActiveTab("view-tab-preview");
    syncBackdrop();
    if (preview.proposal) renderState();
  }

  function closePanel() {
    document.body.classList.remove("preview-open");
    syncActiveTab("view-tab-chat");
    syncBackdrop();
  }

  // ------------------------------------------------------------ iframe

  // User code is read-only: strip scripts, inline handlers and javascript:
  // URLs so the same-origin preview cannot reach the app.
  function sanitizeCode(code) {
    return String(code || "")
      .replace(/<script\b[^>]*>[\s\S]*?<\/script\s*>/gi, "")
      .replace(/<script\b[^>]*\/?>/gi, "")
      .replace(/\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, "")
      .replace(/javascript:/gi, "");
  }

  function renderInIframe(codeContent, theme) {
    const iframe = $("#preview-iframe");
    if (!iframe) return;
    const dark = theme !== "light";
    const bg = dark ? "#0b0b0b" : "#ffffff";
    const fg = dark ? "#ececec" : "#1c1c1e";
    // Variant scripts are stripped by sanitizeCode, leaving only our injected
    // Tailwind script; allow-same-origin lets PARInspector read this document.
    iframe.setAttribute("sandbox", "allow-scripts allow-same-origin");
    iframe.srcdoc = `<!DOCTYPE html>
<html data-theme="${dark ? "dark" : "light"}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script src="${TAILWIND_CDN}"><\/script>
<style>
  html { background: ${bg}; color-scheme: ${dark ? "dark" : "light"}; }
  body { margin: 0; padding: 16px; background: ${bg}; color: ${fg};
    font-family: "Segoe UI", "Noto Sans Thai", system-ui, -apple-system, sans-serif; }
</style>
</head>
<body>
${sanitizeCode(codeContent)}
</body>
</html>`;
  }

  // ------------------------------------------------------------ variants

  function selectedVariant() {
    if (!preview.proposal) return null;
    const variants = preview.proposal.variants || [];
    return (
      variants.find((v) => v.id === preview.selectedVariantId) || variants[0] || null
    );
  }

  function renderVariantSelector(variants) {
    const box = $("#variant-selector");
    if (!box) return;
    box.replaceChildren();
    variants.forEach((variant, index) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "variant-card";
      card.dataset.variantId = variant.id;
      const selected = variant.id === preview.selectedVariantId;
      card.classList.toggle("selected", selected);
      card.setAttribute("aria-pressed", String(selected));

      const option = document.createElement("span");
      option.className = "variant-option";
      option.textContent = t("ตัวเลือก {n}", { n: index + 1 });

      const title = document.createElement("span");
      title.className = "variant-title";
      title.textContent = variant.title || variant.id;

      const desc = document.createElement("span");
      desc.className = "variant-desc";
      desc.textContent = variant.description || "";

      card.append(option, title, desc);
      card.addEventListener("click", () => selectVariant(variant.id));
      box.appendChild(card);
    });
  }

  function updateFeedbackState() {
    const input = $("#feedback-input");
    const button = $("#send-feedback-btn");
    if (!input || !button) return;
    const hasProposal = Boolean(preview.proposal);
    button.disabled = !hasProposal || !input.value.trim();
    const confirm = $("#confirm-btn");
    if (confirm) confirm.hidden = !hasProposal;
  }

  // ------------------------------------------------------------ toast

  function toast(message, type = "success") {
    const container = $("#toast-container");
    if (!container) return;
    const item = document.createElement("div");
    item.className = `toast toast-${type}`;
    item.setAttribute("role", type === "error" ? "alert" : "status");
    item.textContent = message;
    container.appendChild(item);
    const ttl = type === "error" ? 6000 : 4000;
    setTimeout(() => {
      item.classList.add("toast-out");
      setTimeout(() => item.remove(), 200);
    }, ttl);
  }

  // ------------------------------------------------------------ confirm

  async function confirmAction() {
    if (!preview.proposal) return;
    const variant = selectedVariant();
    if (!variant) return;
    const button = $("#confirm-btn");
    if (button) {
      button.disabled = true;
      button.textContent = t("กำลังใช้งาน…");
    }
    try {
      const res = await api("/api/agent/ui/confirm", {
        method: "POST",
        body: JSON.stringify({
          variant_id: variant.id,
          target_file_path: preview.proposal.target_file_path,
        }),
      });
      let data = null;
      try {
        data = await res.json();
      } catch {
        data = null;
      }
      if (!res.ok) {
        const detail = (data && data.detail) || `HTTP ${res.status}`;
        throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      }
      const restored = button ? t("ยืนยัน & ใช้งาน") : "";
      if (button) button.textContent = restored;
      if (data && data.backup_path) {
        toast(t("ใช้งาน UI สำเร็จ! สำรองไฟล์ไว้ที่ {path}", { path: data.backup_path }));
      } else {
        toast(t("ใช้งาน UI สำเร็จ!"));
      }
      preview.proposal = null;
      preview.selectedVariantId = null;
      renderState();
    } catch (error) {
      toast(t("ใช้งานไม่สำเร็จ: {message}", { message: error.message }), "error");
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = t("ยืนยัน & ใช้งาน");
        if (!preview.proposal) button.hidden = true;
      }
      updateFeedbackState();
    }
  }

  function syncFilePreviewState(active) {
    const drawer = $("#preview-drawer");
    if (drawer) {
      drawer.classList.toggle("has-file-preview", active);
      if (!active) drawer.classList.remove("show-app-preview");
    }
    document.dispatchEvent(
      new CustomEvent("par:preview-proposal-change", { detail: { active } })
    );
    scheduleViewportFit();
  }

  function scheduleViewportFit() {
    const api = window.PARPreviewViewport;
    if (api && typeof api.fit === "function") requestAnimationFrame(() => api.fit());
  }

  function ensureAppSwitcher() {
    const bar = $("#preview-app .preview-app-bar");
    if (!bar || $("#preview-app-switch")) return;
    const btn = document.createElement("button");
    btn.id = "preview-app-switch";
    btn.type = "button";
    btn.className = "preview-app-btn preview-app-switch";
    btn.textContent = "App";
    btn.title = t("App preview");
    btn.setAttribute("aria-expanded", "false");
    btn.addEventListener("click", () => {
      const drawer = $("#preview-drawer");
      if (!drawer) return;
      const open = drawer.classList.toggle("show-app-preview");
      btn.setAttribute("aria-expanded", String(open));
      btn.textContent = open ? t("ปิด") : "App";
      scheduleViewportFit();
    });
    const name = $("#preview-app-name");
    if (name && name.parentNode) name.parentNode.insertBefore(btn, name.nextSibling);
    else bar.appendChild(btn);
  }

  function renderState() {
    const empty = $("#preview-empty");
    const content = $("#preview-content");
    const target = $("#preview-target-label");
    const clear = $("#preview-clear");
    const variants = preview.proposal ? preview.proposal.variants || [] : [];

    if (!preview.proposal || variants.length === 0) {
      if (empty) empty.hidden = false;
      if (content) content.hidden = true;
      if (target) target.textContent = "—";
      if (clear) clear.hidden = true;
      syncFilePreviewState(false);
      updateFeedbackState();
      return;
    }

    if (empty) empty.hidden = true;
    if (content) content.hidden = false;
    syncFilePreviewState(true);
    if (target) {
      target.textContent = t("เป้าหมาย: {path}", {
        path: preview.proposal.target_file_path || "—",
      });
      target.title = preview.proposal.target_file_path || "";
    }
    if (clear) clear.hidden = false;

    renderVariantSelector(variants);
    const variant = selectedVariant();
    if (variant) renderInIframe(variant.code_content, currentTheme());
    updateFeedbackState();
  }

  function selectVariant(variantId) {
    if (!preview.proposal) return;
    const exists = (preview.proposal.variants || []).some((v) => v.id === variantId);
    if (!exists) return;
    preview.selectedVariantId = variantId;
    renderVariantSelector(preview.proposal.variants || []);
    const variant = selectedVariant();
    if (variant) renderInIframe(variant.code_content, currentTheme());
  }

  function loadProposals(data) {
    const variants = data && Array.isArray(data.variants) ? data.variants : null;
    if (!variants || variants.length === 0) {
      preview.proposal = null;
      preview.selectedVariantId = null;
      renderState();
      return;
    }

    const isNew =
      !preview.proposal || preview.proposal.proposal_id !== data.proposal_id;
    preview.proposal = data;
    if (isNew || !variants.some((v) => v.id === preview.selectedVariantId)) {
      preview.selectedVariantId = variants[0].id;
    }

    if (isNew && preview.lastAutoOpenedId !== data.proposal_id) {
      preview.lastAutoOpenedId = data.proposal_id;
      // Open first and render once: rendering twice in the same tick reassigns
      // iframe.srcdoc mid-navigation and can leave the sandboxed preview blank.
      openPanel();
      return;
    }
    renderState();
  }

  // ------------------------------------------------------------ feedback

  function sendFeedback() {
    const input = $("#feedback-input");
    const button = $("#send-feedback-btn");
    if (!input) return;
    const text = input.value.trim();
    if (!text || !preview.proposal) {
      input.focus();
      return;
    }
    input.value = "";
    if (button) button.disabled = true;
    if (window.PARApp && typeof window.PARApp.submitPrompt === "function") {
      window.PARApp.submitPrompt(text);
    } else {
      document.dispatchEvent(
        new CustomEvent("par:preview-feedback", { detail: { text } })
      );
    }
  }

  async function clearProposals() {
    try {
      await api("/api/agent/ui/propose", { method: "DELETE" });
    } catch {
      /* clear the local view even if the request fails */
    }
    preview.proposal = null;
    preview.selectedVariantId = null;
    renderState();
  }

  // ------------------------------------------------------------ polling

  async function poll() {
    if (document.hidden || preview.polling) return;
    preview.polling = true;
    try {
      const res = await api("/api/agent/ui/propose");
      if (!res.ok) return;
      const data = await res.json();
      const incomingId = data && Array.isArray(data.variants) ? data.proposal_id : null;
      const currentId = preview.proposal ? preview.proposal.proposal_id : null;
      if (incomingId !== currentId) loadProposals(incomingId ? data : null);
    } catch {
      /* offline or restarting backend; try again on the next tick */
    } finally {
      preview.polling = false;
    }
  }

  function startPolling() {
    if (preview.timer) return;
    preview.timer = setInterval(poll, POLL_MS);
  }

  function stopPolling() {
    if (!preview.timer) return;
    clearInterval(preview.timer);
    preview.timer = null;
  }

  // ------------------------------------------------------------ bind

  function bind() {
    $("#view-tab-preview")?.addEventListener("click", () => {
      if (document.body.classList.contains("preview-open")) closePanel();
      else openPanel();
    });
    $("#preview-close")?.addEventListener("click", closePanel);
    $("#preview-clear")?.addEventListener("click", clearProposals);
    $("#confirm-btn")?.addEventListener("click", confirmAction);
    $("#send-feedback-btn")?.addEventListener("click", sendFeedback);
    $("#feedback-input")?.addEventListener("input", updateFeedbackState);
    $("#feedback-input")?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        sendFeedback();
      }
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) poll();
    });

    // Re-render the iframe when the app theme toggles so it inherits the theme.
    const root = document.documentElement;
    new MutationObserver(() => {
      const variant = selectedVariant();
      if (variant && !$("#preview-content")?.hidden) {
        renderInIframe(variant.code_content, currentTheme());
      }
    }).observe(root, { attributes: true, attributeFilter: ["data-theme"] });

    document.addEventListener("par:langchange", () => {
      if (preview.proposal) renderState();
    });
  }

  window.PARPreview = {
    init() {
      bind();
      ensureAppSwitcher();
      renderState();
      startPolling();
      poll();
    },
    loadProposals,
    selectVariant,
    sendFeedback,
    confirmAction,
    clearProposals,
    toast,
    open: openPanel,
    close: closePanel,
    startPolling,
    stopPolling,
  };
})();
