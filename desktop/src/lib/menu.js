"use strict";

const { PROTOCOL } = require("./deep-link");

function folderName(p) {
  if (!p) return "";
  const parts = String(p).replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || String(p);
}

/** Group open work windows under their workspace folder, main window first. */
function groupWindowsByWorkspace(windows) {
  const groups = new Map();
  for (const win of windows || []) {
    const key = win.workspace || "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(win);
  }
  return [...groups.entries()].map(([workspace, items]) => ({
    workspace,
    label: workspace ? folderName(workspace) : "หน้าต่างหลัก",
    items: [...items].sort((a, b) => Number(Boolean(b.isMain)) - Number(Boolean(a.isMain))),
  }));
}

function buildWindowSubmenu(windows, actions) {
  const groups = groupWindowsByWorkspace(windows);
  if (!groups.length) return [{ label: "ไม่มีหน้าต่างงานเปิดอยู่", enabled: false }];
  const template = [];
  for (const group of groups) {
    if (template.length) template.push({ type: "separator" });
    template.push({ label: group.label, enabled: false });
    for (const win of group.items) {
      template.push({
        label: win.title || (win.isMain ? "หน้าต่างหลัก" : win.sessionId || "หน้าต่างงาน"),
        type: "checkbox",
        checked: Boolean(win.active),
        click: () => actions.focusWindow(win.id),
      });
    }
  }
  return template;
}

function buildMenuTemplate({ platform = process.platform, windows = [], actions }) {
  const isMac = platform === "darwin";
  const template = [];

  if (isMac) {
    template.push({
      label: "NoneIT Agent",
      submenu: [
        { label: "เกี่ยวกับ NoneIT Agent", click: () => actions.about() },
        { type: "separator" },
        { role: "services", label: "บริการ" },
        { type: "separator" },
        { role: "hide", label: "ซ่อน NoneIT Agent" },
        { role: "hideOthers", label: "ซ่อนโปรแกรมอื่น" },
        { role: "unhide", label: "แสดงทั้งหมด" },
        { type: "separator" },
        { role: "quit", label: "ออกจาก NoneIT Agent" },
      ],
    });
  }

  template.push({
    label: "ไฟล์",
    submenu: [
      { label: "แชทใหม่", accelerator: "CmdOrCtrl+N", click: () => actions.command("new-chat") },
      { label: "ค้นหาทุกอย่าง…", accelerator: "CmdOrCtrl+K", click: () => actions.command("palette") },
      { type: "separator" },
      { label: "เปิดโฟลเดอร์ทำงาน…", accelerator: "CmdOrCtrl+O", click: () => actions.openWorkspace() },
      { label: "เปิดโฟลเดอร์ข้อมูล", click: () => actions.openDataFolder() },
      { label: "เปิดโฟลเดอร์บันทึก", click: () => actions.openLogsFolder() },
      { type: "separator" },
      isMac
        ? { role: "close", label: "ปิดหน้าต่าง" }
        : { label: "ออก", accelerator: "CmdOrCtrl+Q", click: () => actions.quit() },
    ],
  });

  template.push({
    label: "แก้ไข",
    submenu: [
      { role: "undo", label: "เลิกทำ" },
      { role: "redo", label: "ทำซ้ำ" },
      { type: "separator" },
      { role: "cut", label: "ตัด" },
      { role: "copy", label: "คัดลอก" },
      { role: "paste", label: "วาง" },
      { role: "selectAll", label: "เลือกทั้งหมด" },
    ],
  });

  template.push({
    label: "มุมมอง",
    submenu: [
      { label: "ค้นหาทุกอย่าง…", accelerator: "CmdOrCtrl+K", click: () => actions.command("palette") },
      { label: "โฟกัสช่องพิมพ์", accelerator: "CmdOrCtrl+Shift+K", click: () => actions.command("focus-prompt") },
      { type: "separator" },
      { label: "โหลดหน้าใหม่", accelerator: "CmdOrCtrl+R", click: () => actions.reload() },
      { label: "บังคับโหลดหน้าใหม่", accelerator: "CmdOrCtrl+Shift+R", click: () => actions.forceReload() },
      { type: "separator" },
      { role: "resetZoom", label: "ขนาดปกติ" },
      { role: "zoomIn", label: "ซูมเข้า" },
      { role: "zoomOut", label: "ซูมออก" },
      { type: "separator" },
      { role: "togglefullscreen", label: "เต็มหน้าจอ" },
      { role: "toggleDevTools", label: "เครื่องมือนักพัฒนา" },
    ],
  });

  template.push({
    label: "หน้าต่าง",
    submenu: [
      { role: "minimize", label: "ย่อหน้าต่าง" },
      ...(isMac ? [{ role: "zoom", label: "ขยายหน้าต่าง" }] : [{ role: "zoom", label: "ขยาย/คืนขนาด" }]),
      { type: "separator" },
      { label: "หน้าต่างงาน", submenu: buildWindowSubmenu(windows, actions) },
      ...(isMac ? [{ type: "separator" }, { role: "front", label: "นำหน้าต่างทั้งหมดขึ้นหน้า" }] : []),
    ],
  });

  template.push({
    label: "ช่วยเหลือ",
    submenu: [
      { label: "ตั้งค่าการเชื่อมต่อเซิร์ฟเวอร์…", click: () => actions.connectionSettings() },
      { type: "separator" },
      { label: "รีสตาร์ตเซิร์ฟเวอร์", click: () => actions.restartBackend() },
      { label: "เปิดโฟลเดอร์บันทึก", click: () => actions.openLogsFolder() },
      { type: "separator" },
      { label: "เกี่ยวกับ NoneIT Agent", click: () => actions.about() },
    ],
  });

  return { template, protocol: PROTOCOL, shortcutHint: isMac ? "Cmd" : "Ctrl" };
}

module.exports = { buildMenuTemplate, buildWindowSubmenu, groupWindowsByWorkspace, folderName };
