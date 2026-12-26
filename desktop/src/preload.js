"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { contextBridge, ipcRenderer } = require("electron");
const { mountDesktopChrome } = require("./chrome/desktop-chrome");

const statusListeners = new Set();
const commandListeners = new Set();

ipcRenderer.on("desktop:backend-status", (_event, status) => {
  for (const listener of [...statusListeners]) {
    try {
      listener(status);
    } catch {
      /* listener errors must not break the bridge */
    }
  }
});

ipcRenderer.on("desktop:command", (_event, name) => {
  for (const listener of [...commandListeners]) {
    try {
      listener(name);
    } catch {
      /* ignore */
    }
  }
});

const desktop = {
  isDesktop: true,
  platform: process.platform,
  info: () => ipcRenderer.invoke("desktop:info"),
  backend: {
    status: () => ipcRenderer.invoke("desktop:backend-status"),
    restart: () => ipcRenderer.invoke("desktop:backend-restart"),
    pickProject: () => ipcRenderer.invoke("desktop:backend-pick-project"),
    onStatus: (callback) => {
      statusListeners.add(callback);
      return () => statusListeners.delete(callback);
    },
  },
  dialogs: {
    openFolder: (options) => ipcRenderer.invoke("desktop:dialog:open-folder", options),
    openFile: (options) => ipcRenderer.invoke("desktop:dialog:open-file", options),
    saveFile: (options) => ipcRenderer.invoke("desktop:dialog:save-file", options),
  },
  window: {
    openSession: (sessionId) => ipcRenderer.invoke("desktop:window:open-session", sessionId),
    toggleFullScreen: () => ipcRenderer.send("desktop:window:toggle-fullscreen"),
    minimize: () => ipcRenderer.send("desktop:window:minimize"),
    toggleMaximize: () => ipcRenderer.send("desktop:window:toggle-maximize"),
    close: () => ipcRenderer.send("desktop:window:close"),
  },
  shell: {
    openExternal: (url) => ipcRenderer.invoke("desktop:shell:open-external", url),
    showItemInFolder: (target) => ipcRenderer.invoke("desktop:shell:show-item", target),
  },
  app: {
    setBadge: (count) => ipcRenderer.send("desktop:app:set-badge", count),
    about: () => ipcRenderer.invoke("desktop:app:about"),
    openLogsFolder: () => ipcRenderer.invoke("desktop:app:open-logs"),
    openDataFolder: () => ipcRenderer.invoke("desktop:app:open-data"),
    quit: () => ipcRenderer.send("desktop:app:quit"),
  },
  onCommand: (callback) => {
    commandListeners.add(callback);
    return () => commandListeners.delete(callback);
  },
};

contextBridge.exposeInMainWorld("parDesktop", desktop);

function onReady(fn) {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn, { once: true });
  else fn();
}

function wireStartPage() {
  const byId = (id) => document.getElementById(id);
  const loading = byId("st-loading");
  const errorPanel = byId("st-error");
  const stateText = byId("st-state-text");
  const pulse = byId("st-pulse");
  const errorMessage = byId("st-error-message");
  const errorDetail = byId("st-error-detail");
  const retry = byId("st-retry");
  const pickProject = byId("st-pick-project");
  const openLogs = byId("st-open-logs");
  const version = byId("st-version");
  const shortcut = byId("st-shortcut");
  const steps = [...document.querySelectorAll("#st-steps li")];

  if (shortcut) shortcut.textContent = process.platform === "darwin" ? "⌘K" : "Ctrl K";

  const PHASE_TEXT = {
    python: "กำลังตรวจหา Python และ dependencies",
    port: "กำลังเปิดพอร์ตว่างในเครื่อง",
    boot: "กำลังเริ่มเซิร์ฟเวอร์และรอระบบตอบสนอง",
    ready: "เซิร์ฟเวอร์พร้อมแล้ว กำลังเปิดหน้าจอทำงาน",
  };
  const PHASE_ORDER = ["python", "port", "boot"];

  function setSteps(phase, failed) {
    steps.forEach((li, index) => {
      const key = li.dataset.phase;
      const current = PHASE_ORDER.indexOf(phase);
      let state = "pending";
      if (phase === "ready") state = "done";
      else if (failed && PHASE_ORDER[index] === failed) state = "failed";
      else if (failed && index < PHASE_ORDER.indexOf(failed)) state = "done";
      else if (failed) state = "pending";
      else if (index < current) state = "done";
      else if (index === current) state = "active";
      li.dataset.state = state;
      const tick = li.querySelector(".tick");
      if (tick) tick.textContent = state === "done" ? "✓" : state === "failed" ? "!" : String(index + 1);
    });
  }

  function render(status) {
    if (!status) return;
    const state = status.state || "stopped";
    if (state === "error" && status.error) {
      loading.hidden = true;
      errorPanel.hidden = false;
      errorMessage.textContent = status.error.message || "เกิดข้อผิดพลาดไม่ทราบสาเหตุ";
      if (status.error.detail) {
        errorDetail.hidden = false;
        errorDetail.textContent = status.error.detail;
      } else {
        errorDetail.hidden = true;
        errorDetail.textContent = "";
      }
      return;
    }
    loading.hidden = false;
    errorPanel.hidden = true;
    pulse.className = state === "ready" ? "pulse ok" : "pulse";
    stateText.textContent = PHASE_TEXT[status.phase] || (state === "ready" ? PHASE_TEXT.ready : "กำลังเริ่มเซิร์ฟเวอร์ในเครื่อง");
    setSteps(status.phase || "python", null);
  }

  function showBusy(text) {
    errorPanel.hidden = true;
    loading.hidden = false;
    pulse.className = "pulse";
    stateText.textContent = text;
    setSteps("python", null);
  }

  retry.addEventListener("click", async () => {
    retry.disabled = true;
    showBusy("กำลังลองเริ่มเซิร์ฟเวอร์อีกครั้ง");
    try {
      render(await desktop.backend.restart());
    } finally {
      retry.disabled = false;
    }
  });

  pickProject.addEventListener("click", async () => {
    pickProject.disabled = true;
    try {
      const result = await desktop.backend.pickProject();
      if (result) render(result);
    } finally {
      pickProject.disabled = false;
    }
  });

  openLogs.addEventListener("click", () => desktop.app.openLogsFolder());

  desktop
    .info()
    .then((info) => {
      if (version && info && info.version) version.textContent = info.version;
    })
    .catch(() => {});

  desktop.backend.onStatus(render);
  desktop.backend
    .status()
    .then(render)
    .catch(() => {});
}

function wireAppChrome() {
  let cssText = "";
  try {
    cssText = fs.readFileSync(path.join(__dirname, "chrome", "desktop-chrome.css"), "utf8");
  } catch {
    cssText = "";
  }
  mountDesktopChrome({ desktop, cssText });
}

onReady(() => {
  if (location.protocol === "file:") wireStartPage();
  else if (location.protocol === "http:" || location.protocol === "https:") wireAppChrome();
});
