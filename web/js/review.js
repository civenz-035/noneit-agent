/* UI review tab: hover an element in the chat page to see its name, click to
 * leave a comment, then send it to the agent in the chat automatically.
 * Classic script loaded before app.js; the tab lives in the workspace pane.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const IGNORE_SELECTOR = [
    "#workspace-pane",
    "#review-popover",
    "#review-highlight",
    "#review-tooltip",
    "#toast-container",
    "#backdrop",
    ".view-tabs",
  ].join(", ");
  const ROOT_SELECTOR = ".main, .sidebar";

  const state = {
    inspecting: false,
    target: null,
    hover: null,
    comments: [],
    pointer: null,
    frame: 0,
  };

  let els = null;

  function nodes() {
    if (els) return els;
    els = {
      toggle: $("#review-toggle"),
      previewBtn: $("#review-preview-btn"),
      status: $("#review-status"),
      list: $("#review-list"),
      highlight: $("#review-highlight"),
      tooltip: $("#review-tooltip"),
      popover: $("#review-popover"),
      popoverTarget: $("#review-popover-target"),
      popoverClose: $("#review-popover-close"),
      input: $("#review-comment-input"),
      send: $("#review-comment-send"),
    };
    return els;
  }

  // ------------------------------------------------------------ describe

  function shortOf(el) {
    if (!el) return "";
    let out = el.tagName.toLowerCase();
    if (el.id) out += `#${el.id}`;
    const classes = [...el.classList]
      .filter((name) => !name.startsWith("is-"))
      .slice(0, 2);
    if (classes.length) out += `.${classes.join(".")}`;
    return out;
  }

  function pathOf(el) {
    const parts = [];
    let node = el;
    let depth = 0;
    while (node && node.nodeType === 1 && node !== document.body && depth < 4) {
      let part = node.tagName.toLowerCase();
      if (node.id) {
        part += `#${node.id}`;
        parts.unshift(part);
        break;
      }
      const classes = [...node.classList]
        .filter((name) => !name.startsWith("is-"))
        .slice(0, 2);
      if (classes.length) part += `.${classes.join(".")}`;
      parts.unshift(part);
      node = node.parentElement;
      depth += 1;
    }
    return parts.join(" > ");
  }

  function snippetOf(el) {
    const raw = (el.getAttribute("aria-label") || el.textContent || "")
      .replace(/\s+/g, " ")
      .trim();
    return raw.length > 60 ? `${raw.slice(0, 57)}…` : raw;
  }

  function labelOf(el) {
    const snippet = snippetOf(el);
    return snippet ? `${shortOf(el)} · ${snippet}` : shortOf(el);
  }

  // ------------------------------------------------------------ picking

  function eligible(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el === document.body || el === document.documentElement) return null;
    if (el.closest(IGNORE_SELECTOR)) return null;
    if (!el.closest(ROOT_SELECTOR)) return null;
    return el;
  }

  function pickAt(x, y) {
    return eligible(document.elementFromPoint(x, y));
  }

  // ------------------------------------------------------------ hover

  function placeHighlight(el) {
    const { highlight } = nodes();
    if (!highlight) return;
    const rect = el.getBoundingClientRect();
    highlight.hidden = false;
    highlight.style.left = `${Math.max(0, rect.left - 2)}px`;
    highlight.style.top = `${Math.max(0, rect.top - 2)}px`;
    highlight.style.width = `${Math.max(0, rect.width + 4)}px`;
    highlight.style.height = `${Math.max(0, rect.height + 4)}px`;
  }

  function placeTooltip(x, y, text) {
    const { tooltip } = nodes();
    if (!tooltip) return;
    tooltip.textContent = text;
    tooltip.hidden = false;
    const width = Math.min(tooltip.offsetWidth || 240, window.innerWidth - 16);
    let left = x + 14;
    if (left + width > window.innerWidth - 8) left = Math.max(8, x - width - 14);
    let top = y + 18;
    if (top + 30 > window.innerHeight) top = Math.max(8, y - 34);
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
  }

  function showHover(el, x, y) {
    state.hover = el;
    placeHighlight(el);
    placeTooltip(x, y, labelOf(el));
  }

  function hideHover() {
    state.hover = null;
    const { highlight, tooltip } = nodes();
    if (highlight) highlight.hidden = true;
    if (tooltip) tooltip.hidden = true;
  }

  function scheduleHover(x, y) {
    state.pointer = { x, y };
    if (state.frame) return;
    state.frame = requestAnimationFrame(() => {
      state.frame = 0;
      if (!state.inspecting || state.target) return;
      const el = pickAt(state.pointer.x, state.pointer.y);
      if (el) showHover(el, state.pointer.x, state.pointer.y);
      else hideHover();
    });
  }

  // ------------------------------------------------------------ popover

  function updateSendState() {
    const { input, send } = nodes();
    if (send && input) send.disabled = input.value.trim().length === 0;
  }

  function openPopover(el) {
    const { popover, popoverTarget, input } = nodes();
    if (!popover || !popoverTarget || !input) return;
    state.target = el;
    popoverTarget.textContent = labelOf(el);
    input.value = "";
    updateSendState();
    popover.hidden = false;
    placeHighlight(el);

    const rect = el.getBoundingClientRect();
    const width = popover.offsetWidth || 320;
    const height = popover.offsetHeight || 180;
    let left = Math.min(Math.max(8, rect.left), window.innerWidth - width - 8);
    let top = rect.bottom + 8;
    if (top + height > window.innerHeight - 8) {
      top = Math.max(8, rect.top - height - 8);
    }
    popover.style.left = `${left}px`;
    popover.style.top = `${top}px`;
    input.focus();
  }

  function closePopover() {
    const { popover } = nodes();
    if (popover) popover.hidden = true;
    state.target = null;
    if (!state.inspecting) hideHover();
  }

  // ------------------------------------------------------------ comments

  function renderList() {
    const { list } = nodes();
    if (!list) return;
    list.replaceChildren();
    if (!state.comments.length) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = t("ยังไม่มีคอมเมนต์");
      list.appendChild(empty);
      return;
    }
    for (const item of state.comments) {
      const row = document.createElement("li");
      row.className = "review-item";

      const element = document.createElement("span");
      element.className = "review-item-element";
      element.textContent = item.target;

      const comment = document.createElement("span");
      comment.className = "review-item-comment";
      comment.textContent = item.comment;

      const meta = document.createElement("span");
      meta.className = "review-item-meta";
      meta.textContent = item.time;

      row.append(element, comment, meta);
      list.appendChild(row);
    }
  }

  function toast(message, type = "success") {
    const container = $("#toast-container");
    if (!container) return;
    const item = document.createElement("div");
    item.className = `toast toast-${type}`;
    item.textContent = message;
    container.appendChild(item);
    setTimeout(() => {
      item.classList.add("toast-out");
      setTimeout(() => item.remove(), 260);
    }, 2600);
  }

  function buildPrompt(el, comment) {
    return [
      "ช่วยแก้ UI ตามคอมเมนต์รีวิวนี้:",
      `element: ${pathOf(el)}`,
      `selector: ${shortOf(el)}`,
      `หน้า: ${location.pathname}`,
      `คอมเมนต์: ${comment}`,
    ].join("\n");
  }

  function sendComment() {
    const { input } = nodes();
    if (!input) return;
    const comment = input.value.trim();
    if (!comment) {
      toast(t("ยังไม่ได้พิมพ์คอมเมนต์"), "error");
      return;
    }
    const el = state.target;
    if (!el) return;

    const prompt = buildPrompt(el, comment);
    state.comments.push({
      target: labelOf(el),
      comment,
      time: new Date().toLocaleTimeString(),
    });
    renderList();
    closePopover();

    if (window.PARApp && window.PARApp.submitPrompt) {
      window.PARApp.submitPrompt(prompt).catch(() => {});
      toast(t("ส่งคอมเมนต์ให้ agent แล้ว"));
    } else {
      const composer = $("#prompt");
      if (composer) {
        composer.value = prompt;
        composer.dispatchEvent(new Event("input", { bubbles: true }));
      }
      toast(t("ส่งคอมเมนต์ให้ agent แล้ว"));
    }
    stopInspecting();
  }

  // ------------------------------------------------------------ inspect mode

  function setStatus() {
    const { toggle, status } = nodes();
    if (toggle) {
      toggle.textContent = state.inspecting ? t("หยุดตรวจสอบ") : t("เริ่มตรวจสอบ");
    }
    if (status) {
      status.textContent = state.inspecting
        ? t("กำลังตรวจสอบ — ชี้ที่ element แล้วคลิกเพื่อคอมเมนต์")
        : t("ปิดโหมดตรวจสอบ");
      status.classList.toggle("is-active", state.inspecting);
    }
    document.body.classList.toggle("review-inspecting", state.inspecting);
  }

  function startInspecting() {
    if (state.inspecting) return;
    state.inspecting = true;
    setStatus();
  }

  function stopInspecting() {
    if (!state.inspecting) return;
    state.inspecting = false;
    closePopover();
    hideHover();
    setStatus();
  }

  function toggleInspecting() {
    if (state.inspecting) stopInspecting();
    else startInspecting();
  }

  // ------------------------------------------------------------ events

  function bind() {
    const { toggle, previewBtn, popoverClose, input, send } = nodes();
    if (toggle) toggle.addEventListener("click", toggleInspecting);
    if (previewBtn) {
      previewBtn.addEventListener("click", () => {
        stopInspecting();
        if (window.PARWorkspace && typeof window.PARWorkspace.open === "function") {
          window.PARWorkspace.open("preview");
        } else if (window.PARPreview && typeof window.PARPreview.open === "function") {
          window.PARPreview.open();
        }
        if (window.PARPreviewApp && typeof window.PARPreviewApp.setInspect === "function") {
          requestAnimationFrame(() => window.PARPreviewApp.setInspect(true));
        }
      });
    }
    if (popoverClose) popoverClose.addEventListener("click", closePopover);
    if (input) {
      input.addEventListener("input", updateSendState);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
          event.preventDefault();
          sendComment();
        }
      });
    }
    if (send) send.addEventListener("click", sendComment);

    document.addEventListener(
      "pointermove",
      (event) => {
        if (!state.inspecting) return;
        scheduleHover(event.clientX, event.clientY);
      },
      true
    );

    document.addEventListener(
      "click",
      (event) => {
        if (!state.inspecting) return;
        const target = event.target;
        if (target && target.closest && target.closest("#review-popover")) return;
        const el = eligible(target);
        if (!el) {
          closePopover();
          hideHover();
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        openPopover(el);
      },
      true
    );

    document.addEventListener(
      "keydown",
      (event) => {
        if (event.key !== "Escape") return;
        if (state.target) {
          closePopover();
          event.stopPropagation();
        } else if (state.inspecting) {
          stopInspecting();
        }
      },
      true
    );

    window.addEventListener("resize", () => {
      hideHover();
      if (state.target) placeHighlight(state.target);
    });

    document.addEventListener("par:workspace-change", (event) => {
      const detail = event.detail || {};
      if (detail.open && detail.active === "review") startInspecting();
      else if (detail.active !== "review" || !detail.open) stopInspecting();
    });

    document.addEventListener("par:langchange", () => {
      setStatus();
      renderList();
    });
  }

  function init() {
    bind();
    setStatus();
    renderList();
  }

  window.PARReview = {
    init,
    start: startInspecting,
    stop: stopInspecting,
    toggle: toggleInspecting,
    getComments: () => state.comments.slice(),
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
