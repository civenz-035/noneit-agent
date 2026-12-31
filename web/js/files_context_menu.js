/* IDE-grade right-click file operations: context menu, clipboard, and keyboard shortcuts.
 * Classic script (no build step) loaded after files.js.
 * Exposes window.PARFilesMenu for delegation from files.js.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  // In-memory clipboard: { mode: "copy"|"cut", path, type, sessionKey }
  let clipboard = null;
  let menuEl = null;
  let cutRowEl = null; // Row with .is-cut visual feedback

  // Session key guards against cross-session paste
  function getSessionKey() {
    return window.PARWorkspacePicker?.getSessionId?.() || "local";
  }

  function api(path, options) {
    if (window.PARWorkspaceHttp?.fetch) return window.PARWorkspaceHttp.fetch(path, options);
    return fetch(path, { credentials: "same-origin", ...options });
  }

  function activeSessionId() {
    return window.PARWorkspacePicker?.getSessionId?.() || null;
  }

  function sessionQuerySuffix() {
    const sid = activeSessionId();
    return sid ? `session_id=${encodeURIComponent(sid)}` : "";
  }

  async function apiOps(op, body) {
    const sid = activeSessionId();
    const payload = { ...body };
    if (sid) payload.session_id = sid;

    const res = await api(`/api/agent/workspace/ops/${op}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  // -------------------- Menu creation --------------------

  function closeMenu() {
    if (menuEl) {
      menuEl.remove();
      menuEl = null;
    }
    document.removeEventListener("keydown", onMenuKeydown, true);
  }

  function onMenuKeydown(event) {
    if (event.key === "Escape") {
      closeMenu();
    } else if (menuEl && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
      event.preventDefault();
      const items = [...menuEl.querySelectorAll(".files-context-item")];
      const focused = document.activeElement;
      const idx = items.indexOf(focused);
      const next = event.key === "ArrowDown"
        ? items[(idx + 1) % items.length]
        : items[(idx - 1 + items.length) % items.length];
      next?.focus();
    }
  }

  function createMenuItem(label, onClick, opts = {}) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "files-context-item";
    btn.setAttribute("role", "menuitem");
    btn.textContent = label;
    if (opts.disabled) {
      btn.disabled = true;
      btn.classList.add("is-disabled");
    }
    if (opts.title) btn.title = opts.title;
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      closeMenu();
      onClick();
    });
    return btn;
  }

  function createSeparator() {
    const sep = document.createElement("div");
    sep.className = "files-context-sep";
    sep.setAttribute("role", "separator");
    return sep;
  }

  async function doCreate(path, kind) {
    const name = prompt(kind === "dir" ? t("ชื่อโฟลเดอร์ใหม่:") : t("ชื่อไฟล์ใหม่:"));
    if (!name) return;

    // Validate name
    const trimmed = name.trim();
    if (!trimmed || trimmed.includes("/") || trimmed.includes("\\") || trimmed.includes("..")) {
      alert(t("ชื่อไม่ถูกต้อง: ห้ามว่าง, ห้ามมี / หรือ .."));
      return;
    }

    const relPath = path === "." ? trimmed : `${path}/${trimmed}`;

    try {
      await apiOps("create", { path: relPath, kind });
      // Refresh tree and optionally open new file
      if (window.PARFiles?.refresh) {
        await window.PARFiles.refresh();
      }
      // Reveal and open the new entry
      if (kind === "file" && window.PARFiles?.openPath) {
        window.PARFiles.openPath(relPath);
      } else {
        // Expand parent
        window.PARFiles?.openPath?.(relPath);
      }
    } catch (err) {
      alert(t("สร้างไม่สำเร็จ: {message}", { message: err.message }));
    }
  }

  async function doRename(path) {
    const oldName = path.split("/").pop();
    const newName = prompt(t("เปลี่ยนชื่อเป็น:"), oldName);
    if (!newName || newName === oldName) return;

    const trimmed = newName.trim();
    if (!trimmed || trimmed.includes("/") || trimmed.includes("\\") || trimmed.includes("..")) {
      alert(t("ชื่อไม่ถูกต้อง: ห้ามว่าง, ห้ามมี / หรือ .."));
      return;
    }

    const parent = path.includes("/") ? path.substring(0, path.lastIndexOf("/")) : ".";
    const dst = parent === "." ? trimmed : `${parent}/${trimmed}`;

    try {
      await apiOps("move", { src: path, dst });
      if (window.PARFiles?._applyRename) {
        window.PARFiles._applyRename(path, dst);
      } else {
        const view = window.PARFiles?._getView?.();
        if (view && view.path === path && window.PARFiles?._setViewPath) {
          window.PARFiles._setViewPath(dst);
        }
        const dirty = window.PARFiles?._getDirty?.();
        if (dirty && dirty.has(path)) {
          const content = dirty.get(path);
          dirty.delete(path);
          dirty.set(dst, content);
        }
      }
      await window.PARFiles?.refresh?.();
    } catch (err) {
      alert(t("เปลี่ยนชื่อไม่สำเร็จ: {message}", { message: err.message }));
    }
  }

  function doCopy(path, type) {
    clipboard = { mode: "copy", path, type, sessionKey: getSessionKey() };
    clearCutVisual();
  }

  function doCut(path, type, rowEl) {
    clipboard = { mode: "cut", path, type, sessionKey: getSessionKey() };
    clearCutVisual();
    if (rowEl) {
      rowEl.classList.add("is-cut");
      cutRowEl = rowEl;
    }
  }

  function clearCutVisual() {
    if (cutRowEl) {
      cutRowEl.classList.remove("is-cut");
      cutRowEl = null;
    }
  }

  async function doPaste(targetDir) {
    if (!clipboard) return;

    // Guard cross-session paste
    if (clipboard.sessionKey !== getSessionKey()) {
      clipboard = null;
      clearCutVisual();
      return;
    }

    const { mode, path, type } = clipboard;
    const name = path.split("/").pop();
    const dst = targetDir === "." ? name : `${targetDir}/${name}`;

    try {
      if (mode === "copy") {
        await apiOps("copy", { src: path, dst });
      } else {
        // Cut = move
        if (path === dst) {
          // Same location, nothing to do
          return;
        }
        await apiOps("move", { src: path, dst });
        clipboard = null;
        clearCutVisual();
      }
      await window.PARFiles?.refresh?.();
    } catch (err) {
      alert(t("วางไม่สำเร็จ: {message}", { message: err.message }));
    }
  }

  async function doDelete(path, type) {
    const name = path.split("/").pop();
    const msg = type === "dir"
      ? t("ลบโฟลเดอร์ '{name}' และทุกอย่างข้างใน?", { name })
      : t("ลบไฟล์ '{name}'?", { name });

    if (!confirm(msg)) return;

    try {
      await apiOps("delete", { path, recursive: type === "dir" });
      if (window.PARFiles?._applyDelete) {
        window.PARFiles._applyDelete(path);
      } else {
        const view = window.PARFiles?._getView?.();
        if (view && view.path === path) window.PARFiles?._closeViewer?.();
        window.PARFiles?._getDirty?.()?.delete(path);
      }
      await window.PARFiles?.refresh?.();
    } catch (err) {
      alert(t("ลบไม่สำเร็จ: {message}", { message: err.message }));
    }
  }

  async function doAttach(path, type) {
    const composer = window.PARComposer;
    if (!composer || typeof composer.attachPaths !== "function") {
      alert(t("แนบไม่ได้: ไม่พบตัวรับแนบไฟล์"));
      return;
    }
    const kind = type === "dir" ? "folder" : "file";
    await composer.attachPaths([path], { kind });
  }

  // -------------------- Menu builder --------------------

  // Keep the menu fully inside the visible viewport. Uses the visual viewport when present so
  // mobile browser chrome and the on-screen keyboard cannot clip it off the right/bottom edge.
  function positionMenu(menu, x, y) {
    const vv = window.visualViewport;
    const width = vv ? vv.width : window.innerWidth;
    const height = vv ? vv.height : window.innerHeight;
    const offsetX = vv ? vv.offsetLeft : 0;
    const offsetY = vv ? vv.offsetTop : 0;
    const margin = 8;
    const rect = menu.getBoundingClientRect();
    const left = Math.min(Math.max(x, offsetX + margin), offsetX + width - rect.width - margin);
    const top = Math.min(Math.max(y, offsetY + margin), offsetY + height - rect.height - margin);
    menu.style.left = `${Math.round(left)}px`;
    menu.style.top = `${Math.round(top)}px`;
  }

  function buildMenu(x, y, path, type, rowEl) {
    closeMenu();

    const menu = document.createElement("div");
    menu.className = "files-context-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", t("เมนูไฟล์"));

    // Title
    const title = document.createElement("div");
    title.className = "files-context-title";
    title.textContent = path;
    title.title = path;
    menu.appendChild(title);

    const sessionKey = getSessionKey();
    const canPaste = clipboard && clipboard.sessionKey === sessionKey;
    const isDir = type === "dir";
    const isRoot = path === "." || path === "";

    if (isDir) {
      // Folder menu
      menu.appendChild(createMenuItem(t("สร้างไฟล์ใหม่…"), () => doCreate(path, "file")));
      menu.appendChild(createMenuItem(t("สร้างโฟลเดอร์ใหม่…"), () => doCreate(path, "dir")));
      menu.appendChild(createSeparator());
      menu.appendChild(createMenuItem(
        t("วาง"),
        () => doPaste(path),
        { disabled: !canPaste, title: canPaste ? clipboard.path : "" }
      ));
      if (!isRoot) {
        menu.appendChild(createSeparator());
        menu.appendChild(createMenuItem(t("คัดลอก"), () => doCopy(path, type)));
        menu.appendChild(createMenuItem(t("ตัด"), () => doCut(path, type, rowEl)));
        menu.appendChild(createMenuItem(t("เปลี่ยนชื่อ…"), () => doRename(path)));
        menu.appendChild(createMenuItem(t("ลบ…"), () => doDelete(path, type)));
      }
      menu.appendChild(createSeparator());
      menu.appendChild(createMenuItem(t("แนบโฟลเดอร์นี้กับแชท"), () => doAttach(path, type)));
    } else {
      // File menu
      menu.appendChild(createMenuItem(t("เปิดไฟล์"), () => window.PARFiles?.openPath?.(path)));
      menu.appendChild(createMenuItem(t("แนบไฟล์นี้กับแชท"), () => doAttach(path, type)));
      menu.appendChild(createSeparator());
      menu.appendChild(createMenuItem(t("คัดลอก"), () => doCopy(path, type)));
      menu.appendChild(createMenuItem(t("ตัด"), () => doCut(path, type, rowEl)));
      const parentDir = path.includes("/") ? path.substring(0, path.lastIndexOf("/")) : ".";
      menu.appendChild(createMenuItem(
        t("วางในโฟลเดอร์เดียวกัน"),
        () => doPaste(parentDir),
        { disabled: !canPaste }
      ));
      menu.appendChild(createSeparator());
      menu.appendChild(createMenuItem(t("เปลี่ยนชื่อ…"), () => doRename(path)));
      menu.appendChild(createMenuItem(t("ลบ…"), () => doDelete(path, type)));
    }

    document.body.appendChild(menu);
    positionMenu(menu, x, y);
    menuEl = menu;

    document.addEventListener("keydown", onMenuKeydown, true);
    const firstBtn = menu.querySelector(".files-context-item:not([disabled])");
    firstBtn?.focus({ preventScroll: true });
  }

  // -------------------- Keyboard shortcuts --------------------

  function setupKeyboardShortcuts() {
    const tree = $("#files-tree");
    if (!tree) return;

    tree.addEventListener("keydown", (event) => {
      const row = event.target.closest?.(".tree-row");
      if (!row) return;

      const path = row.dataset.path;
      const type = row.dataset.type;
      if (!path) return;

      const key = event.key;
      const isMac = navigator.platform.toUpperCase().indexOf("MAC") >= 0;
      const ctrlKey = isMac ? event.metaKey : event.ctrlKey;

      if (key === "F2") {
        event.preventDefault();
        if (path !== ".") doRename(path);
      } else if (key === "Delete") {
        event.preventDefault();
        if (path !== ".") doDelete(path, type);
      } else if (ctrlKey && key.toLowerCase() === "c") {
        event.preventDefault();
        doCopy(path, type);
      } else if (ctrlKey && key.toLowerCase() === "x") {
        event.preventDefault();
        doCut(path, type, row);
      } else if (ctrlKey && key.toLowerCase() === "v") {
        event.preventDefault();
        const targetDir = type === "dir" ? path : (path.includes("/") ? path.substring(0, path.lastIndexOf("/")) : ".");
        doPaste(targetDir);
      }
    });
  }

  // -------------------- Long-press (touch) --------------------

  // contextmenu is unreliable on touch (iOS Safari in particular), so a 480ms press opens the
  // same menu. The click that follows the press is swallowed so the row does not also open.
  let suppressClickUntil = 0;

  function setupLongPress() {
    const tree = $("#files-tree");
    if (!tree) return;

    let timer = null;
    let startX = 0;
    let startY = 0;
    let target = null;

    const cancel = () => {
      if (timer) clearTimeout(timer);
      timer = null;
      target = null;
    };

    tree.addEventListener("touchstart", (event) => {
      if (event.touches.length !== 1) return void cancel();
      const row = event.target.closest?.(".tree-row");
      if (!row || !row.dataset.path) return void cancel();
      const touch = event.touches[0];
      startX = touch.clientX;
      startY = touch.clientY;
      target = row;
      timer = setTimeout(() => {
        timer = null;
        const pressed = target;
        target = null;
        if (!pressed) return;
        suppressClickUntil = Date.now() + 800;
        if (navigator.vibrate) navigator.vibrate(12);
        buildMenu(startX, startY, pressed.dataset.path, pressed.dataset.type, pressed);
      }, 480);
    }, { passive: true });

    tree.addEventListener("touchmove", (event) => {
      const touch = event.touches[0];
      if (!touch) return void cancel();
      if (Math.abs(touch.clientX - startX) > 10 || Math.abs(touch.clientY - startY) > 10) cancel();
    }, { passive: true });

    tree.addEventListener("touchend", cancel, { passive: true });
    tree.addEventListener("touchcancel", cancel, { passive: true });

    tree.addEventListener("click", (event) => {
      if (Date.now() < suppressClickUntil) {
        event.preventDefault();
        event.stopPropagation();
      }
    }, true);

    tree.addEventListener("scroll", closeMenu, true);
  }

  // -------------------- External API --------------------

  window.PARFilesMenu = {
    open(x, y, path, type, rowEl) {
      buildMenu(x, y, path, type, rowEl);
    },
    close: closeMenu,
    clearClipboard() {
      clipboard = null;
      clearCutVisual();
    },
  };

  // Clear clipboard on session change
  document.addEventListener("par:session-workspace-change", () => {
    clipboard = null;
    clearCutVisual();
  });

  // Close on outside click
  document.addEventListener("pointerdown", (event) => {
    if (menuEl && !menuEl.contains(event.target)) {
      closeMenu();
    }
  });

  window.addEventListener("blur", closeMenu);
  window.addEventListener("resize", closeMenu);

  // Init shortcuts on DOMContentLoaded
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      setupKeyboardShortcuts();
      setupLongPress();
    });
  } else {
    setupKeyboardShortcuts();
    setupLongPress();
  }
})();
