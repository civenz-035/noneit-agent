/* Desktop workspace pane controls: tab menu, resizer, shortcuts, collapse.
 * Classic script loaded after workspace.js and before app.js.
 */
(() => {
  "use strict";
  const {
    state,
    MIN_WIDTH,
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
    closeTab,
    closePane,
    syncFromBody,
    registerLifecycle,
    resetPresent,
  } = window.PARWorkspaceCore;

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  // ------------------------------------------------------------ menu

  function renderMenu() {
    const menu = $("#workspace-menu");
    if (!menu) return;
    menu.replaceChildren();
    for (const item of MENU_ITEMS) {
      const meta = TABS[item.id];
      if (!meta) continue;
      const node = document.createElement("button");
      node.type = "button";
      node.className = "workspace-menu-item";
      node.setAttribute("role", "menuitem");
      node.dataset.tab = item.id;

      const icon = document.createElement("span");
      icon.className = "workspace-menu-icon";
      icon.innerHTML = ICONS[meta.icon] || "";
      const label = document.createElement("span");
      label.className = "workspace-menu-label";
      label.textContent = t(item.label);
      node.append(icon, label);
      const badge = document.createElement("span");
      badge.className = "workspace-menu-kbd";
      badge.textContent = item.shortcut;
      node.appendChild(badge);
      node.addEventListener("click", () => {
        closeMenu();
        openTab(item.id);
      });
      menu.appendChild(node);
    }

    const moreMenu = $("#view-tab-more-menu");
    if (!moreMenu) return;
    moreMenu.replaceChildren();
    for (const item of MENU_ITEMS) {
      const meta = TABS[item.id];
      if (!meta) continue;
      const node = document.createElement("button");
      node.type = "button";
      node.className = "workspace-menu-item";
      node.setAttribute("role", "menuitem");
      node.dataset.tab = item.id;

      const icon = document.createElement("span");
      icon.className = "workspace-menu-icon";
      icon.innerHTML = ICONS[meta.icon] || "";
      const label = document.createElement("span");
      label.className = "workspace-menu-label";
      label.textContent = t(item.label);
      node.append(icon, label);
      const badge = document.createElement("span");
      badge.className = "workspace-menu-kbd";
      badge.textContent = item.shortcut;
      node.appendChild(badge);
      node.addEventListener("click", () => {
        closeMoreMenu();
        openTab(item.id);
      });
      moreMenu.appendChild(node);
    }
  }

  function openMenu() {
    const menu = $("#workspace-menu");
    const btn = $("#workspace-add");
    if (!menu || !btn) return;
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    const first = menu.querySelector(".workspace-menu-item");
    if (first) first.focus();
  }

  function closeMenu() {
    const menu = $("#workspace-menu");
    const btn = $("#workspace-add");
    if (!menu || !btn) return;
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
  }

  function openMoreMenu() {
    const menu = $("#view-tab-more-menu");
    const btn = $("#view-tab-more");
    if (!menu || !btn) return;
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    const first = menu.querySelector(".workspace-menu-item");
    if (first) first.focus();
  }

  function closeMoreMenu() {
    const menu = $("#view-tab-more-menu");
    const btn = $("#view-tab-more");
    if (!menu || !btn) return;
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
  }

  function bindMenu() {
    const btn = $("#workspace-add");
    btn?.addEventListener("click", (event) => {
      event.stopPropagation();
      const menu = $("#workspace-menu");
      if (menu && menu.hidden) openMenu();
      else closeMenu();
    });
    const moreBtn = $("#view-tab-more");
    moreBtn?.addEventListener("click", (event) => {
      event.stopPropagation();
      const menu = $("#view-tab-more-menu");
      if (menu && menu.hidden) openMoreMenu();
      else closeMoreMenu();
    });
    ["#review-close", "#browser-close", "#terminal-close"].forEach((sel) => {
      $(sel)?.addEventListener("click", closePane);
    });
    document.addEventListener("click", (event) => {
      if (!event.target.closest || !event.target.closest(".workspace-add-wrap")) {
        closeMenu();
      }
      if (!event.target.closest || !event.target.closest(".view-tab-more-wrap")) {
        closeMoreMenu();
      }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closeMenu();
        closeMoreMenu();
      }
    });
  }

  // ------------------------------------------------------------ resizer

  function bindResizer() {
    const resizer = $("#workspace-resizer");
    if (!resizer) return;
    let drag = null;

    const applyDrag = (clientX) => {
      if (!drag) return;
      state.width = clampWidth(drag.startWidth + (drag.startX - clientX));
      applyWidth();
    };

    resizer.addEventListener("pointerdown", (event) => {
      if (window.innerWidth < 900) return;
      if (event.button !== undefined && event.button !== 0) return;
      drag = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startWidth: state.width,
      };
      document.body.classList.add("workspace-resizing");
      try {
        resizer.setPointerCapture(event.pointerId);
      } catch {
        /* older browsers */
      }
      event.preventDefault();
    });

    resizer.addEventListener("pointermove", (event) => {
      if (drag) applyDrag(event.clientX);
    });

    const finish = (event) => {
      if (!drag) return;
      drag = null;
      document.body.classList.remove("workspace-resizing");
      try {
        resizer.releasePointerCapture(event.pointerId);
      } catch {
        /* ignore */
      }
      saveState();
    };
    resizer.addEventListener("pointerup", finish);
    resizer.addEventListener("pointercancel", finish);

    resizer.addEventListener("dblclick", () => {
      state.width = clampWidth(DEFAULT_WIDTH);
      applyWidth();
      saveState();
    });

    resizer.addEventListener("keydown", (event) => {
      let next = null;
      if (event.key === "ArrowLeft") next = state.width + 24;
      else if (event.key === "ArrowRight") next = state.width - 24;
      else if (event.key === "Home") next = MIN_WIDTH;
      else if (event.key === "End") next = maxWidth();
      if (next === null) return;
      event.preventDefault();
      state.width = clampWidth(next);
      applyWidth();
      saveState();
    });
  }

  function bindShortcuts() {
    document.addEventListener(
      "keydown",
      (event) => {
        if (!(event.ctrlKey && event.altKey) || event.shiftKey || event.metaKey) return;
        const target = event.target;
        if (target && target.closest && target.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")) {
          return;
        }
        const id = SHORTCUTS[event.key.toLowerCase()];
        if (!id) return;
        event.preventDefault();
        openTab(id);
      },
      true
    );
  }

  function setCollapsed(collapsed) {
    state.open = !collapsed;
    saveState();
    if (!state.open) clearDrawerClasses();
    render();
    if (state.open) openTabContent(state.active);
  }

  function bindCollapse() {
    const btn = $("#workspace-collapse");
    if (!btn) return;
    btn.innerHTML = ICONS.collapse;
    btn.addEventListener("click", () => setCollapsed(!state.open));
  }

  // ------------------------------------------------------------ init

  function init() {
    loadState();
    if (window.innerWidth < 900) state.open = false;
    else state.width = clampWidth(state.width);
    renderMenu();
    bindMenu();
    bindResizer();
    bindShortcuts();
    bindCollapse();
    observeBody();
    render();
    document.addEventListener("par:langchange", () => {
      renderMenu();
      render();
    });
    window.addEventListener("resize", () => {
      if (window.innerWidth < 900) return;
      const clamped = clampWidth(state.width);
      if (clamped !== state.width) {
        state.width = clamped;
        applyWidth();
      }
    });
    if (window.innerWidth >= 900 && state.open) {
      const active = state.active;
      if (TABS[active] && TABS[active].kind !== "drawer") {
        clearDrawerClasses();
        resetPresent();
        render();
      } else {
        openTabContent(active);
      }
    }
  }

  window.PARWorkspace = {
    init,
    open: openTab,
    close: closePane,
    closeTab,
    syncFromBody,
    registerLifecycle,
    setCollapsed,
    getState: () => ({
      width: state.width,
      open: state.open,
      active: state.active,
      tabs: state.tabs.slice(),
    }),
  };
})();
