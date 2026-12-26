"use strict";

const fs = require("node:fs");
const path = require("node:path");

const MIN_WIDTH = 640;
const MIN_HEIGHT = 520;
const DEFAULT_SIZE = { width: 1280, height: 820 };

function centeredBounds(display, size = DEFAULT_SIZE) {
  const area = (display && display.workArea) || { x: 0, y: 0, width: 1440, height: 900 };
  const width = Math.min(Math.max(size.width, MIN_WIDTH), Math.max(area.width, MIN_WIDTH));
  const height = Math.min(Math.max(size.height, MIN_HEIGHT), Math.max(area.height, MIN_HEIGHT));
  return {
    x: Math.round(area.x + (area.width - width) / 2),
    y: Math.round(area.y + (area.height - height) / 2),
    width,
    height,
  };
}

function overlap(a, b) {
  const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return { width: Math.max(0, w), height: Math.max(0, h) };
}

/**
 * Keep saved bounds only when the window still has a grabbable title area on a
 * connected display; otherwise fall back to a centred window on the main display.
 */
function sanitizeBounds(saved, displays, size = DEFAULT_SIZE) {
  const list = Array.isArray(displays) && displays.length ? displays : [{ workArea: { x: 0, y: 0, width: 1440, height: 900 } }];
  const primary = list[0];
  if (!saved || ![saved.x, saved.y, saved.width, saved.height].every(Number.isFinite)) {
    return { bounds: centeredBounds(primary, size), maximized: false };
  }
  const width = Math.max(MIN_WIDTH, Math.round(saved.width));
  const height = Math.max(MIN_HEIGHT, Math.round(saved.height));
  const rect = { x: Math.round(saved.x), y: Math.round(saved.y), width, height };
  const visible = list.some((d) => {
    const o = overlap(rect, d.workArea || d.bounds);
    return o.width >= 160 && o.height >= 80;
  });
  if (!visible) return { bounds: centeredBounds(primary, size), maximized: false };
  return { bounds: rect, maximized: Boolean(saved.maximized) };
}

function readJson(file) {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return {};
  }
}

function writeJson(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2));
  fs.renameSync(tmp, file);
}

class DesktopConfigStore {
  constructor(userDataDir) {
    this.file = path.join(userDataDir, "desktop.json");
    this.data = readJson(this.file);
  }

  get(key, fallback = null) {
    return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : fallback;
  }

  set(key, value) {
    this.data[key] = value;
    try {
      writeJson(this.file, this.data);
    } catch {
      /* config persistence is best effort */
    }
    return value;
  }

  saveWindowState(state) {
    return this.set("windowState", state);
  }

  getWindowState() {
    return this.get("windowState", null);
  }

  getSessionWindowBounds(sessionId) {
    const map = this.get("sessionWindows", {}) || {};
    return map[sessionId] || null;
  }

  saveSessionWindow(sessionId, state) {
    const map = { ...(this.get("sessionWindows", {}) || {}), [sessionId]: state };
    const keys = Object.keys(map);
    const trimmed = Object.fromEntries(keys.slice(-12).map((k) => [k, map[k]]));
    this.set("sessionWindows", trimmed);
  }

  getOpenSessions() {
    const list = this.get("openSessions", []);
    return Array.isArray(list) ? list.filter((s) => s && typeof s.sessionId === "string").slice(0, 5) : [];
  }

  saveOpenSessions(list) {
    this.set("openSessions", (list || []).slice(0, 5));
  }

  getConnectionMode() {
    return this.get("connectionMode", "local") === "remote" ? "remote" : "local";
  }

  setConnectionMode(mode) {
    if (mode !== "local" && mode !== "remote") throw new Error("invalid connection mode");
    return this.set("connectionMode", mode);
  }

  getRemoteServerUrl() {
    const raw = this.get("remoteServerUrl", "");
    return typeof raw === "string" ? raw : "";
  }

  setRemoteServerUrl(url) {
    return this.set("remoteServerUrl", typeof url === "string" ? url : "");
  }
}

module.exports = {
  MIN_WIDTH,
  MIN_HEIGHT,
  DEFAULT_SIZE,
  centeredBounds,
  sanitizeBounds,
  DesktopConfigStore,
};
