/* Desktop workspace pane (OpenCode-style split layout).
 * Classic script loaded before app.js. Manages the right-side tab bar,
 * resizable width, "+" tab menu, and keeps the existing Preview / Files /
 * Approvals drawers docked as tabs on desktop (>= 900px).
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const STORAGE_KEY = "par_workspace_v1";
  const MIN_WIDTH = 300;
  const CHAT_MIN_WIDTH = 268;
  const DEFAULT_WIDTH = 480;
  const PANEL_CLASS = {
    preview: "preview-open",
    files: "files-open",
    approvals: "approvals-open",
  };
  const DRAWER_TABS = ["preview", "files", "approvals"];
  const TAB_ORDER = ["preview", "files", "approvals", "browser", "terminal"];
  const svg = (body) =>
    `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const ICONS = {
    preview: svg('<rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8M12 18v3"/>'),
    browser: svg('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18"/>'),
    terminal: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M13 15h4"/>'),
    files: svg('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
    approvals: svg('<path d="M20 6 9 17l-5-5"/>'),
    tasks: svg('<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'),
    collapse: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>'),
  };
  const TABS = {
    preview: { icon: "preview", label: "พรีวิว", kind: "drawer" },
    files: { icon: "files", label: "Open file", kind: "drawer" },
    approvals: { icon: "approvals", label: "รออนุมัติ", kind: "drawer" },
    browser: { icon: "browser", label: "เบราว์เซอร์", kind: "panel" },
    terminal: { icon: "terminal", label: "เทอร์มินัล", kind: "panel" },
    tasks: { icon: "tasks", label: "Tasks", kind: "panel" },
  };
  const MENU_ITEMS = [
    { id: "browser", label: "Browser", sub: "เปิดเว็บในเบราว์เซอร์ของ workspace", shortcut: "CTRL ALT B" },
    { id: "terminal", label: "Terminal", sub: "เปิดเทอร์มินัลในโปรเจกต์", shortcut: "CTRL ALT T" },
    { id: "files", label: "Open file", sub: "เปิดไฟล์และโฟลเดอร์ใน workspace", shortcut: "CTRL ALT P" },
  ];
  const SHORTCUTS = { b: "browser", t: "terminal", p: "files" };
  const DEFAULT_TABS = ["preview", "files", "approvals"];

  // Tab lifecycle: Phases 2/3 tabs (Preview, Browser) register cleanup here.
  const lifecycle = new Map();
  const mounted = new Set();

  function fireHook(id, hook) {
    const fn = lifecycle.get(id)?.[hook];
    if (typeof fn !== "function") return;
    try {
      fn(id);
    } catch (error) {
      console.error(`[workspace] ${id}.${hook} failed`, error);
    }
  }

  function dispatchTabEvent(id, event) {
    document.dispatchEvent(
      new CustomEvent("par:workspace-tab", { detail: { id, event } })
    );
  }

  function registerLifecycle(id, hooks = {}) {
    if (!TABS[id] || !hooks || typeof hooks !== "object") return () => {};
    const existing = lifecycle.get(id) || {};
    lifecycle.set(id, { ...existing, ...hooks });
    return () => {
      const current = lifecycle.get(id);
      if (!current) return;
      for (const key of Object.keys(hooks)) {
        if (current[key] === hooks[key]) delete current[key];
      }
    };
  }

  const state = {
    width: DEFAULT_WIDTH,
    tabs: [...DEFAULT_TABS],
    active: "preview",
    open: true,
  };
  let lastPresent = new Set();
  let observer = null;

  // ------------------------------------------------------------ state

  function maxWidth() {
    return Math.max(
      MIN_WIDTH,
      Math.min(window.innerWidth - CHAT_MIN_WIDTH, 1600)
    );
  }

  function clampWidth(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return DEFAULT_WIDTH;
    return Math.min(Math.max(Math.round(n), MIN_WIDTH), maxWidth());
  }

  function loadState() {
    try {
      const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (raw && typeof raw === "object") {
        if (Number.isFinite(raw.width)) {
          state.width = Math.max(MIN_WIDTH, Math.min(1600, Math.round(raw.width)));
        }
        if (Array.isArray(raw.tabs)) {
          const valid = raw.tabs.filter(
            (id, index, list) => TABS[id] && list.indexOf(id) === index
          );
          if (valid.length) state.tabs = valid;
        }
        if (typeof raw.active === "string" && TABS[raw.active]) {
          state.active = raw.active;
        } else if (raw.active === "review") {
          // Removed legacy tab: returning users land on Preview/Files instead of a blank pane.
          state.active = state.tabs.includes("preview")
            ? "preview"
            : state.tabs.includes("files")
              ? "files"
              : state.tabs[0] || "preview";
        }
        if (typeof raw.open === "boolean") state.open = raw.open;
      }
    } catch {
      /* ignore corrupt or unavailable storage */
    }
    if (!state.tabs.length) state.tabs = [...DEFAULT_TABS];
    if (!state.tabs.includes(state.active)) state.active = state.tabs[0];
  }

  function saveState() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          version: 3,
          width: state.width,
          tabs: state.tabs,
          active: state.active,
          open: state.open,
        })
      );
    } catch {
      /* private mode: keep working in memory */
    }
  }

  function applyWidth() {
    document.documentElement.style.setProperty(
      "--workspace-width",
      `${state.width}px`
    );
    const resizer = $("#workspace-resizer");
    if (resizer) {
      resizer.setAttribute("aria-valuemin", String(MIN_WIDTH));
      resizer.setAttribute("aria-valuemax", String(maxWidth()));
      resizer.setAttribute("aria-valuenow", String(state.width));
    }
  }

  // ------------------------------------------------------------ render

  function renderTabs() {
    const box = $("#workspace-tabs");
    if (!box) return;
    box.replaceChildren();
    for (const id of state.tabs) {
      const meta = TABS[id];
      if (!meta) continue;
      const label = t(meta.label);
      const isActive = state.open && state.active === id;

      const tab = document.createElement("div");
      tab.className = "workspace-tab";
      tab.classList.toggle("is-active", isActive);
      tab.dataset.tab = id;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "workspace-tab-btn";
      btn.id = `workspace-tab-${id}`;
      btn.setAttribute("aria-pressed", String(isActive));
      btn.setAttribute("aria-controls", `workspace-panel-${id}`);
      btn.title = label;
      btn.addEventListener("click", () => openTab(id));

      const icon = document.createElement("span");
      icon.className = "workspace-tab-icon";
      icon.innerHTML = ICONS[meta.icon] || "";
      const title = document.createElement("span");
      title.className = "workspace-tab-title";
      title.textContent = label;
      btn.append(icon, title);

      const close = document.createElement("button");
      close.type = "button";
      close.className = "workspace-tab-close";
      close.textContent = "×";
      close.setAttribute("aria-label", t("ปิดแท็บ {name}", { name: label }));
      close.title = t("ปิดแท็บ {name}", { name: label });
      close.addEventListener("click", (event) => {
        event.stopPropagation();
        closeTab(id);
      });

      tab.addEventListener("mousedown", (event) => {
        if (event.button === 1) event.preventDefault();
      });
      tab.addEventListener("auxclick", (event) => {
        if (event.button !== 1) return;
        event.preventDefault();
        closeTab(id);
      });

      tab.append(btn, close);
      box.appendChild(tab);
    }
  }

  function renderPanels() {
    if (
      window.PARWorkspaceSplit &&
      typeof window.PARWorkspaceSplit.isActive === "function" &&
      window.PARWorkspaceSplit.isActive() &&
      window.PARWorkspaceSplit.sync() !== false
    ) {
      return;
    }
    document.querySelectorAll(".workspace-tab-panel").forEach((panel) => {
      const id = panel.dataset.tabPanel;
      panel.hidden = !(state.open && state.active === id);
    });
  }

  function syncTopTabs() {
    document.querySelectorAll(".view-tab").forEach((tab) => {
      tab.classList.remove("is-active");
    });
    let activeId = "view-tab-chat";
    if (state.open && state.active === "preview") activeId = "view-tab-preview";
    else if (state.open && state.active === "files") activeId = "view-tab-files";
    else if (state.open && ["browser", "terminal"].includes(state.active)) {
      activeId = "view-tab-more";
    }
    const active = document.getElementById(activeId);
    if (active) active.classList.add("is-active");
  }

  function updateMenuButton() {
    const menu = $("#workspace-menu");
    const btn = $("#workspace-add");
    if (btn && menu) btn.setAttribute("aria-expanded", String(!menu.hidden));
    const moreMenu = $("#view-tab-more-menu");
    const moreBtn = $("#view-tab-more");
    if (moreBtn && moreMenu) moreBtn.setAttribute("aria-expanded", String(!moreMenu.hidden));
  }

  let lastNotified = "";

  function syncBackdrop() {
    const backdrop = $("#backdrop");
    if (!backdrop) return;
    const shelfOpen =
      document.body.classList.contains("sidebar-open") && window.innerWidth < 900;
    const otherDrawer =
      document.body.classList.contains("traces-open") ||
      document.body.classList.contains("scheduler-open");
    backdrop.hidden = !(shelfOpen || otherDrawer);
  }

  function render() {
    applyWidth();
    document.body.classList.toggle("workspace-open", state.open);
    renderTabs();
    renderPanels();
    syncTopTabs();
    updateMenuButton();
    syncBackdrop();
    const key = `${state.open}:${state.active}`;
    if (key !== lastNotified) {
      lastNotified = key;
      document.dispatchEvent(
        new CustomEvent("par:workspace-change", {
          detail: { active: state.active, open: state.open },
        })
      );
    }
  }

  // ------------------------------------------------------------ panel sync

  function clearDrawerClasses() {
    for (const id of DRAWER_TABS) {
      document.body.classList.remove(PANEL_CLASS[id]);
    }
  }

  function activateDrawerState(id) {
    if (!state.tabs.includes(id)) state.tabs.push(id);
    state.active = id;
    state.open = true;
    saveState();
    render();
  }

  function syncFromBody(preferred) {
    const present = DRAWER_TABS.filter((id) =>
      document.body.classList.contains(PANEL_CLASS[id])
    );
    if (preferred && present.includes(preferred)) {
      lastPresent = new Set(present);
      activateDrawerState(preferred);
      return;
    }
    if (present.length === 1) {
      lastPresent = new Set(present);
      activateDrawerState(present[0]);
      return;
    }
    if (!present.length) {
      lastPresent = new Set();
      if (state.open && DRAWER_TABS.includes(state.active)) {
        state.open = false;
        saveState();
        render();
      }
      return;
    }
    const keep =
      preferred && present.includes(preferred)
        ? preferred
        : present.includes(state.active)
          ? state.active
          : present[0];
    for (const id of present) {
      if (id !== keep) document.body.classList.remove(PANEL_CLASS[id]);
    }
    lastPresent = new Set([keep]);
    activateDrawerState(keep);
  }

  function observeBody() {
    observer = new MutationObserver(() => {
      const present = DRAWER_TABS.filter((id) =>
        document.body.classList.contains(PANEL_CLASS[id])
      );
      const same =
        present.length === lastPresent.size &&
        present.every((id) => lastPresent.has(id));
      if (same) return;

      const added = present.filter((id) => !lastPresent.has(id));
      if (present.length > 1) {
        const keep = added.length
          ? added[added.length - 1]
          : present.includes(state.active)
            ? state.active
            : present[0];
        for (const id of present) {
          if (id !== keep) document.body.classList.remove(PANEL_CLASS[id]);
        }
        lastPresent = new Set([keep]);
        activateDrawerState(keep);
        return;
      }
      if (added.length) {
        lastPresent = new Set(present);
        activateDrawerState(added[added.length - 1]);
        return;
      }
      lastPresent = new Set(present);
      if (present.length === 1) {
        activateDrawerState(present[0]);
      } else if (
        !present.length &&
        state.open &&
        DRAWER_TABS.includes(state.active)
      ) {
        state.open = false;
        saveState();
        render();
      }
    });
    observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  }

  // ------------------------------------------------------------ open / close

  function openTabContent(id) {
    const meta = TABS[id];
    if (!meta) return;
    if (meta.kind !== "drawer") {
      state.active = id;
      state.open = true;
      saveState();
      clearDrawerClasses();
      lastPresent = new Set();
      render();
      return;
    }
    const cls = PANEL_CLASS[id];
    if (document.body.classList.contains(cls)) {
      syncFromBody(id);
      return;
    }
    clearDrawerClasses();
    state.active = id;
    state.open = true;
    saveState();
    if (id === "preview" && window.PARPreview) {
      window.PARPreview.open({ fromWorkspace: true });
    } else if (id === "files" && window.PARFiles && window.PARFiles.open) {
      window.PARFiles.open({ fromWorkspace: true });
    } else if (
      id === "approvals" &&
      window.PARApp &&
      window.PARApp.openApprovals
    ) {
      window.PARApp.openApprovals();
    } else {
      document.body.classList.add(cls);
    }
    syncFromBody(id);
  }

  function openTab(id) {
    if (!TABS[id]) return;
    if (!state.tabs.includes(id)) state.tabs.push(id);
    state.active = id;
    state.open = true;
    saveState();
    render();
    openTabContent(id);
    if (!mounted.has(id)) {
      mounted.add(id);
      fireHook(id, "onMount");
      dispatchTabEvent(id, "mount");
      if (id === "tasks" && window.PARTaskOutputUI && window.PARApp?.state) {
        window.PARTaskOutputUI.init(window.PARApp.state.sessionId);
      }
    }
    fireHook(id, "onActivate");
    dispatchTabEvent(id, "activate");
  }

  function ensureMounted(id) {
    if (!TABS[id]) return;
    if (!state.tabs.includes(id)) {
      state.tabs.push(id);
      saveState();
      renderTabs();
    }
    if (!mounted.has(id)) {
      mounted.add(id);
      fireHook(id, "onMount");
      dispatchTabEvent(id, "mount");
    }
    fireHook(id, "onActivate");
    dispatchTabEvent(id, "activate");
  }

  function closeTab(id) {
    const index = state.tabs.indexOf(id);
    if (index === -1) return;
    state.tabs.splice(index, 1);
    if (mounted.has(id)) {
      mounted.delete(id);
      fireHook(id, "onDestroy");
      dispatchTabEvent(id, "destroy");
    }
    if (state.active !== id) {
      saveState();
      render();
      return;
    }
    if (!state.tabs.length) {
      state.open = false;
      clearDrawerClasses();
      lastPresent = new Set();
      saveState();
      render();
      return;
    }
    const next = state.tabs[Math.min(index, state.tabs.length - 1)];
    state.active = next;
    state.open = true;
    saveState();
    openTabContent(next);
  }

  function closePane() {
    state.open = false;
    clearDrawerClasses();
    lastPresent = new Set();
    saveState();
    render();
  }

  function resetPresent() {
    lastPresent = new Set();
  }

  window.PARWorkspaceCore = {
    state,
    MIN_WIDTH,
    CHAT_MIN_WIDTH,
    DEFAULT_WIDTH,
    ICONS,
    TABS,
    MENU_ITEMS,
    SHORTCUTS,
    maxWidth,
    clampWidth,
    loadState,
    saveState,
    applyWidth,
    render,
    clearDrawerClasses,
    observeBody,
    openTabContent,
    openTab,
    ensureMounted,
    closeTab,
    closePane,
    syncFromBody,
    registerLifecycle,
    resetPresent,
  };
})();

