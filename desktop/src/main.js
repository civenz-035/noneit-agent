"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { app, BrowserWindow, Menu, dialog, ipcMain, shell, session, screen, safeStorage } = require("electron");
const { BackendSupervisor } = require("./lib/backend");
const { readEnvFile } = require("./lib/env-file");
const { isAgentRoot, resolveProjectRoot } = require("./lib/backend-paths");
const { DesktopConfigStore, sanitizeBounds, MIN_WIDTH, MIN_HEIGHT, DEFAULT_SIZE } = require("./lib/window-state");
const { buildMenuTemplate } = require("./lib/menu");
const { findDeepLink, PROTOCOL } = require("./lib/deep-link");
const { createSenderGuard, sanitizeDialogOptions, isSafeExternalUrl, clampBadge } = require("./lib/ipc-guard");
const { configureSessionSecurity, hardenWebContents, originOf } = require("./security");
const { createTray } = require("./tray");
const {
  validateRemoteUrl,
  normalizeMode,
  buildAuthHeaders,
  checkRemoteHealth,
  createTokenStore,
  tokenFilePathFor,
  loadConnectionConfig,
  saveConnectionConfig,
  publicConnectionConfig,
  activeOriginFor,
  redactToken,
} = require("./lib/connection");

const DEV_ROOT = path.resolve(__dirname, "..", "..");
const ASSETS_DIR = path.join(__dirname, "..", "assets");
const START_PAGE = path.join(__dirname, "shell", "start.html");
const PRELOAD = path.join(__dirname, "preload.js");
const SESSION_ID_RE = /^[A-Za-z0-9_.:-]{1,128}$/;

let configStore = null;
let backend = null;
let mainWindow = null;
let mainLoadedApp = false;
let mainWorkspace = "";
let trayController = null;
let isTrustedSender = () => false;
let pendingDeepLinks = [];
let restoringSessions = [];
let allowQuit = false;
let quitStarted = false;

/** Remote connection state: "local"|"remote", normalized URL and token (main process only). */
let tokenStore = null;
let connection = { mode: "local", remoteUrl: "", token: "", hasToken: false, insecure: false };
let remoteStatus = null;
let remoteCheckSeq = 0;

/** Work windows opened for individual sessions, keyed by BrowserWindow id. */
const workWindows = new Map();
let nextWorkId = 1;

function isRemoteMode() {
  return connection.mode === "remote";
}

/** Base URL of the backend the UI currently talks to (local server or configured remote). */
function activeBaseUrl() {
  if (isRemoteMode()) return connection.remoteUrl || "";
  return backend && backend.url ? backend.url : "";
}

function backendOrigin() {
  return activeOriginFor({
    mode: connection.mode,
    remoteUrl: connection.remoteUrl,
    localUrl: backend && backend.url ? backend.url : "",
  });
}

function remoteAuth() {
  if (!isRemoteMode() || !connection.token || !connection.remoteUrl) return null;
  const origin = activeOriginFor({ mode: "remote", remoteUrl: connection.remoteUrl });
  return origin ? { origin, token: connection.token } : null;
}

function authHeadersFor(url) {
  if (!isRemoteMode() || !connection.token) return {};
  try {
    const origin = activeOriginFor({ mode: "remote", remoteUrl: connection.remoteUrl });
    return origin && new URL(url).origin === origin ? buildAuthHeaders(connection.token) : {};
  } catch {
    return {};
  }
}

function activeStatus() {
  if (isRemoteMode()) {
    return (
      remoteStatus || {
        state: "starting",
        phase: "remote",
        port: null,
        url: connection.remoteUrl || null,
        error: null,
        mode: "remote",
      }
    );
  }
  const status = backend ? backend.getStatus() : { state: "stopped", phase: null, port: null, url: null, error: null };
  return { ...status, mode: "local" };
}

function connectionPublicConfig() {
  return publicConnectionConfig(connection, {
    encryptionAvailable: Boolean(tokenStore && tokenStore.isEncryptionAvailable()),
  });
}

function setRemoteStatus(patch) {
  remoteStatus = {
    state: "starting",
    phase: "remote",
    port: null,
    url: connection.remoteUrl || null,
    error: null,
    mode: "remote",
    ...patch,
  };
  broadcastStatus(remoteStatus);
  return remoteStatus;
}

