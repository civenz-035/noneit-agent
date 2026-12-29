/* Workspace Split Pane: mount the real tool panels into Slot A / Slot B.
 * Never clones panels (no duplicate IDs); the same DOM nodes are moved
 * between slots and swapped when both slots pick the same tool.
 */
(() => {
  "use strict";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const STORAGE_KEY = "par_workspace_split_v1";
  const TOOLS = ["files", "preview", "browser", "terminal"];
  const TOOL_LABELS = { files: "Open file", preview: "พรีวิว", browser: "เบราว์เซอร์", terminal: "เทอร์มินัล" };
  const MIN_RATIO = 0.25, MAX_RATIO = 0.75, MOBILE_MAX = 768, DIVIDER_PX = 6;
  const state = { enabled: false, orientation: "horizontal", ratio: 0.5, slotA: "files", slotB: "terminal" };
  let splitEl = null, drag = null, bound = false, resizeRaf = 0, fitRaf = 0;
  let lastActive = new Set();
  function clampRatio(value) {
    const n = Number(value);
    return Number.isFinite(n) ? Math.min(MAX_RATIO, Math.max(MIN_RATIO, n)) : 0.5;
  }
  function isMobile() { return window.matchMedia(`(max-width: ${MOBILE_MAX}px)`).matches; }
  function workspaceState() { return window.PARWorkspaceCore ? window.PARWorkspaceCore.state : null; }
  function panelFor(id) { return document.querySelector(`.workspace-tab-panel[data-tab-panel="${id}"]`); }
  function defaultSlotB(slotA) { return slotA === "files" ? "terminal" : slotA === "terminal" ? "files" : "terminal"; }
  function isActive() { return state.enabled && !isMobile() && Boolean(splitEl && splitEl.isConnected); }
  function load() {
    try {
      const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (!raw || typeof raw !== "object") return;
      state.enabled = Boolean(raw.enabled);
      state.orientation = raw.orientation === "vertical" ? "vertical" : "horizontal";
      state.ratio = clampRatio(raw.ratio);
      if (TOOLS.includes(raw.slotB)) state.slotB = raw.slotB;
    } catch { /* ignore corrupt or unavailable storage */ }
  }
  function save() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); }
    catch { /* private mode: keep working in memory */ }
  }
  function markTabs() {
    const ws = workspaceState(), active = ws ? ws.active : "";
    $$(".workspace-tab").forEach((tab) => {
      const on = tab.dataset.tab === active;
      tab.classList.toggle("is-active", on);
      const btn = $(".workspace-tab-btn", tab);
      if (btn) btn.setAttribute("aria-pressed", String(on));
    });
  }
  function fitAll() {
    fitRaf = 0;
    if (!isActive()) return;
    try { window.PARFiles?._layoutEditor?.(); } catch (_) {}
    try { window.PARTerminal?.fit?.(); } catch (_) {}
  }
  function scheduleFit() {
    if (fitRaf) cancelAnimationFrame(fitRaf);
    fitRaf = requestAnimationFrame(() => { fitRaf = requestAnimationFrame(fitAll); });
  }
  function applyLayout() {
    if (!splitEl) return;
    splitEl.dataset.orientation = state.orientation;
    const slotA = $('[data-split-slot="a"]', splitEl), slotB = $('[data-split-slot="b"]', splitEl);
    if (slotA) slotA.style.flex = `0 0 calc((100% - ${DIVIDER_PX}px) * ${state.ratio.toFixed(4)})`;
    if (slotB) slotB.style.flex = "1 1 0";
    const divider = $("#workspace-split-divider", splitEl);
    if (divider) {
      divider.setAttribute("aria-orientation", state.orientation === "horizontal" ? "vertical" : "horizontal");
      divider.setAttribute("aria-valuenow", String(Math.round(state.ratio * 100)));
    }
  }
  function onDividerMove(event) {
    if (!drag || !splitEl) return;
    const rect = splitEl.getBoundingClientRect();
    const raw = state.orientation === "horizontal"
      ? (event.clientX - rect.left) / Math.max(1, rect.width)
      : (event.clientY - rect.top) / Math.max(1, rect.height);
    state.ratio = clampRatio(raw);
    applyLayout();
    scheduleFit();
  }
  function onDividerUp(event) {
    if (!drag) return;
    drag = null;
    document.body.classList.remove("workspace-split-dragging");
    try { event.currentTarget.releasePointerCapture(event.pointerId); } catch (_) {}
    save();
    scheduleFit();
  }
  function onDividerDown(event) {
    if (!splitEl || (event.button !== undefined && event.button !== 0)) return;
    event.preventDefault();
    drag = { pointerId: event.pointerId };
    document.body.classList.add("workspace-split-dragging");
    try { event.currentTarget.setPointerCapture(event.pointerId); } catch (_) {}
  }
  function buildSlot(key) {
    const section = document.createElement("section");
    section.className = "workspace-split-slot"; section.dataset.splitSlot = key;
    const head = document.createElement("div");
    head.className = "workspace-split-head";
    const label = document.createElement("span");
    label.className = "workspace-split-slot-label";
    label.textContent = t("แผง {slot}", { slot: key.toUpperCase() });
    const select = document.createElement("select");
    select.className = "workspace-split-tool"; select.dataset.slot = key;
    select.setAttribute("aria-label", t("เครื่องมือของแผง {slot}", { slot: key.toUpperCase() }));
    for (const id of TOOLS) {
      const option = document.createElement("option");
      option.value = id; option.textContent = t(TOOL_LABELS[id]);
      select.appendChild(option);
    }
    select.addEventListener("change", () => setSlot(key, select.value));
    head.append(label, select);
    const pane = document.createElement("div");
    pane.className = "workspace-split-pane"; pane.dataset.splitPane = key;
    section.append(head, pane);
    return section;
  }
  function ensureDom() {
    const bodies = $("#workspace-bodies");
    if (!bodies) return null;
    if (splitEl && splitEl.parentElement === bodies) return splitEl;
    splitEl = document.createElement("div");
    splitEl.id = "workspace-split-root"; splitEl.className = "workspace-split";
    const divider = document.createElement("div");
    divider.id = "workspace-split-divider"; divider.className = "workspace-split-divider";
    divider.setAttribute("role", "separator"); divider.tabIndex = 0;
    divider.setAttribute("aria-label", t("ลากเพื่อปรับขนาดแผง"));
    divider.setAttribute("aria-valuemin", "25"); divider.setAttribute("aria-valuemax", "75");
    for (const [name, fn] of [["pointerdown", onDividerDown], ["pointermove", onDividerMove],
      ["pointerup", onDividerUp], ["pointercancel", onDividerUp]]) divider.addEventListener(name, fn);
    splitEl.append(buildSlot("a"), divider, buildSlot("b"));
    bodies.appendChild(splitEl);
    return splitEl;
  }
  function mountPanel(tool, slotKey) {
    const panel = panelFor(tool);
    const pane = splitEl ? $(`.workspace-split-pane[data-split-pane="${slotKey}"]`, splitEl) : null;
    if (!panel || !pane) return;
    if (panel.parentElement !== pane) pane.appendChild(panel);
    panel.hidden = false;
  }
  function parkPanel(tool) {
    const panel = panelFor(tool);
    const bodies = $("#workspace-bodies");
    if (!panel || !bodies) return;
    if (panel.parentElement !== bodies) bodies.appendChild(panel);
    panel.hidden = true;
  }
  function sync() {
    if (!isActive()) return false;
    const ws = workspaceState();
    if (ws && ws.active && !TOOLS.includes(ws.active)) {
      state.enabled = false;
      save();
      collapseDom();
      updateButtons();
      return false;
    }
    const active = ws && TOOLS.includes(ws.active) ? ws.active : null;
    if (active) {
      if (active === state.slotB && active !== state.slotA) {
        const previousA = state.slotA;
        state.slotA = active;
        state.slotB = previousA;
        save();
      } else if (active !== state.slotA) {
        state.slotA = active;
        if (state.slotB === state.slotA) state.slotB = defaultSlotB(state.slotA);
      }
    }
    if (state.slotB === state.slotA) state.slotB = defaultSlotB(state.slotA);
    for (const id of TOOLS) {
      if (id === state.slotA) mountPanel(id, "a");
      else if (id === state.slotB) mountPanel(id, "b");
      else parkPanel(id);
    }
    const selA = $('.workspace-split-tool[data-slot="a"]', splitEl);
    const selB = $('.workspace-split-tool[data-slot="b"]', splitEl);
    if (selA) selA.value = state.slotA;
    if (selB) selB.value = state.slotB;
    applyLayout();
    markTabs();
    const showing = new Set([state.slotA, state.slotB]);
    for (const id of showing) {
      if (!lastActive.has(id)) window.PARWorkspace?.ensureMounted?.(id);
    }
    lastActive = showing;
    scheduleFit();
    return true;
  }
  function reflectSlotA() {
    const ws = workspaceState();
    if (!ws) return;
    ws.active = state.slotA;
    ws.open = true;
    window.PARWorkspaceCore?.saveState?.();
    markTabs();
  }
  function setSlot(key, tool) {
    if (!TOOLS.includes(tool)) return;
    if (key === "a") {
      if (tool === state.slotB) {
        state.slotB = state.slotA;
        state.slotA = tool;
      } else {
        state.slotA = tool;
      }
      reflectSlotA();
    } else if (tool === state.slotA) {
      state.slotA = state.slotB;
      state.slotB = tool;
      reflectSlotA();
    } else {
      state.slotB = tool;
    }
    save();
    sync();
  }
  function collapseDom() {
    const bodies = $("#workspace-bodies");
    if (splitEl) {
      for (const id of TOOLS) {
        const panel = panelFor(id);
        if (panel && bodies && panel.parentElement !== bodies) bodies.appendChild(panel);
      }
      splitEl.remove();
      splitEl = null;
    }
    lastActive = new Set();
    drag = null;
    document.body.classList.remove("workspace-split-dragging");
  }
  function updateButtons() {
    const toggle = $("#workspace-split-toggle"), orient = $("#workspace-split-orient");
    const active = state.enabled && !isMobile();
    if (toggle) { toggle.setAttribute("aria-pressed", String(active)); toggle.classList.toggle("is-active", active); }
    if (!orient) return;
    orient.hidden = !active;
    orient.textContent = state.orientation === "horizontal" ? "◫" : "▤";
    const key = state.orientation === "horizontal" ? "สลับเป็นบน/ล่าง" : "สลับเป็นซ้าย/ขวา";
    const label = t(key);
    orient.setAttribute("aria-label", label);
    orient.title = label;
    orient.dataset.i18nTitle = key;
    orient.dataset.i18nAriaLabel = key;
  }
  function enableSplit() {
    if (!ensureDom()) return;
    const ws = workspaceState();
    const wasUnsupported = ws && ws.active && !TOOLS.includes(ws.active);
    state.slotA = ws && TOOLS.includes(ws.active) ? ws.active : "files";
    if (!TOOLS.includes(state.slotB) || state.slotB === state.slotA) state.slotB = defaultSlotB(state.slotA);
    if (wasUnsupported) reflectSlotA();
    lastActive = new Set();
    applyLayout();
    updateButtons();
    sync();
  }
  function disableSplit(render = true) {
    collapseDom();
    updateButtons();
    if (render) window.PARWorkspace?.render?.();
  }
  function toggle() {
    state.enabled = !state.enabled;
    save();
    if (state.enabled && !isMobile()) enableSplit();
    else disableSplit(true);
    updateButtons();
  }
  function toggleOrientation() {
    state.orientation = state.orientation === "horizontal" ? "vertical" : "horizontal";
    applyLayout();
    updateButtons();
    save();
    scheduleFit();
  }
  function onWorkspaceChange() {
    if (!state.enabled || isMobile()) return;
    const ws = workspaceState();
    if (ws && ws.open && !splitEl) enableSplit();
    else if (splitEl) sync();
  }
  function onResize() {
    if (resizeRaf) cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(() => {
      resizeRaf = 0;
      if (!state.enabled) { updateButtons(); return; }
      if (isMobile()) {
        if (splitEl) { collapseDom(); window.PARWorkspace?.render?.(); }
        updateButtons();
        return;
      }
      if (!splitEl) enableSplit(); else scheduleFit();
      updateButtons();
    });
  }
  function init() {
    if (bound) return;
    bound = true;
    load();
    $("#workspace-split-toggle")?.addEventListener("click", toggle);
    $("#workspace-split-orient")?.addEventListener("click", toggleOrientation);
    window.addEventListener("resize", onResize);
    document.addEventListener("par:workspace-change", onWorkspaceChange);
    document.addEventListener("par:langchange", () => { updateButtons(); if (splitEl) { collapseDom(); enableSplit(); } });
    updateButtons();
    const ws = workspaceState();
    if (state.enabled && !isMobile() && (!ws || ws.open)) enableSplit();
  }
  window.PARWorkspaceSplit = {
    init, isActive, sync, toggle, toggleOrientation, setSlot,
    refresh: () => (splitEl ? sync() : undefined),
    getState: () => ({ ...state, active: isActive() }),
    TOOLS,
  };
})();
