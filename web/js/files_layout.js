/* Collapsible + resizable file tree for the Open file / Editor view.
 * Classic script loaded after files.js. Pure view state (localStorage only),
 * never sent to the server or stored with the session.
 */
(() => {
  "use strict";
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const MIN_WIDTH = 160;
  const MAX_WIDTH = 520;
  const DEFAULT_WIDTH = 232;

  const state = { collapsed: false, width: DEFAULT_WIDTH };
  let drag = null;

  function split() { return $("#files-split"); }
  function explorer() { return $("#files-explorer"); }
  function resizer() { return $("#files-resizer"); }
  function toggleButtons() {
    return Array.from(document.querySelectorAll("[data-files-tree-toggle]"));
  }

  function load() {
    try {
      state.collapsed = localStorage.getItem("noneit.fileTree.collapsed") === "true";
      const width = Number(localStorage.getItem("noneit.fileTree.width"));
      if (Number.isFinite(width) && width > 0) state.width = Math.round(width);
    } catch (_) {
      /* ignore malformed storage */
    }
  }

  function save() {
    try {
      localStorage.setItem("noneit.fileTree.collapsed", state.collapsed ? "true" : "false");
      localStorage.setItem("noneit.fileTree.width", String(clampWidth(state.width)));
    } catch (_) {
      /* storage may be unavailable */
    }
  }

  function maxWidth() {
    const host = split();
    const total = host ? host.getBoundingClientRect().width : 0;
    if (!total) return MAX_WIDTH;
    return Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.floor(total * 0.5)));
  }

  function clampWidth(value) {
    return Math.min(Math.max(Math.round(value), MIN_WIDTH), maxWidth());
  }

  function isNarrow() {
    const host = split();
    return Boolean(host && host.clientWidth > 0 && host.clientWidth <= 470);
  }

  function syncButton(button) {
    const key = state.collapsed ? "แสดงแถบไฟล์" : "ซ่อนแถบไฟล์";
    const label = t(key);
    button.setAttribute("aria-expanded", state.collapsed ? "false" : "true");
    button.setAttribute("aria-label", label);
    button.setAttribute("title", label);
    button.setAttribute("data-i18n-title", key);
    button.setAttribute("data-i18n-aria-label", key);
  }

  function apply() {
    const host = split();
    if (!host) return;
    const tree = explorer();
    const handle = resizer();
    const narrow = isNarrow();
    const collapsed = state.collapsed && !narrow;
    const width = clampWidth(state.width);
    host.classList.toggle("is-tree-collapsed", collapsed);
    if (tree) {
      tree.hidden = collapsed;
      tree.style.width = narrow ? "" : (collapsed ? "0px" : `${width}px`);
    }
    if (handle) {
      handle.hidden = collapsed || narrow;
      handle.setAttribute("aria-valuemin", String(MIN_WIDTH));
      handle.setAttribute("aria-valuemax", String(maxWidth()));
      handle.setAttribute("aria-valuenow", String(width));
    }
    for (const button of toggleButtons()) syncButton(button);
  }

  function toggle(force) {
    state.collapsed = typeof force === "boolean" ? force : !state.collapsed;
    if (!state.collapsed) state.width = clampWidth(state.width || DEFAULT_WIDTH);
    apply();
    save();
  }

  function setWidth(value) {
    state.width = clampWidth(value);
    apply();
  }

  function onWideToggle() {
    const host = split();
    const tree = explorer();
    if (!host || !tree || state.collapsed) return;
    if (host.classList.contains("is-wide")) {
      tree.style.width = "";
      return;
    }
    tree.style.width = `${clampWidth(state.width)}px`;
  }

  function onPointerDown(event) {
    if (state.collapsed || isNarrow() || (event.button !== undefined && event.button !== 0)) return;
    const host = split();
    const tree = explorer();
    const handle = resizer();
    if (!host || !tree || !handle) return;
    const hostRect = host.getBoundingClientRect();
    const treeRect = tree.getBoundingClientRect();
    const treeOnRight = treeRect.left + treeRect.width / 2 >= hostRect.left + hostRect.width / 2;
    drag = {
      pointerId: event.pointerId,
      atRight: treeOnRight,
      left: hostRect.left,
      right: hostRect.right,
    };
    const wideBtn = $("#files-expand");
    if (host.classList.contains("is-wide")) {
      host.classList.remove("is-wide");
      if (wideBtn) wideBtn.setAttribute("aria-pressed", "false");
    }
    host.classList.add("is-tree-resizing");
    if (handle.setPointerCapture) {
      try { handle.setPointerCapture(event.pointerId); } catch (_) { /* ignore */ }
    }
    event.preventDefault();
  }

  function onPointerMove(event) {
    if (!drag || event.pointerId !== drag.pointerId) return;
    const tree = explorer();
    const handle = resizer();
    if (!tree || !handle) return;
    const width = clampWidth(drag.atRight ? drag.right - event.clientX : event.clientX - drag.left);
    state.width = width;
    tree.style.width = `${width}px`;
    handle.setAttribute("aria-valuenow", String(width));
    handle.setAttribute("aria-valuemax", String(maxWidth()));
  }

  function onPointerUp(event) {
    if (!drag || (event && event.pointerId !== drag.pointerId)) return;
    drag = null;
    document.querySelector("#files-split")?.classList.remove("is-tree-resizing");
    save();
  }

  function onKeyDown(event) {
    const step = event.shiftKey ? 40 : 16;
    // Desktop (>= 900px) uses flex-direction: row-reverse so the tree sits on the right:
    // ArrowLeft visually expands the tree, ArrowRight visually shrinks it.
    const treeOnRight = window.innerWidth >= 900;
    let next = null;
    if (event.key === "ArrowLeft") next = treeOnRight ? state.width + step : state.width - step;
    else if (event.key === "ArrowRight") next = treeOnRight ? state.width - step : state.width + step;
    else if (event.key === "Home") next = MIN_WIDTH;
    else if (event.key === "End") next = maxWidth();
    else return;
    event.preventDefault();
    setWidth(next);
    save();
  }

  function init() {
    load();
    for (const button of toggleButtons()) {
      button.addEventListener("click", () => toggle());
    }
    const handle = resizer();
    if (handle) {
      handle.addEventListener("pointerdown", onPointerDown);
      handle.addEventListener("pointermove", onPointerMove);
      handle.addEventListener("pointerup", onPointerUp);
      handle.addEventListener("pointercancel", onPointerUp);
      handle.addEventListener("dblclick", () => { setWidth(DEFAULT_WIDTH); save(); });
      handle.addEventListener("keydown", onKeyDown);
    }
    window.addEventListener("resize", () => {
      if (!drag) apply();
    });
    const host = split();
    if (host && typeof ResizeObserver === "function") {
      new ResizeObserver(() => {
        if (!drag) apply();
      }).observe(host);
    }
    apply();
  }

  window.PARFilesLayout = { toggle, apply, onWideToggle, state };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
