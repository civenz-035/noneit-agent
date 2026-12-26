"use strict";

const path = require("node:path");
const { Tray, Menu, nativeImage } = require("electron");
const { buildWindowSubmenu } = require("./lib/menu");

function trayImage(platform, assetsDir) {
  const file = platform === "darwin" ? "trayTemplate.png" : "tray.png";
  const image = nativeImage.createFromPath(path.join(assetsDir, file));
  if (platform === "darwin") image.setTemplateImage(true);
  return image;
}

/** System tray: the app keeps running in the background while the window is hidden. */
function createTray({ platform = process.platform, assetsDir, actions, getStatus, getWindows }) {
  let tray;
  try {
    tray = new Tray(trayImage(platform, assetsDir));
  } catch {
    return { tray: null, refresh() {}, destroy() {} };
  }

  const statusLabel = (status) => {
    if (!status) return "กำลังเริ่ม…";
    if (status.state === "ready") return `พร้อม · พอร์ต ${status.port}`;
    if (status.state === "error") return "เซิร์ฟเวอร์มีปัญหา";
    if (status.state === "starting") return "กำลังเริ่มเซิร์ฟเวอร์…";
    return "เซิร์ฟเวอร์หยุดทำงาน";
  };

  const refresh = () => {
    const status = getStatus();
    const menu = Menu.buildFromTemplate([
      { label: `NoneIT Agent — ${statusLabel(status)}`, enabled: false },
      { type: "separator" },
      { label: "เปิดหน้าต่างหลัก", accelerator: "CmdOrCtrl+Shift+O", click: () => actions.showMain() },
      { label: "หน้าต่างงาน", submenu: buildWindowSubmenu(getWindows(), actions) },
      { type: "separator" },
      { label: "แชทใหม่", click: () => actions.command("new-chat") },
      { label: "ค้นหาทุกอย่าง…", click: () => actions.command("palette") },
      { label: "รีสตาร์ตเซิร์ฟเวอร์", click: () => actions.restartBackend() },
      { label: "เปิดโฟลเดอร์ข้อมูล", click: () => actions.openDataFolder() },
      { type: "separator" },
      { label: "ออก", click: () => actions.quit() },
    ]);
    tray.setContextMenu(menu);
    tray.setToolTip(`NoneIT Agent — ${statusLabel(status)}`);
  };

  tray.on("click", () => actions.toggleMain());
  tray.on("double-click", () => actions.showMain());
  refresh();
  return { tray, refresh, destroy: () => tray.destroy() };
}

module.exports = { createTray };
