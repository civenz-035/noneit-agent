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
  connection: {
    getConfig: () => ipcRenderer.invoke("desktop:connection:get-config"),
    saveConfig: (config) => ipcRenderer.invoke("desktop:connection:save-config", config),
    test: (config) => ipcRenderer.invoke("desktop:connection:test", config),
    retry: () => ipcRenderer.invoke("desktop:connection:retry"),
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
  const errorTitle = byId("st-error-title");
  const retry = byId("st-retry");
  const pickProject = byId("st-pick-project");
  const openLogs = byId("st-open-logs");
  const editConnectionBtn = byId("st-edit-connection");
  const switchLocalBtn = byId("st-switch-local");
  const openConnectionBtn = byId("st-open-connection");
  const connectionPanel = byId("st-connection");
  const connectionForm = byId("st-connection-form");
  const connModeLocal = byId("st-conn-mode-local");
  const connModeRemote = byId("st-conn-mode-remote");
  const connUrl = byId("st-conn-url");
  const connToken = byId("st-conn-token");
  const connTokenToggle = byId("st-conn-token-toggle");
  const connClearToken = byId("st-conn-clear-token");
  const connTokenState = byId("st-conn-token-state");
  const connTest = byId("st-conn-test");
  const connCancel = byId("st-conn-cancel");
  const connResult = byId("st-conn-result");
  const version = byId("st-version");
  const shortcut = byId("st-shortcut");
  const stepsList = byId("st-steps");
  const steps = [...document.querySelectorAll("#st-steps li")];
  const panelSub = byId("st-panel-sub");
  let lastStatus = null;

  if (shortcut) shortcut.textContent = process.platform === "darwin" ? "⌘K" : "Ctrl K";

  const PHASE_TEXT = {
    python: "กำลังตรวจหา Python และ dependencies",
    port: "กำลังเปิดพอร์ตว่างในเครื่อง",
    boot: "กำลังเริ่มเซิร์ฟเวอร์และรอระบบตอบสนอง",
    remote: "กำลังตรวจสอบเซิร์ฟเวอร์ระยะไกล",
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

  function isRemote(status) {
    return Boolean(status && status.mode === "remote");
  }

  function showErrorActions(remote) {
    if (editConnectionBtn) editConnectionBtn.hidden = !remote;
    if (switchLocalBtn) switchLocalBtn.hidden = !remote;
    if (pickProject) pickProject.hidden = remote;
    if (openLogs) openLogs.hidden = remote;
  }

  function render(status) {
    if (!status) return;
    lastStatus = status;
    const state = status.state || "stopped";
    const remote = isRemote(status);
    if (state === "error" && status.error) {
      loading.hidden = true;
      errorPanel.hidden = false;
      if (errorTitle) errorTitle.textContent = remote ? "เชื่อมต่อเซิร์ฟเวอร์ระยะไกลไม่สำเร็จ" : "ยังเปิดเซิร์ฟเวอร์ไม่สำเร็จ";
      errorMessage.textContent = status.error.message || "เกิดข้อผิดพลาดไม่ทราบสาเหตุ";
      if (status.error.detail) {
        errorDetail.hidden = false;
        errorDetail.textContent = status.error.detail;
      } else {
        errorDetail.hidden = true;
        errorDetail.textContent = "";
      }
      showErrorActions(remote);
      return;
    }
    loading.hidden = false;
    errorPanel.hidden = true;
    pulse.className = state === "ready" ? "pulse ok" : "pulse";
    if (remote) {
      if (panelSub) panelSub.textContent = status.url ? `เซิร์ฟเวอร์ระยะไกล: ${status.url}` : "เชื่อมต่อเซิร์ฟเวอร์ระยะไกล";
      stateText.textContent =
        state === "ready" ? "เซิร์ฟเวอร์ระยะไกลพร้อมแล้ว กำลังเปิดหน้าจอทำงาน" : PHASE_TEXT[status.phase] || PHASE_TEXT.remote;
      setSteps("ready", null);
      if (stepsList) stepsList.hidden = true;
    } else {
      if (panelSub) panelSub.textContent = "ทุกอย่างทำงานบนเครื่องนี้ผ่าน 127.0.0.1 เท่านั้น";
      if (stepsList) stepsList.hidden = false;
      stateText.textContent = PHASE_TEXT[status.phase] || (state === "ready" ? PHASE_TEXT.ready : "กำลังเริ่มเซิร์ฟเวอร์ในเครื่อง");
      setSteps(status.phase || "python", null);
    }
  }

  // ---------- connection settings panel ----------
  function setConnResult(message, ok) {
    if (!connResult) return;
    if (!message) {
      connResult.hidden = true;
      connResult.textContent = "";
      return;
    }
    connResult.hidden = false;
    connResult.dataset.ok = ok ? "true" : "false";
    connResult.textContent = message;
  }

  async function refreshConnectionPanel() {
    try {
      const config = await desktop.connection.getConfig();
      if (connModeRemote) connModeRemote.checked = config.mode === "remote";
      if (connModeLocal) connModeLocal.checked = config.mode !== "remote";
      if (connUrl) connUrl.value = config.remoteUrl || "";
      if (connToken) connToken.value = "";
      if (connClearToken) connClearToken.checked = false;
      if (connTokenState) {
        connTokenState.textContent = config.hasToken
          ? config.encryptionAvailable
            ? "มีโทเค็นบันทึกไว้แล้ว (เข้ารหัสด้วยระบบของเครื่อง) เว้นว่างเพื่อใช้โทเค็นเดิม"
            : "มีโทเค็นบันทึกไว้แล้ว เว้นว่างเพื่อใช้โทเค็นเดิม"
          : "ยังไม่มีโทเค็นบันทึกไว้";
      }
    } catch {
      /* panel still usable */
    }
  }

  function resetTokenVisibility() {
    if (!connToken || !connTokenToggle) return;
    connToken.type = "password";
    connTokenToggle.textContent = "แสดง";
    connTokenToggle.setAttribute("aria-pressed", "false");
  }

  function openConnectionPanel() {
    if (!connectionPanel) return;
    resetTokenVisibility();
    errorPanel.hidden = true;
    loading.hidden = true;
    connectionPanel.hidden = false;
    setConnResult("", false);
    refreshConnectionPanel();
    if (connUrl) connUrl.focus();
  }

  function closeConnectionPanel() {
    if (!connectionPanel) return;
    connectionPanel.hidden = true;
    if (lastStatus) render(lastStatus);
  }

  function currentPanelPayload() {
    const mode = connModeRemote && connModeRemote.checked ? "remote" : "local";
    return {
      mode,
      remoteUrl: connUrl ? connUrl.value.trim() : "",
      token: connToken ? connToken.value : "",
      clearToken: Boolean(connClearToken && connClearToken.checked),
    };
  }

  if (openConnectionBtn) openConnectionBtn.addEventListener("click", openConnectionPanel);
  if (editConnectionBtn) editConnectionBtn.addEventListener("click", openConnectionPanel);
  if (connCancel) connCancel.addEventListener("click", closeConnectionPanel);
  if (connToken && connTokenToggle) {
    connTokenToggle.addEventListener("click", () => {
      const reveal = connToken.type === "password";
      connToken.type = reveal ? "text" : "password";
      connTokenToggle.textContent = reveal ? "ซ่อน" : "แสดง";
      connTokenToggle.setAttribute("aria-pressed", String(reveal));
    });
  }
  if (connTest) {
    connTest.addEventListener("click", async () => {
      const payload = currentPanelPayload();
      connTest.disabled = true;
      setConnResult("กำลังทดสอบการเชื่อมต่อ…", true);
      try {
        const result = await desktop.connection.test({ remoteUrl: payload.remoteUrl, token: payload.token });
        if (result.ok) setConnResult("เชื่อมต่อเซิร์ฟเวอร์ระยะไกลสำเร็จ", true);
        else setConnResult((result.error && result.error.message) || "ทดสอบการเชื่อมต่อไม่สำเร็จ", false);
      } finally {
        connTest.disabled = false;
      }
    });
  }
  if (switchLocalBtn) {
    switchLocalBtn.addEventListener("click", async () => {
      showBusy("กำลังสลับกลับไปใช้เซิร์ฟเวอร์ในเครื่อง");
      try {
        const result = await desktop.connection.saveConfig({ mode: "local" });
        if (!result.ok) render({ state: "error", mode: "local", error: { message: result.error || "สลับโหมดไม่สำเร็จ", detail: "" } });
      } catch {
        showBusy("กำลังสลับกลับไปใช้เซิร์ฟเวอร์ในเครื่อง");
      }
    });
  }
  if (connectionForm) {
    connectionForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const payload = currentPanelPayload();
      if (payload.mode === "remote" && !payload.remoteUrl) {
        setConnResult("กรุณากรอก URL ของเซิร์ฟเวอร์ระยะไกล", false);
        return;
      }
      setConnResult("กำลังบันทึกและเชื่อมต่อ…", true);
      try {
        const result = await desktop.connection.saveConfig(payload);
        if (!result.ok) {
          setConnResult(result.error || "บันทึกไม่สำเร็จ", false);
          return;
        }
        if (connToken) connToken.value = "";
        connectionPanel.hidden = true;
        showBusy(payload.mode === "remote" ? "กำลังเชื่อมต่อเซิร์ฟเวอร์ระยะไกล" : "กำลังเริ่มเซิร์ฟเวอร์ในเครื่อง");
      } catch {
        setConnResult("บันทึกไม่สำเร็จ", false);
      }
    });
  }
  desktop.onCommand((command) => {
    if (command === "connection-settings") openConnectionPanel();
  });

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
