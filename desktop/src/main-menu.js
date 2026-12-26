"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { buildMenuTemplate } = require("./lib/menu");

function createMenuController(deps) {
  const windows = deps.windows;
  const connection = deps.connection;

  function showAbout() {
    const status = connection.activeStatus();
    const backend = deps.getBackend();
    const serverLine = connection.isRemoteMode()
      ? status.state === "ready"
        ? `เชื่อมต่อเซิร์ฟเวอร์ระยะไกล ${connection.remoteUrl()}`
        : status.state === "error"
          ? `ปัญหา: ${status.error && status.error.message}`
          : "กำลังเชื่อมต่อเซิร์ฟเวอร์ระยะไกล"
      : status.state === "ready"
        ? `ทำงานที่ 127.0.0.1:${status.port}`
        : status.state === "error"
          ? `มีปัญหา: ${status.error && status.error.message}`
          : status.state;
    const mainWindow = windows.getMainWindow();
    deps.dialog.showMessageBox(mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined, {
      type: "info",
      title: "เกี่ยวกับ NoneIT Agent",
      message: `NoneIT Agent เวอร์ชันเดสก์ท็อป ${deps.app.getVersion()}`,
      detail: [
        `Electron ${process.versions.electron} · Chromium ${process.versions.chrome}`,
        `เซิร์ฟเวอร์: ${serverLine}`,
        `โฟลเดอร์โปรเจกต์: ${backend.root}`,
      ].join("\n"),
      buttons: ["ปิด"],
      noLink: true,
    });
  }

  const actions = {
    command: (command) => windows.sendToMain(command),
    reload: () => {
      const mainWindow = windows.getMainWindow();
      if (windows.isAppLoaded() && mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.reload();
    },
    forceReload: () => {
      const mainWindow = windows.getMainWindow();
      if (windows.isAppLoaded() && mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.reloadIgnoringCache();
    },
    openWorkspace: () => windows.sendToMain("open-workspace"),
    openDataFolder: () => windows.openPathSafe(path.join(deps.getBackend().root, "data")),
    openLogsFolder: () => {
      const dir = path.dirname(deps.getBackend().logFile);
      fs.mkdirSync(dir, { recursive: true });
      windows.openPathSafe(dir);
    },
    restartBackend: async () => {
      const status = await connection.retryActiveConnection();
      const mainWindow = windows.getMainWindow();
      if (status.state === "ready" && mainWindow && !mainWindow.isDestroyed()) {
        if (windows.isAppLoaded()) mainWindow.webContents.reload();
        else windows.loadAppInMainWindow();
      }
    },
    connectionSettings: () => windows.sendToMain("connection-settings"),
    about: showAbout,
    quit: () => deps.app.quit(),
    focusWindow: (id) => windows.focusWindow(id),
    showMain: () => windows.showMain(),
    toggleMain: () => {
      const mainWindow = windows.getMainWindow();
      if (mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible() && mainWindow.isFocused()) mainWindow.hide();
      else windows.showMain();
    },
    hideToTray: () => {
      const mainWindow = windows.getMainWindow();
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.hide();
    },
  };

  function refreshMenus() {
    const { template } = buildMenuTemplate({
      platform: process.platform,
      windows: windows.getAllWindowsForMenu(),
      actions,
    });
    deps.Menu.setApplicationMenu(deps.Menu.buildFromTemplate(template));
    const tray = deps.getTray();
    if (tray) tray.refresh();
  }

  return { actions, refreshMenus, showAbout };
}

module.exports = { createMenuController };
