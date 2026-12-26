"use strict";

const fs = require("node:fs");
const path = require("node:path");

function createWindowManager(deps) {
  let mainWindow = null;
  let mainLoadedApp = false;
  let mainWorkspace = "";
  let nextWorkId = 1;
  let restoringSessions = [];
  let pendingDeepLinks = [];

  /** Work windows opened for individual sessions, keyed by BrowserWindow id. */
  const workWindows = new Map();

  function isAppLoaded() {
    return mainLoadedApp;
  }

  function setAppLoaded(value) {
    mainLoadedApp = Boolean(value);
  }

  function getMainWindow() {
    return mainWindow;
  }

  function getMainWorkspace() {
    return mainWorkspace;
  }

  function setRestoringSessions(list) {
    restoringSessions = Array.isArray(list) ? list : [];
  }

  function queueDeepLink(link) {
    if (link) pendingDeepLinks.push(link);
  }

  function takeDeepLinks() {
    const queued = pendingDeepLinks;
    pendingDeepLinks = [];
    return queued;
  }

  function saveWindowState(win, store) {
    if (!win || win.isDestroyed()) return;
    const state = { ...win.getNormalBounds(), maximized: win.isMaximized() };
    if (store) store(state);
    else if (deps.getConfigStore()) deps.getConfigStore().saveWindowState(state);
  }

  function saveMainWindowState() {
    if (mainWindow && !mainWindow.isDestroyed()) saveWindowState(mainWindow);
  }

  function attachWindowPersistence(win, { isMain, sessionId }) {
    let timer = null;
    const configStore = deps.getConfigStore();
    const save = () => {
      const store = isMain
        ? (state) => configStore.saveWindowState(state)
        : (state) => configStore.saveSessionWindow(sessionId, state);
      saveWindowState(win, store);
    };
    const debounced = () => {
      clearTimeout(timer);
      timer = setTimeout(save, 400);
    };
    win.on("resize", debounced);
    win.on("move", debounced);
    win.on("maximize", debounced);
    win.on("unmaximize", debounced);
    win.on("close", () => {
      clearTimeout(timer);
      save();
    });
  }

  function getAllWindowsForMenu() {
    const list = [];
    if (mainWindow && !mainWindow.isDestroyed()) {
      list.push({
        id: mainWindow.webContents.id,
        title: "หน้าต่างหลัก",
        workspace: mainWorkspace,
        isMain: true,
        active: mainWindow.isFocused(),
        sessionId: null,
      });
    }
    for (const entry of workWindows.values()) {
      if (entry.win.isDestroyed()) continue;
      list.push({
        id: entry.win.webContents.id,
        title: entry.title,
        workspace: mainWorkspace,
        isMain: false,
        active: entry.win.isFocused(),
        sessionId: entry.sessionId,
      });
    }
    return list;
  }

  function focusWindow(id) {
    const win =
      mainWindow && !mainWindow.isDestroyed() && mainWindow.webContents.id === id
        ? mainWindow
        : [...workWindows.values()].map((e) => e.win).find((w) => !w.isDestroyed() && w.webContents.id === id);
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  }

  function showMain() {
    if (!mainWindow || mainWindow.isDestroyed()) {
      createMainWindow();
      return;
    }
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  }

  function sendToMain(command) {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    showMain();
    mainWindow.webContents.send("desktop:command", command);
  }

  function openPathSafe(target) {
    if (typeof target !== "string" || !target || !fs.existsSync(target)) return false;
    deps.shell.openPath(target).catch(() => {});
    return true;
  }

  async function chooseProjectFolder() {
    const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
    const result = await deps.dialog.showOpenDialog(parent, {
      title: "เลือกโฟลเดอร์โปรเจกต์ NoneIT Agent",
      buttonLabel: "ใช้โฟลเดอร์นี้",
      properties: ["openDirectory"],
    });
    if (result.canceled || !result.filePaths.length) return null;
    return result.filePaths[0];
  }

  async function restartBackendWithRoot(nextRoot) {
    const backend = deps.getBackend();
    if (typeof nextRoot === "string" && deps.isAgentRoot(nextRoot)) {
      deps.getConfigStore().set("projectRoot", nextRoot);
      backend.root = nextRoot;
    }
    return backend.restart();
  }

  function windowIcon() {
    return path.join(deps.devRoot, "desktop", "assets", "icon.png");
  }

  function createMainWindow() {
    const { BrowserWindow, screen } = deps;
    const configStore = deps.getConfigStore();
    const displays = screen.getAllDisplays();
    const { bounds, maximized } = deps.sanitizeBounds(
      configStore.getWindowState(),
      displays,
      deps.DEFAULT_SIZE,
    );
    mainWindow = new BrowserWindow({
      ...bounds,
      minWidth: deps.MIN_WIDTH,
      minHeight: deps.MIN_HEIGHT,
      show: false,
      title: "NoneIT Agent",
      backgroundColor: "#f5f6f4",
      icon: windowIcon(),
      webPreferences: deps.webPreferences(),
    });
    if (maximized) mainWindow.maximize();
    deps.hardenWebContents(mainWindow.webContents, { getBackendOrigin: deps.backendOrigin });
    attachWindowPersistence(mainWindow, { isMain: true });
    mainWindow.once("ready-to-show", () => mainWindow.show());
    mainWindow.on("focus", () => deps.refreshMenus());
    mainWindow.on("blur", () => deps.refreshMenus());
    mainWindow.on("closed", () => {
      mainWindow = null;
      mainLoadedApp = false;
      if (process.platform !== "darwin" && !deps.isQuitting()) deps.app.quit();
    });
    mainWindow.webContents.on("did-finish-load", () => deps.refreshMenus());
    mainLoadedApp = false;
    mainWindow.loadFile(deps.startPage);
    deps.refreshMenus();
    return mainWindow;
  }

  function loadAppInMainWindow() {
    const base = deps.getConnection().activeBaseUrl();
    if (!mainWindow || mainWindow.isDestroyed() || !base) return;
    mainLoadedApp = true;
    mainWindow.loadURL(`${base}/ui/`);
    refreshMainWorkspace();
  }

  async function refreshMainWorkspace() {
    const connection = deps.getConnection();
    const base = connection.activeBaseUrl();
    if (!base) return;
    try {
      const target = `${base}/api/agent/workspace/root`;
      const res = await fetch(target, { headers: connection.authHeadersFor(target), signal: AbortSignal.timeout(2500) });
      if (res.ok) {
        const data = await res.json();
        if (data && data.root) {
          mainWorkspace = data.root;
          deps.refreshMenus();
        }
      }
    } catch {
      /* token-protected or not ready; grouping falls back to the project root */
    }
  }

  function openSessionWindow(sessionId, { bounds: explicitBounds } = {}) {
    const { BrowserWindow, screen } = deps;
    const configStore = deps.getConfigStore();
    if (!deps.SESSION_ID_RE.test(String(sessionId || ""))) return false;
    for (const entry of workWindows.values()) {
      if (entry.sessionId === sessionId && !entry.win.isDestroyed()) {
        if (entry.win.isMinimized()) entry.win.restore();
        entry.win.show();
        entry.win.focus();
        return true;
      }
    }
    const saved = explicitBounds || configStore.getSessionWindowBounds(sessionId);
    const size = { width: 1000, height: 720 };
    const { bounds, maximized } = deps.sanitizeBounds(saved, screen.getAllDisplays(), size);
    if (!saved) {
      const offset = 24 * workWindows.size;
      bounds.x += offset;
      bounds.y += offset;
    }
    const win = new BrowserWindow({
      ...bounds,
      minWidth: deps.MIN_WIDTH,
      minHeight: deps.MIN_HEIGHT,
      show: false,
      title: `งาน ${sessionId.slice(0, 10)}`,
      backgroundColor: "#f5f6f4",
      icon: windowIcon(),
      webPreferences: deps.webPreferences(),
    });
    if (maximized) win.maximize();
    deps.hardenWebContents(win.webContents, { getBackendOrigin: deps.backendOrigin });
    attachWindowPersistence(win, { isMain: false, sessionId });
    win.once("ready-to-show", () => win.show());
    win.on("closed", () => {
      workWindows.delete(win.id);
      deps.refreshMenus();
    });
    workWindows.set(win.id, {
      id: nextWorkId++,
      win,
      sessionId,
      title: `งาน ${sessionId.slice(0, 10)}`,
    });
    const base = deps.getConnection().activeBaseUrl();
    if (base) {
      win.loadURL(`${base}/ui/?session=${encodeURIComponent(sessionId)}`);
    }
    deps.refreshMenus();
    return true;
  }

  function restoreSessionWindows() {
    const sessions = restoringSessions;
    restoringSessions = [];
    for (const item of sessions) {
      if (!item || !deps.SESSION_ID_RE.test(item.sessionId || "")) continue;
      openSessionWindow(item.sessionId, { bounds: item.bounds });
    }
  }

  function persistOpenSessions() {
    const open = [];
    for (const entry of workWindows.values()) {
      if (entry.win.isDestroyed()) continue;
      open.push({
        sessionId: entry.sessionId,
        bounds: { ...entry.win.getNormalBounds(), maximized: entry.win.isMaximized() },
      });
    }
    deps.getConfigStore().saveOpenSessions(open);
  }

  function handleDeepLink(link) {
    if (!link) return;
    if (link.action === "session") {
      if (deps.getConnection().activeStatus().state === "ready") openSessionWindow(link.sessionId);
      else restoringSessions.push({ sessionId: link.sessionId, bounds: null });
    } else if (link.action === "new") {
      sendToMain("new-chat");
    } else if (link.action === "open") {
      showMain();
    }
  }

  return {
    isAppLoaded,
    setAppLoaded,
    getMainWindow,
    getMainWorkspace,
    setRestoringSessions,
    queueDeepLink,
    takeDeepLinks,
    saveMainWindowState,
    getAllWindowsForMenu,
    focusWindow,
    showMain,
    sendToMain,
    openPathSafe,
    chooseProjectFolder,
    restartBackendWithRoot,
    createMainWindow,
    loadAppInMainWindow,
    refreshMainWorkspace,
    openSessionWindow,
    restoreSessionWindows,
    persistOpenSessions,
    handleDeepLink,
  };
}

module.exports = { createWindowManager };
