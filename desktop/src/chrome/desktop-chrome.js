"use strict";

/**
 * Desktop chrome injected into the agent UI by the preload script.
 * Renders a one-line status bar and the ⌘K command palette inside a shadow root
 * styled with the Precision Workspace tokens, so the app's own UI is untouched.
 */

const { buildCommands, rankItems, mapSessions, groupItems } = require("../lib/palette");
const { openConnectionDialog: showConnectionDialog } = require("./connection-dialog");
const { createActionHandlers } = require("./chrome-actions");

const SEARCH_ICON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle><path d="m20 20-3.5-3.5"></path></svg>';

function baseName(p) {
  if (!p) return "";
  const parts = String(p).replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || String(p);
}

function el(doc, tag, className, text) {
  const node = doc.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function mountDesktopChrome({ desktop, cssText, doc = document, win = window, fetchImpl = (...a) => fetch(...a) }) {
  if (!doc.body || doc.getElementById("par-desktop-root")) return null;

  const isMac = desktop.platform === "darwin";
  const modGlyph = isMac ? "⌘" : "Ctrl";
  const commands = buildCommands({ platform: desktop.platform });

  const layoutStyle = doc.createElement("style");
  layoutStyle.id = "par-desktop-layout-style";
  layoutStyle.textContent = `
    html.par-desktop { --par-chrome-h: 30px; }
    html.par-desktop .main,
    html.par-desktop .sidebar { height: calc(100dvh - var(--par-chrome-h)) !important; }
  `;
  doc.head.appendChild(layoutStyle);
  doc.documentElement.classList.add("par-desktop");

  // Mounted on <html>, not <body>: the app's modal focus trap marks every other
  // body child `inert` + `aria-hidden`, which would disable the status bar.
  const host = el(doc, "div");
  host.id = "par-desktop-root";
  doc.documentElement.appendChild(host);
  const shadow = host.attachShadow({ mode: "open" });
  const style = el(doc, "style");
  style.textContent = cssText;
  shadow.appendChild(style);

  const root = el(doc, "div", "pw-root");
  root.dataset.theme = themeName();
  shadow.appendChild(root);

  // ---------- status bar ----------
  const bar = el(doc, "footer", "pw-statusbar");
  bar.setAttribute("role", "status");
  bar.setAttribute("aria-live", "polite");

  const statusBtn = el(doc, "button", "pw-bar-btn pw-status-btn");
  statusBtn.type = "button";
  const dot = el(doc, "span", "pw-dot");
  dot.dataset.state = "starting";
  const statusText = el(doc, "span", "pw-status-text", "กำลังเริ่มเซิร์ฟเวอร์");
  statusBtn.append(dot, statusText);

  const sepA = el(doc, "span", "pw-sep");
  const wsBtn = el(doc, "button", "pw-bar-btn pw-ws-btn");
  wsBtn.type = "button";
  wsBtn.title = "เปลี่ยนโฟลเดอร์ทำงาน";
  wsBtn.setAttribute("aria-label", "เปลี่ยนโฟลเดอร์ทำงาน");
  const wsIcon = el(doc, "span", "", "▸");
  wsIcon.setAttribute("aria-hidden", "true");
  const wsName = el(doc, "span", "pw-ws-name", "โฟลเดอร์ทำงาน");
  wsBtn.append(wsIcon, wsName);

  const grow = el(doc, "span", "pw-grow");
  const portSep = el(doc, "span", "pw-sep pw-sep-port");
  const portEl = el(doc, "span", "pw-port", "");
  const paletteBtn = el(doc, "button", "pw-kbd-btn");
  paletteBtn.type = "button";
  paletteBtn.setAttribute("aria-label", "เปิดช่องค้นหาทุกอย่าง");
  paletteBtn.setAttribute("aria-keyshortcuts", isMac ? "Meta+K" : "Control+K");
  const paletteLabel = el(doc, "span", "", "ค้นหาทุกอย่าง");
  const paletteKbd = el(doc, "kbd", "", isMac ? "⌘K" : "Ctrl K");
  paletteBtn.append(paletteLabel, paletteKbd);

  bar.append(statusBtn, sepA, wsBtn, grow, portSep, portEl, paletteBtn);

  // ---------- toast ----------
  const toast = el(doc, "div", "pw-toast");
  toast.setAttribute("role", "status");
  toast.setAttribute("aria-live", "polite");

  // ---------- palette ----------
  const backdrop = el(doc, "div", "pw-backdrop");
  backdrop.hidden = true;
  const palette = el(doc, "div", "pw-palette");
  palette.setAttribute("role", "dialog");
  palette.setAttribute("aria-modal", "true");
  palette.setAttribute("aria-label", "ค้นหาทุกอย่าง");

  const inputRow = el(doc, "div", "pw-input-row");
  inputRow.innerHTML = SEARCH_ICON;
  const input = el(doc, "input", "pw-input");
  input.type = "text";
  input.placeholder = "ค้นหาคำสั่ง เซสชัน หรือโฟลเดอร์";
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-expanded", "true");
  input.setAttribute("aria-controls", "pw-listbox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-label", "ค้นหาทุกอย่าง");
  input.autocomplete = "off";
  input.spellcheck = false;
  const escKbd = el(doc, "kbd", "", "Esc");
  inputRow.append(input, escKbd);

  const list = el(doc, "div", "pw-list");
  list.id = "pw-listbox";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", "ผลการค้นหา");

  const foot = el(doc, "div", "pw-foot");
  const footNav = el(doc, "span");
  footNav.innerHTML = "<kbd>↑</kbd><kbd>↓</kbd> เลือก";
  const footRun = el(doc, "span");
  footRun.innerHTML = "<kbd>↵</kbd> เรียกใช้";
  const footGrow = el(doc, "span", "pw-grow");
  const footCount = el(doc, "span", "pw-foot-optional");
  foot.append(footNav, footRun, footGrow, footCount);

  palette.append(inputRow, list, foot);
  backdrop.appendChild(palette);
  root.append(bar, toast, backdrop);

  // ---------- state ----------
  let backendStatus = { state: "starting", phase: null, port: null, error: null };
  let workspaceRoot = "";
  let sessions = [];
  let paletteOpen = false;
  let lastFocus = null;
  let flatItems = [];
  let activeIndex = 0;
  let toastTimer = null;
  let sessionsLoadedAt = 0;

  function themeName() {
    const attr = (doc.documentElement.getAttribute("data-theme") || "").toLowerCase();
    if (attr === "light" || attr === "dark") return attr;
    return doc.documentElement.classList.contains("light") ? "light" : "dark";
  }

  function syncTheme() {
    root.dataset.theme = themeName();
  }
  new MutationObserver(syncTheme).observe(doc.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme", "class"],
  });

  function showToast(message) {
    toast.textContent = message;
    toast.dataset.show = "true";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toast.dataset.show = "false";
    }, 2600);
  }

  function authHeaders(extra = {}) {
    const token = win.localStorage ? win.localStorage.getItem("par_api_token") || "" : "";
    return token ? { ...extra, Authorization: `Bearer ${token}` } : extra;
  }

  async function apiFetch(path, options = {}) {
    return fetchImpl(path, {
      credentials: "same-origin",
      ...options,
      headers: authHeaders({ "Content-Type": "application/json", ...(options.headers || {}) }),
    });
  }

  // ---------- status ----------
  let versionParityNote = "";
  const STATUS_LABEL = {
    ready: "พร้อม",
    starting: "กำลังเริ่มเซิร์ฟเวอร์",
    error: "เซิร์ฟเวอร์มีปัญหา",
    stopped: "เซิร์ฟเวอร์หยุดทำงาน",
  };

  function renderBackend(status) {
    if (!status) return;
    backendStatus = status;
    const state = status.state || "stopped";
    const remote = status.mode === "remote";
    const remoteHost = remote && status.url ? hostOf(status.url) : "";
    dot.dataset.state = state;
    statusText.textContent = remote
      ? state === "ready"
        ? `พร้อม · ระยะไกล${remoteHost ? ` (${remoteHost})` : ""}`
        : state === "error"
          ? "เซิร์ฟเวอร์ระยะไกลมีปัญหา"
          : "กำลังเชื่อมต่อเซิร์ฟเวอร์ระยะไกล"
      : STATUS_LABEL[state] || state;
    if (remote) {
      portSep.hidden = true;
      portEl.hidden = true;
    } else if (status.port) {
      portEl.textContent = `พอร์ต ${status.port}`;
      portSep.hidden = false;
      portEl.hidden = false;
    } else {
      portSep.hidden = true;
      portEl.hidden = true;
    }
    const title =
      state === "error" && status.error
        ? status.error.message
        : remote && state === "ready"
          ? `เชื่อมต่อเซิร์ฟเวอร์ระยะไกล ${status.url || ""}`
          : state === "ready"
            ? `เซิร์ฟเวอร์ทำงานที่ 127.0.0.1:${status.port}`
            : STATUS_LABEL[state] || "";
    statusBtn.title = title + (versionParityNote ? `\n${versionParityNote}` : "");
    statusBtn.setAttribute("aria-label", `สถานะเซิร์ฟเวอร์: ${statusBtn.title}`);
  }

  function hostOf(url) {
    try {
      return new URL(url).host;
    } catch {
      return "";
    }
  }

  function renderWorkspace(root) {
    workspaceRoot = root || "";
    const name = baseName(workspaceRoot) || "โฟลเดอร์ทำงาน";
    wsName.textContent = name;
    wsName.title = workspaceRoot;
    wsBtn.title = workspaceRoot ? `โฟลเดอร์ทำงาน: ${workspaceRoot}\nคลิกเพื่อเปลี่ยน` : "เลือกโฟลเดอร์ทำงาน";
  }

  async function refreshWorkspace() {
    try {
      const res = await apiFetch("/api/agent/workspace/root");
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.root) renderWorkspace(data.root);
    } catch {
      /* backend still booting */
    }
  }

  async function chooseWorkspace() {
    const picked = await desktop.dialogs.openFolder({ title: "เลือกโฟลเดอร์ทำงาน", buttonLabel: "ใช้โฟลเดอร์นี้" });
    if (!picked) return;
    try {
      const res = await apiFetch("/api/agent/workspace/root", {
        method: "POST",
        body: JSON.stringify({ root: picked }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showToast(data.detail || `เปิดโฟลเดอร์ไม่สำเร็จ (HTTP ${res.status})`);
        return;
      }
      const root = data.root || picked;
      renderWorkspace(root);
      showToast(`เปิดโฟลเดอร์ทำงาน: ${baseName(root) || root}`);
      doc.dispatchEvent(new CustomEvent("par:workspaceroot", { detail: { root } }));
    } catch (err) {
      showToast(`เปิดโฟลเดอร์ไม่สำเร็จ: ${err.message}`);
    }
  }

  statusBtn.addEventListener("click", async () => {
    if (backendStatus.state === "error") {
      showToast("กำลังลองเชื่อมต่ออีกครั้ง…");
      renderBackend(await desktop.backend.restart());
      if (backendStatus.state === "ready") {
        win.location.reload();
      }
    } else if (backendStatus.state === "ready") {
      showToast(
        backendStatus.mode === "remote"
          ? `เชื่อมต่อเซิร์ฟเวอร์ระยะไกล ${backendStatus.url || ""}`
          : `เซิร์ฟเวอร์ทำงานปกติที่ 127.0.0.1:${backendStatus.port}`,
      );
    } else if (backendStatus.error) {
      showToast(backendStatus.error.message);
    }
  });
  wsBtn.addEventListener("click", chooseWorkspace);
  paletteBtn.addEventListener("click", () => openPalette());

  // ---------- actions ----------
  function click(selector) {
    const node = doc.querySelector(selector);
    if (!node) return false;
    node.click();
    return true;
  }

  function currentSessionId() {
    const label = doc.querySelector("#session-id-label");
    const id = label ? (label.textContent || "").trim() : "";
    if (!id || id === "ยังไม่ได้ระบุ session" || id === "No session selected") return "";
    return id;
  }

  function openSessionHere(sessionId) {
    const row = doc.querySelector(`.session-item[data-session-id="${CSS.escape(sessionId)}"]`);
    if (!row) return false;
    const openBtn = row.querySelector(".session-open") || row;
    openBtn.click();
    return true;
  }

  async function runSession(sessionId, { newWindow = false } = {}) {
    if (!newWindow && openSessionHere(sessionId)) return;
    await desktop.window.openSession(sessionId);
  }

  // ---------- connection settings dialog ----------
  const openConnectionDialog = () => showConnectionDialog({ doc, el, root, desktop, showToast });

  const actionHandlers = createActionHandlers({
    doc,
    win,
    desktop,
    showToast,
    click,
    chooseWorkspace,
    currentSessionId,
    openConnectionDialog,
  });

  // ---------- palette ----------
  function sessionItems() {
    return mapSessions(sessions).slice(0, 40);
  }

  function visibleItems(query) {
    const merged = [...commands, ...sessionItems()];
    return rankItems(merged, query, { limit: query.trim() ? 14 : 18 });
  }

  function renderPalette() {
    const query = input.value;
    flatItems = visibleItems(query);
    if (activeIndex >= flatItems.length) activeIndex = Math.max(0, flatItems.length - 1);
    list.textContent = "";
    if (!flatItems.length) {
      const empty = el(doc, "div", "pw-empty");
      const strong = el(doc, "strong", "", "ไม่พบผลลัพธ์");
      empty.append(strong, doc.createTextNode(`ลองคำอื่น หรือกด Esc เพื่อปิด`));
      list.appendChild(empty);
      input.removeAttribute("aria-activedescendant");
      footCount.textContent = "0 รายการ";
      return;
    }
    let running = -1;
    for (const group of groupItems(flatItems)) {
      const label = el(doc, "div", "pw-group-label", group.name);
      label.setAttribute("role", "presentation");
      list.appendChild(label);
      for (const item of group.items) {
        running += 1;
        const index = flatItems.indexOf(item);
        const row = el(doc, "button", "pw-item");
        row.type = "button";
        row.id = `pw-opt-${index}`;
        row.dataset.index = String(index);
        row.setAttribute("role", "option");
        row.setAttribute("aria-selected", index === activeIndex ? "true" : "false");
        const main = el(doc, "span", "pw-item-main");
        main.append(el(doc, "span", "pw-item-title", item.title), el(doc, "span", "pw-item-sub", item.subtitle || ""));
        row.appendChild(main);
        if (item.shortcut) row.appendChild(el(doc, "kbd", "pw-item-shortcut", item.shortcut));
        row.addEventListener("mousemove", () => {
          if (activeIndex !== index) {
            activeIndex = index;
            syncActive();
          }
        });
        row.addEventListener("click", () => executeItem(item));
        list.appendChild(row);
      }
    }
    syncActive();
    footCount.textContent = `${flatItems.length} รายการ`;
  }

  function syncActive() {
    for (const node of list.querySelectorAll(".pw-item")) {
      const selected = Number(node.dataset.index) === activeIndex;
      node.setAttribute("aria-selected", selected ? "true" : "false");
      if (selected) {
        input.setAttribute("aria-activedescendant", node.id);
        node.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function executeItem(item) {
    closePalette();
    if (item.sessionId) {
      runSession(item.sessionId);
      return;
    }
    const handler = actionHandlers[item.id];
    if (handler) handler();
  }

  async function loadSessions({ force = false } = {}) {
    if (!force && Date.now() - sessionsLoadedAt < 5000) return;
    try {
      const res = await apiFetch("/api/shared/sessions");
      if (!res.ok) return;
      const data = await res.json();
      sessions = Array.isArray(data.sessions) ? data.sessions : [];
      sessionsLoadedAt = Date.now();
      if (paletteOpen) renderPalette();
    } catch {
      /* keep palette usable without sessions */
    }
  }

  function openPalette(initialQuery = "") {
    if (paletteOpen) {
      input.focus();
      input.select();
      return;
    }
    paletteOpen = true;
    lastFocus = doc.activeElement;
    input.value = initialQuery;
    activeIndex = 0;
    backdrop.hidden = false;
    renderPalette();
    input.focus();
    loadSessions({ force: true });
  }

  function closePalette() {
    if (!paletteOpen) return;
    paletteOpen = false;
    backdrop.hidden = true;
    if (lastFocus && typeof lastFocus.focus === "function" && doc.contains(lastFocus)) {
      lastFocus.focus();
    }
    lastFocus = null;
  }

  input.addEventListener("input", () => {
    activeIndex = 0;
    renderPalette();
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (flatItems.length) activeIndex = (activeIndex + 1) % flatItems.length;
      syncActive();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (flatItems.length) activeIndex = (activeIndex - 1 + flatItems.length) % flatItems.length;
      syncActive();
    } else if (event.key === "Enter") {
      event.preventDefault();
      const item = flatItems[activeIndex];
      if (item) executeItem(item);
    } else if (event.key === "Escape") {
      event.preventDefault();
      closePalette();
    } else if (event.key === "Tab") {
      event.preventDefault();
    }
  });

  backdrop.addEventListener("mousedown", (event) => {
    if (event.target === backdrop) closePalette();
  });

  win.addEventListener(
    "keydown",
    (event) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        event.stopPropagation();
        if (paletteOpen) closePalette();
        else openPalette();
      } else if (event.key === "Escape" && paletteOpen) {
        event.preventDefault();
        closePalette();
      }
    },
    true
  );

  // Main-process commands (native menu, tray, deep links)
  const COMMAND_TO_ACTION = {
    "new-chat": "new-chat",
    "focus-prompt": "focus-prompt",
    "open-workspace": "open-workspace",
    "open-settings": "open-settings",
    "toggle-theme": "toggle-theme",
    "connection-settings": "connection-settings",
  };
  const unsubscribe = desktop.onCommand((name) => {
    if (name === "palette") {
      openPalette();
      return;
    }
    const action = COMMAND_TO_ACTION[name];
    if (action && actionHandlers[action]) actionHandlers[action]();
  });

  doc.addEventListener("par:workspaceroot", () => refreshWorkspace());

  // ---------- wire up ----------
  const unsubscribeStatus = desktop.backend.onStatus(renderBackend);
  desktop.backend.status().then(renderBackend).catch(() => {});
  refreshWorkspace();
  refreshVersionParity();

  // Version parity: compare the desktop app version with the connected
  // server's /api/health version and surface it in the status tooltip.
  async function refreshVersionParity() {
    try {
      const [info, res] = await Promise.all([
        desktop.info(),
        apiFetch("/api/health"),
      ]);
      if (!res || !res.ok) return;
      const health = await res.json();
      const desktopVersion = info && info.version ? info.version : "";
      const serverVersion = health && health.version ? health.version : "";
      if (!desktopVersion || !serverVersion) return;
      const note =
        desktopVersion === serverVersion
          ? `เวอร์ชันตรงกัน v${serverVersion}`
          : `เวอร์ชันไม่ตรงกัน: Desktop v${desktopVersion} · Server v${serverVersion}`;
      versionParityNote = note;
      statusBtn.title = statusBtn.title ? `${statusBtn.title}\n${note}` : note;
      statusBtn.setAttribute("aria-label", `สถานะเซิร์ฟเวอร์: ${statusBtn.title}`);
    } catch {
      /* server not reachable yet; parity stays silent */
    }
  }

  return {
    host,
    openPalette,
    closePalette,
    destroy() {
      unsubscribe();
      unsubscribeStatus();
      host.remove();
      layoutStyle.remove();
      doc.documentElement.classList.remove("par-desktop");
    },
  };
}

module.exports = { mountDesktopChrome };
