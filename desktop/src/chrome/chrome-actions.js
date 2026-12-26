"use strict";

function createActionHandlers({ doc, win, desktop, showToast, click, chooseWorkspace, currentSessionId, openConnectionDialog }) {
  return {
    "new-chat": () => click("#new-session"),
    "open-workspace": () => chooseWorkspace(),
    "focus-prompt": () => {
      const prompt = doc.querySelector("#prompt");
      if (prompt) prompt.focus();
    },
    "open-settings": () => click("#settings-btn"),
    "toggle-theme": () => click("#theme-toggle"),
    "toggle-fullscreen": () => desktop.window.toggleFullScreen(),
    reload: () => win.location.reload(),
    "restart-backend": async () => {
      showToast("กำลังรีสตาร์ตเซิร์ฟเวอร์…");
      const status = await desktop.backend.restart();
      if (status.state === "ready") {
        showToast("เซิร์ฟเวอร์พร้อมแล้ว");
        win.location.reload();
      } else {
        showToast((status.error && status.error.message) || "รีสตาร์ตไม่สำเร็จ");
      }
    },
    "open-logs": () => desktop.app.openLogsFolder(),
    "connection-settings": () => openConnectionDialog(),
    "new-session-window": async () => {
      const id = currentSessionId();
      if (!id) {
        showToast("ยังไม่มีเซสชันที่เปิดอยู่");
        return;
      }
      await desktop.window.openSession(id);
    },
    about: () => desktop.app.about(),
  };
}

module.exports = { createActionHandlers };
