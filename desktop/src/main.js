"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { app, BrowserWindow, Menu, dialog, ipcMain, shell, session, screen, safeStorage } = require("electron");
const { BackendSupervisor } = require("./lib/backend");
const { readEnvFile } = require("./lib/env-file");
const { isAgentRoot, resolveProjectRoot } = require("./lib/backend-paths");
const { DesktopConfigStore, sanitizeBounds, MIN_WIDTH, MIN_HEIGHT, DEFAULT_SIZE } = require("./lib/window-state");
const { findDeepLink, PROTOCOL } = require("./lib/deep-link");
const { createSenderGuard, sanitizeDialogOptions, isSafeExternalUrl, clampBadge } = require("./lib/ipc-guard");
const { configureSessionSecurity, hardenWebContents } = require("./security");
const { createTray } = require("./tray");
const { createConnectionController } = require("./main-connection");
const { createWindowManager } = require("./main-windows");
const { createMenuController } = require("./main-menu");

const DEV_ROOT = path.resolve(__dirname, "..", "..");
const ASSETS_DIR = path.join(__dirname, "..", "assets");
const START_PAGE = path.join(__dirname, "shell", "start.html");
const PRELOAD = path.join(__dirname, "preload.js");
const SESSION_ID_RE = /^[A-Za-z0-9_.:-]{1,128}$/;

let configStore = null;
let backend = null;
let trayController = null;
let isTrustedSender = () => false;
let allowQuit = false;
let quitStarted = false;

let windows = null;
let connection = null;
let menu = null;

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

connection = createConnectionController({
  getBackend: () => backend,
  getConfigStore: () => configStore,
  getMainWindow: () => (windows ? windows.getMainWindow() : null),
  getStartPage: () => START_PAGE,
  isAppLoaded: () => (windows ? windows.isAppLoaded() : false),
  setAppLoaded: (value) => windows && windows.setAppLoaded(value),
  loadApp: () => windows && windows.loadAppInMainWindow(),
  restoreSessions: () => windows && windows.restoreSessionWindows(),
  takeDeepLinks: () => (windows ? windows.takeDeepLinks() : []),
  handleDeepLink: (link) => windows && windows.handleDeepLink(link),
  broadcast: (status) => broadcastStatus(status),
});

windows = createWindowManager({
  app,
  BrowserWindow,
  screen,
  dialog,
  shell,
  devRoot: DEV_ROOT,
  startPage: START_PAGE,
  SESSION_ID_RE,
  DEFAULT_SIZE,
  MIN_WIDTH,
  MIN_HEIGHT,
  sanitizeBounds,
  webPreferences,
  hardenWebContents,
  isAgentRoot,
  isQuitting: () => quitStarted,
  getBackend: () => backend,
  getConfigStore: () => configStore,
  getConnection: () => connection,
  backendOrigin: () => connection.backendOrigin(),
  refreshMenus: () => menu && menu.refreshMenus(),
});

menu = createMenuController({
  app,
  Menu,
  dialog,
  windows,
  connection,
  getBackend: () => backend,
  getTray: () => trayController,
});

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
  const mainWindowOrUndefined = () => {
    const win = windows.getMainWindow();
    return win && !win.isDestroyed() ? win : undefined;
  };

  handle("desktop:info", () => ({
    version: app.getVersion(),
    platform: process.platform,
    arch: process.arch,
    versions: { electron: process.versions.electron, chrome: process.versions.chrome, node: process.versions.node },
    backend: connection.activeStatus(),
    userData: app.getPath("userData"),
  }));

  handle("desktop:backend-status", () => connection.activeStatus());
  handle("desktop:backend-restart", () => connection.retryActiveConnection());
  handle("desktop:connection:get-config", () => connection.connectionPublicConfig());
  handle("desktop:connection:save-config", async (_event, payload = {}) => connection.saveConfig(payload));
  handle("desktop:connection:test", async (_event, payload = {}) => connection.testRemote(payload));
  handle("desktop:connection:retry", () => connection.retryActiveConnection());
  handle("desktop:backend-pick-project", async () => {
    if (connection.isRemoteMode()) return connection.activeStatus();
    const dir = await windows.chooseProjectFolder();
    if (!dir) return null;
    if (!isAgentRoot(dir)) {
      await dialog.showMessageBox(mainWindowOrUndefined(), {
        type: "warning",
        title: "โฟลเดอร์ไม่ถูกต้อง",
        message: "โฟลเดอร์ที่เลือกไม่มี app/main.py และ web/index.html",
        detail: dir,
        buttons: ["ตกลง"],
      });
      return backend.getStatus();
    }
    return windows.restartBackendWithRoot(dir);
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
    if (connection.activeStatus().state !== "ready") return false;
    return windows.openSessionWindow(String(sessionId));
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
    menu.showAbout();
    return true;
  });

  handle("desktop:app:open-logs", () => {
    const dir = path.dirname(backend.logFile);
    fs.mkdirSync(dir, { recursive: true });
    return windows.openPathSafe(dir);
  });

  handle("desktop:app:open-data", () => windows.openPathSafe(path.join(backend.root, "data")));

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
  connection.initialize({ store: configStore, safeStorage, userDataDir });
  isTrustedSender = createSenderGuard({
    getBackendOrigin: () => connection.backendOrigin(),
    shellFile: START_PAGE,
  });

  configureSessionSecurity(session.defaultSession, {
    getBackendOrigin: () => connection.backendOrigin(),
    getRemoteAuth: () => connection.remoteAuth(),
  });
  registerIpc();

  backend.on("status", (status) => {
    if (connection.isRemoteMode()) return;
    broadcastStatus({ ...status, mode: "local" });
    if (status.state === "ready" && windows.getMainWindow() && !windows.getMainWindow().isDestroyed() && !windows.isAppLoaded()) {
      windows.loadAppInMainWindow();
    }
  });

  windows.setRestoringSessions(configStore.getOpenSessions());
  windows.createMainWindow();
  trayController = createTray({
    assetsDir: ASSETS_DIR,
    actions: {
      showMain: menu.actions.showMain,
      toggleMain: menu.actions.toggleMain,
      command: menu.actions.command,
      restartBackend: menu.actions.restartBackend,
      openDataFolder: menu.actions.openDataFolder,
      focusWindow: menu.actions.focusWindow,
      quit: menu.actions.quit,
    },
    getStatus: () => (backend || connection.isRemoteMode() ? connection.activeStatus() : null),
    getWindows: windows.getAllWindowsForMenu,
  });
  menu.refreshMenus();

  backend.on("status", (status) => {
    if (connection.isRemoteMode()) return;
    if (status.state === "ready") {
      windows.restoreSessionWindows();
      for (const link of windows.takeDeepLinks()) windows.handleDeepLink(link);
    }
  });

  if (connection.isRemoteMode()) {
    // Remote mode: skip spawning the local Python backend entirely.
    connection.connectRemote();
  } else {
    windows.refreshMainWorkspace();
    backend.start().catch(() => {});
  }
}

function startQuit() {
  if (quitStarted) return;
  quitStarted = true;
  try {
    windows.saveMainWindowState();
    windows.persistOpenSessions();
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
  windows.queueDeepLink(findDeepLink(process.argv));

  app.on("second-instance", (_event, argv) => {
    const link = findDeepLink(argv);
    if (link) windows.handleDeepLink(link);
    else windows.showMain();
  });

  app.on("open-url", (event, url) => {
    event.preventDefault();
    windows.handleDeepLink(findDeepLink([url]));
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });

  app.on("activate", () => windows.showMain());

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