async function connectRemote() {
  const seq = ++remoteCheckSeq;
  if (!validateRemoteUrl(connection.remoteUrl).ok) {
    return setRemoteStatus({
      state: "error",
      phase: null,
      error: {
        code: "invalid",
        message: "ยังไม่ได้ตั้งค่า URL ของเซิร์ฟเวอร์ระยะไกล",
        detail: "กรอก URL เช่น https://example.com หรือ http://127.0.0.1:8137",
      },
    });
  }
  // Show the start page (with progress) while the health check runs.
  if (mainWindow && !mainWindow.isDestroyed() && mainLoadedApp) {
    mainLoadedApp = false;
    await mainWindow.loadFile(START_PAGE).catch(() => {});
  }
  setRemoteStatus({ state: "starting", phase: "remote", error: null });
  const result = await checkRemoteHealth({ remoteUrl: connection.remoteUrl, token: connection.token });
  if (seq !== remoteCheckSeq) return activeStatus();
  if (!result.ok) {
    return setRemoteStatus({
      state: "error",
      phase: null,
      error: {
        code: result.error.code,
        message: result.error.message,
        detail: redactToken(result.error.detail || "", connection.token),
      },
    });
  }
  setRemoteStatus({ state: "ready", phase: "ready", error: null });
  if (mainWindow && !mainWindow.isDestroyed() && !mainLoadedApp) loadAppInMainWindow();
  restoreSessionWindows();
  const queued = pendingDeepLinks;
  pendingDeepLinks = [];
  for (const link of queued) handleDeepLink(link);
  return activeStatus();
}

async function retryActiveConnection() {
  if (isRemoteMode()) {
    if (mainWindow && !mainWindow.isDestroyed() && !mainLoadedApp) {
      await mainWindow.loadFile(START_PAGE).catch(() => {});
    }
    return connectRemote();
  }
  return backend.restart();
}

/** Start whichever backend the saved connection mode points at (used on boot and after settings save). */
async function applyConnectionMode() {
  remoteCheckSeq += 1;
  if (isRemoteMode()) {
    if (backend && backend.state !== "stopped") await backend.stop().catch(() => {});
    return connectRemote();
  }
  remoteStatus = null;
  broadcastStatus(activeStatus());
  if (backend) {
    if (backend.state === "ready" || backend.state === "starting") {
      await backend.restart().catch(() => {});
    } else {
      await backend.start().catch(() => {});
    }
  }
  return activeStatus();
}

function saveWindowState(win, store) {
  if (!win || win.isDestroyed()) return;
  const state = { ...win.getNormalBounds(), maximized: win.isMaximized() };
  if (store) store(state);
  else if (configStore) configStore.saveWindowState(state);
}

function attachWindowPersistence(win, { isMain, sessionId }) {
  let timer = null;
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

function webPreferences() {
  return {
    preload: PRELOAD,
    contextIsolation: true,
    nodeIntegration: false,
    sandbox: false,
    webSecurity: true,
    spellcheck: true,
  };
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

function refreshMenus() {
  const { template } = buildMenuTemplate({ platform: process.platform, windows: getAllWindowsForMenu(), actions: menuActions });
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
  if (trayController) trayController.refresh();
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
  shell.openPath(target).catch(() => {});
  return true;
}

async function chooseProjectFolder() {
  const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
  const result = await dialog.showOpenDialog(parent, {
    title: "เลือกโฟลเดอร์โปรเจกต์ NoneIT Agent",
    buttonLabel: "ใช้โฟลเดอร์นี้",
    properties: ["openDirectory"],
  });
  if (result.canceled || !result.filePaths.length) return null;
  return result.filePaths[0];
}

async function restartBackendWithRoot(nextRoot) {
  if (typeof nextRoot === "string" && isAgentRoot(nextRoot)) {
    configStore.set("projectRoot", nextRoot);
    backend.root = nextRoot;
  }
  return backend.restart();
}

const menuActions = {
  command: sendToMain,
  reload: () => {
    if (mainLoadedApp && mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.reload();
  },
  forceReload: () => {
    if (mainLoadedApp && mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.reloadIgnoringCache();
  },
  openWorkspace: () => sendToMain("open-workspace"),
  openDataFolder: () => openPathSafe(path.join(backend.root, "data")),
  openLogsFolder: () => {
    const dir = path.dirname(backend.logFile);
    fs.mkdirSync(dir, { recursive: true });
    openPathSafe(dir);
  },
  restartBackend: async () => {
    const status = await retryActiveConnection();
    if (status.state === "ready" && mainWindow && !mainWindow.isDestroyed()) {
      if (mainLoadedApp) mainWindow.webContents.reload();
      else loadAppInMainWindow();
    }
  },
  connectionSettings: () => sendToMain("connection-settings"),
  about: showAbout,
  quit: () => app.quit(),
  focusWindow,
  showMain,
  toggleMain: () => {
    if (mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible() && mainWindow.isFocused()) mainWindow.hide();
    else showMain();
  },
  hideToTray: () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.hide();
  },
};

function showAbout() {
  const status = activeStatus();
  const serverLine = isRemoteMode()
    ? status.state === "ready"
      ? `เชื่อมต่อเซิร์ฟเวอร์ระยะไกล ${connection.remoteUrl}`
      : status.state === "error"
        ? `ปัญหา: ${status.error && status.error.message}`
        : "กำลังเชื่อมต่อเซิร์ฟเวอร์ระยะไกล"
    : status.state === "ready"
      ? `ทำงานที่ 127.0.0.1:${status.port}`
      : status.state === "error"
        ? `มีปัญหา: ${status.error && status.error.message}`
        : status.state;
  dialog.showMessageBox(mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined, {
    type: "info",
    title: "เกี่ยวกับ NoneIT Agent",
    message: `NoneIT Agent เวอร์ชันเดสก์ท็อป ${app.getVersion()}`,
    detail: [
      `Electron ${process.versions.electron} · Chromium ${process.versions.chrome}`,
      `เซิร์ฟเวอร์: ${serverLine}`,
      `โฟลเดอร์โปรเจกต์: ${backend.root}`,
    ].join("\n"),
    buttons: ["ปิด"],
    noLink: true,
  });
}

function createMainWindow() {
  const displays = screen.getAllDisplays();
  const { bounds, maximized } = sanitizeBounds(configStore.getWindowState(), displays, DEFAULT_SIZE);
  mainWindow = new BrowserWindow({
    ...bounds,
    minWidth: MIN_WIDTH,
    minHeight: MIN_HEIGHT,
    show: false,
    title: "NoneIT Agent",
    backgroundColor: "#f5f6f4",
    icon: path.join(DEV_ROOT, "desktop", "assets", "icon.png"),
    webPreferences: webPreferences(),
  });
  if (maximized) mainWindow.maximize();
  hardenWebContents(mainWindow.webContents, { getBackendOrigin: backendOrigin });
  attachWindowPersistence(mainWindow, { isMain: true });
  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.on("focus", refreshMenus);
  mainWindow.on("blur", refreshMenus);
  mainWindow.on("closed", () => {
    mainWindow = null;
    mainLoadedApp = false;
    if (process.platform !== "darwin" && !quitStarted) app.quit();
  });
  mainWindow.webContents.on("did-finish-load", () => refreshMenus());
  mainLoadedApp = false;
  mainWindow.loadFile(START_PAGE);
  refreshMenus();
  return mainWindow;
}

function loadAppInMainWindow() {
  const base = activeBaseUrl();
  if (!mainWindow || mainWindow.isDestroyed() || !base) return;
  mainLoadedApp = true;
  mainWindow.loadURL(`${base}/ui/`);
  refreshMainWorkspace();
}

async function refreshMainWorkspace() {
  const base = activeBaseUrl();
  if (!base) return;
  try {
    const target = `${base}/api/agent/workspace/root`;
    const res = await fetch(target, { headers: authHeadersFor(target), signal: AbortSignal.timeout(2500) });
    if (res.ok) {
      const data = await res.json();
      if (data && data.root) {
        mainWorkspace = data.root;
        refreshMenus();
      }
    }
  } catch {
    /* token-protected or not ready; grouping falls back to the project root */
  }
}

function openSessionWindow(sessionId, { bounds: explicitBounds } = {}) {
  if (!SESSION_ID_RE.test(String(sessionId || ""))) return false;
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
  const { bounds, maximized } = sanitizeBounds(saved, screen.getAllDisplays(), size);
  if (!saved) {
    const offset = 24 * workWindows.size;
    bounds.x += offset;
    bounds.y += offset;
  }
  const win = new BrowserWindow({
    ...bounds,
    minWidth: MIN_WIDTH,
    minHeight: MIN_HEIGHT,
    show: false,
    title: `งาน ${sessionId.slice(0, 10)}`,
    backgroundColor: "#f5f6f4",
    icon: path.join(DEV_ROOT, "desktop", "assets", "icon.png"),
    webPreferences: webPreferences(),
  });
  if (maximized) win.maximize();
  hardenWebContents(win.webContents, { getBackendOrigin: backendOrigin });
  attachWindowPersistence(win, { isMain: false, sessionId });
  win.once("ready-to-show", () => win.show());
  win.on("closed", () => {
    workWindows.delete(win.id);
    refreshMenus();
  });
  workWindows.set(win.id, {
    id: nextWorkId++,
    win,
    sessionId,
    title: `งาน ${sessionId.slice(0, 10)}`,
  });
  const base = activeBaseUrl();
  if (base) {
    win.loadURL(`${base}/ui/?session=${encodeURIComponent(sessionId)}`);
  }
  refreshMenus();
  return true;
}

function restoreSessionWindows() {
  const sessions = restoringSessions;
  restoringSessions = [];
  for (const item of sessions) {
    if (!item || !SESSION_ID_RE.test(item.sessionId || "")) continue;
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
  configStore.saveOpenSessions(open);
}

function handleDeepLink(link) {
  if (!link) return;
  if (link.action === "session") {
    if (activeStatus().state === "ready") openSessionWindow(link.sessionId);
    else restoringSessions.push({ sessionId: link.sessionId, bounds: null });
  } else if (link.action === "new") {
    sendToMain("new-chat");
  } else if (link.action === "open") {
    showMain();
  }
}

function registerIpc() {
  const handle = (channel, fn) => {
    ipcMain.handle(channel, async (event, ...args) => {
      if (!isTrustedSender(event)) throw new Error("untrusted sender");
      return fn(event, ...args);
    });
  };
  const on = (channel, fn) => {
    ipcMain.on(channel, (event, ...args) => {
      if (!isTrustedSender(event)) return;
      fn(event, ...args);
    });
  };

  const parentWindow = (event) => BrowserWindow.fromWebContents(event.sender) || undefined;

  handle("desktop:info", () => ({
    version: app.getVersion(),
    platform: process.platform,
    arch: process.arch,
    versions: { electron: process.versions.electron, chrome: process.versions.chrome, node: process.versions.node },
    backend: activeStatus(),
    userData: app.getPath("userData"),
  }));

  handle("desktop:backend-status", () => activeStatus());
  handle("desktop:backend-restart", () => retryActiveConnection());
  handle("desktop:connection:get-config", () => connectionPublicConfig());
  handle("desktop:connection:save-config", async (_event, payload = {}) => {
    const mode = normalizeMode(payload && payload.mode);
    const saved = saveConnectionConfig({
      store: configStore,
      tokenStore,
      mode,
      remoteUrl: payload && payload.remoteUrl,
      token: payload && payload.token,
      clearToken: Boolean(payload && payload.clearToken),
      encryptionAvailable: Boolean(tokenStore && tokenStore.isEncryptionAvailable()),
    });
    if (!saved.ok) return saved;
    connection = loadConnectionConfig({ store: configStore, tokenStore });
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainLoadedApp = false;
      await mainWindow.loadFile(START_PAGE).catch(() => {});
    }
    remoteCheckSeq += 1;
    const status = await applyConnectionMode();
    return { ok: true, error: "", config: connectionPublicConfig(), status };
  });
  handle("desktop:connection:test", async (_event, payload = {}) => {
    const url = payload && typeof payload.remoteUrl === "string" ? payload.remoteUrl : "";
    const rawToken = payload && typeof payload.token === "string" ? payload.token.trim() : "";
    const token = rawToken || connection.token;
    const result = await checkRemoteHealth({ remoteUrl: url, token });
    return {
      ok: result.ok,
      code: result.code,
      status: result.status,
      error: result.error ? { ...result.error, detail: redactToken(result.error.detail || "", token) } : null,
    };
  });
  handle("desktop:connection:retry", () => retryActiveConnection());
  handle("desktop:backend-pick-project", async () => {
    if (isRemoteMode()) return activeStatus();
    const dir = await chooseProjectFolder();
    if (!dir) return null;
    if (!isAgentRoot(dir)) {
      await dialog.showMessageBox(mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined, {
        type: "warning",
        title: "โฟลเดอร์ไม่ถูกต้อง",
        message: "โฟลเดอร์ที่เลือกไม่มี app/main.py และ web/index.html",
        detail: dir,
        buttons: ["ตกลง"],
      });
      return backend.getStatus();
    }
    return restartBackendWithRoot(dir);
  });

  handle("desktop:dialog:open-folder", async (event, options) => {
    const res = await dialog.showOpenDialog(parentWindow(event), {
      ...sanitizeDialogOptions(options, { allowFilters: false }),
      properties: ["openDirectory"],
    });
    return res.canceled || !res.filePaths.length ? null : res.filePaths[0];
  });

  handle("desktop:dialog:open-file", async (event, options) => {
    const res = await dialog.showOpenDialog(parentWindow(event), {
      ...sanitizeDialogOptions(options),
      properties: ["openFile"],
    });
    return res.canceled || !res.filePaths.length ? null : res.filePaths[0];
  });

  handle("desktop:dialog:save-file", async (event, options) => {
    const res = await dialog.showSaveDialog(parentWindow(event), sanitizeDialogOptions(options));
    return res.canceled || !res.filePath ? null : res.filePath;
  });

  handle("desktop:window:open-session", (event, sessionId) => {
    if (!SESSION_ID_RE.test(String(sessionId || ""))) return false;
    if (activeStatus().state !== "ready") return false;
    return openSessionWindow(String(sessionId));
  });

  on("desktop:window:toggle-fullscreen", (event) => {
    const win = parentWindow(event);
    if (win) win.setFullScreen(!win.isFullScreen());
  });
  on("desktop:window:minimize", (event) => {
    const win = parentWindow(event);
    if (win) win.minimize();
  });
  on("desktop:window:toggle-maximize", (event) => {
    const win = parentWindow(event);
    if (!win) return;
    if (win.isMaximized()) win.unmaximize();
    else win.maximize();
  });
  on("desktop:window:close", (event) => {
    const win = parentWindow(event);
    if (win) win.close();
  });

  handle("desktop:shell:open-external", (_event, url) => {
    if (!isSafeExternalUrl(url)) return false;
    shell.openExternal(url).catch(() => {});
    return true;
  });

  handle("desktop:shell:show-item", (_event, target) => {
    if (typeof target !== "string" || !target || !fs.existsSync(target)) return false;
    shell.showItemInFolder(target);
    return true;
  });

  handle("desktop:app:about", () => {
    showAbout();
    return true;
  });

  handle("desktop:app:open-logs", () => {
    const dir = path.dirname(backend.logFile);
    fs.mkdirSync(dir, { recursive: true });
    return openPathSafe(dir);
  });

  handle("desktop:app:open-data", () => openPathSafe(path.join(backend.root, "data")));

  on("desktop:app:set-badge", (_event, count) => {
    const n = clampBadge(count);
    if (typeof app.setBadgeCount === "function") app.setBadgeCount(n);
  });

  on("desktop:app:quit", () => app.quit());
}

function broadcastStatus(status) {
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed()) win.webContents.send("desktop:backend-status", status);
  }
  if (trayController) trayController.refresh();
}

function registerProtocol() {
  if (process.defaultApp) {
    if (process.argv.length >= 2) app.setAsDefaultProtocolClient(PROTOCOL, process.execPath, [path.resolve(process.argv[1])]);
  } else {
    app.setAsDefaultProtocolClient(PROTOCOL);
  }
}

async function boot() {
  const userDataDir = app.getPath("userData");
  configStore = new DesktopConfigStore(userDataDir);
  const savedRoot = configStore.get("projectRoot", null);
  const fileEnv = readEnvFile(path.join(DEV_ROOT, ".env"));
  const root =
    savedRoot && isAgentRoot(savedRoot)
      ? savedRoot
      : resolveProjectRoot({
          isPackaged: app.isPackaged,
          resourcesPath: process.resourcesPath,
          devRoot: DEV_ROOT,
          env: process.env,
          fileEnv,
          userDataDir,
        });

  backend = new BackendSupervisor({ root, userDataDir });
  tokenStore = createTokenStore({ safeStorage, filePath: tokenFilePathFor(userDataDir) });
  connection = loadConnectionConfig({ store: configStore, tokenStore });
  if (process.env.PAR_REMOTE_URL) {
    const envUrl = validateRemoteUrl(process.env.PAR_REMOTE_URL);
    if (envUrl.ok) {
      connection = { ...connection, mode: "remote", remoteUrl: envUrl.url, insecure: envUrl.insecure };
    }
  }
  isTrustedSender = createSenderGuard({ getBackendOrigin: backendOrigin, shellFile: START_PAGE });

  configureSessionSecurity(session.defaultSession, { getBackendOrigin: backendOrigin, getRemoteAuth: remoteAuth });
  registerIpc();

  backend.on("status", (status) => {
    if (isRemoteMode()) return;
    broadcastStatus({ ...status, mode: "local" });
    if (status.state === "ready" && mainWindow && !mainWindow.isDestroyed() && !mainLoadedApp) {
      loadAppInMainWindow();
    }
  });

  restoringSessions = configStore.getOpenSessions();
  createMainWindow();
  trayController = createTray({
    assetsDir: ASSETS_DIR,
    actions: {
      showMain,
      toggleMain: menuActions.toggleMain,
      command: sendToMain,
      restartBackend: menuActions.restartBackend,
      openDataFolder: menuActions.openDataFolder,
      focusWindow,
      quit: () => app.quit(),
    },
    getStatus: () => (backend || isRemoteMode() ? activeStatus() : null),
    getWindows: getAllWindowsForMenu,
  });
  refreshMenus();

  backend.on("status", (status) => {
    if (isRemoteMode()) return;
    if (status.state === "ready") {
      restoreSessionWindows();
      const queued = pendingDeepLinks;
      pendingDeepLinks = [];
      for (const link of queued) handleDeepLink(link);
    }
  });

  if (isRemoteMode()) {
    // Remote mode: skip spawning the local Python backend entirely.
    connectRemote();
  } else {
    refreshMainWorkspace();
    backend.start().catch(() => {});
  }
}

function startQuit() {
  if (quitStarted) return;
  quitStarted = true;
  try {
    if (mainWindow && !mainWindow.isDestroyed()) saveWindowState(mainWindow);
    persistOpenSessions();
  } catch {
    /* state persistence is best effort */
  }
  const finish = () => {
    allowQuit = true;
    app.quit();
  };
  if (backend) backend.stop().then(finish, finish);
  else finish();
  setTimeout(() => {
    if (!allowQuit) finish();
  }, 7000).unref();
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  const launchLink = findDeepLink(process.argv);
  if (launchLink) pendingDeepLinks.push(launchLink);

  app.on("second-instance", (_event, argv) => {
    const link = findDeepLink(argv);
    if (link) handleDeepLink(link);
    else showMain();
  });

  app.on("open-url", (event, url) => {
    event.preventDefault();
    handleDeepLink(findDeepLink([url]));
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });

  app.on("activate", () => showMain());

  app.on("before-quit", (event) => {
    if (allowQuit) return;
    event.preventDefault();
    startQuit();
  });

  app.on("will-quit", () => {
    if (trayController) trayController.destroy();
  });

  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.on(signal, () => app.quit());
  }

  app.whenReady().then(() => {
    registerProtocol();
    return boot();
  });
}

module.exports = { SESSION_ID_RE };
