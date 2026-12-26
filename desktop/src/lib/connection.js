"use strict";

const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_MODE = "local";
const CONNECTION_MODES = new Set(["local", "remote"]);
const TOKEN_FILE = "connection-token";
const WEB_PROTOCOLS = new Set(["http:", "https:"]);

function isLocalHost(hostname) {
  const h = String(hostname || "").replace(/^\[|\]$/g, "").toLowerCase();
  if (!h) return false;
  if (h === "localhost" || h === "::1" || h === "0.0.0.0") return true;
  if (h.endsWith(".local") || h.endsWith(".localhost")) return true;
  if (/^127\./.test(h)) return true;
  if (/^10\./.test(h)) return true;
  if (/^192\.168\./.test(h)) return true;
  if (/^172\.(1[6-9]|2\d|3[01])\./.test(h)) return true;
  if (/^169\.254\./.test(h)) return true;
  return false;
}

/**
 * Validate and normalise a remote server base URL.
 * Returns { ok, url, insecure, error }. Never throws.
 */
function validateRemoteUrl(input) {
  const raw = typeof input === "string" ? input.trim() : "";
  if (!raw) return { ok: false, url: "", insecure: false, error: "กรุณากรอก URL ของเซิร์ฟเวอร์" };
  const hasScheme = /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(raw);
  let candidate = raw;
  if (!hasScheme) {
    const hostPart = raw.split("/")[0].split(":")[0].replace(/^\[|\]$/g, "");
    candidate = `${isLocalHost(hostPart) ? "http" : "https"}://${raw}`;
  }
  let parsed;
  try {
    parsed = new URL(candidate);
  } catch {
    return { ok: false, url: "", insecure: false, error: "URL ไม่ถูกต้อง เช่น https://example.com หรือ http://127.0.0.1:8137" };
  }
  if (!WEB_PROTOCOLS.has(parsed.protocol)) {
    return { ok: false, url: "", insecure: false, error: "รองรับเฉพาะ http:// หรือ https:// เท่านั้น" };
  }
  if (!parsed.hostname) {
    return { ok: false, url: "", insecure: false, error: "URL ต้องมีชื่อโฮสต์" };
  }
  if (parsed.username || parsed.password) {
    return { ok: false, url: "", insecure: false, error: "URL ต้องไม่มีชื่อผู้ใช้หรือรหัสผ่านในตัว URL" };
  }
  if (parsed.search || parsed.hash) {
    return { ok: false, url: "", insecure: false, error: "URL ต้องไม่มี query string หรือ #hash" };
  }
  const pathname = parsed.pathname.replace(/\/+$/, "");
  const url = `${parsed.origin}${pathname}`;
  const insecure = parsed.protocol === "http:" && !isLocalHost(parsed.hostname);
  if (insecure) {
    // Still valid, but the caller should warn the user that http is not encrypted.
    return { ok: true, url, insecure: true, error: "" };
  }
  return { ok: true, url, insecure: false, error: "" };
}

function normalizeRemoteUrl(input) {
  return validateRemoteUrl(input);
}

function normalizeMode(mode) {
  return mode === "remote" ? "remote" : DEFAULT_MODE;
}

function sanitizeToken(token) {
  if (typeof token !== "string") return "";
  const trimmed = token.trim();
  if (!trimmed || /[\r\n]/.test(trimmed)) return "";
  return trimmed;
}

function buildAuthHeaders(token) {
  const clean = sanitizeToken(token);
  if (!clean) return {};
  return { Authorization: `Bearer ${clean}` };
}

/** Return the Authorization value only when requestUrl is on remoteOrigin. */
function authHeaderFor(requestUrl, { origin = "", token = "" } = {}) {
  const clean = sanitizeToken(token);
  if (!clean || !origin) return null;
  try {
    const target = new URL(origin);
    if (!WEB_PROTOCOLS.has(target.protocol)) return null;
    const req = new URL(requestUrl);
    if (req.origin !== target.origin) return null;
    return `Bearer ${clean}`;
  } catch {
    return null;
  }
}

function redactToken(text, token) {
  const value = String(text == null ? "" : text);
  const clean = sanitizeToken(token);
  if (!clean) return value;
  return value.split(clean).join("***");
}

function createTokenStore({ safeStorage = null, filePath, fs: fsm = fs } = {}) {
  const canEncrypt = () => {
    try {
      return Boolean(
        safeStorage &&
          typeof safeStorage.encryptString === "function" &&
          typeof safeStorage.decryptString === "function" &&
          typeof safeStorage.isEncryptionAvailable === "function" &&
          safeStorage.isEncryptionAvailable(),
      );
    } catch {
      return false;
    }
  };

  const writeSecret = (content) => {
    fsm.mkdirSync(path.dirname(filePath), { recursive: true });
    fsm.writeFileSync(filePath, content, { mode: 0o600 });
    try {
      fsm.chmodSync(filePath, 0o600);
    } catch {
      /* best effort on filesystems without POSIX modes */
    }
  };

  return {
    isEncryptionAvailable: canEncrypt,
    save(token) {
      const clean = sanitizeToken(token);
      if (!clean) {
        this.clear();
        return { ok: true, encrypted: false, cleared: true };
      }
      try {
        if (canEncrypt()) {
          const encrypted = safeStorage.encryptString(clean);
          writeSecret(`v1:${Buffer.from(encrypted).toString("base64")}`);
          return { ok: true, encrypted: true };
        }
        writeSecret(`b64:${Buffer.from(clean, "utf8").toString("base64")}`);
        return { ok: true, encrypted: false };
      } catch {
        return { ok: false, encrypted: false, error: "บันทึกโทเค็นไม่สำเร็จ" };
      }
    },
    load() {
      try {
        const raw = fsm.readFileSync(filePath, "utf8").trim();
        if (!raw) return "";
        if (raw.startsWith("v1:")) {
          if (!safeStorage || typeof safeStorage.decryptString !== "function") return "";
          const buf = Buffer.from(raw.slice(3), "base64");
          return sanitizeToken(safeStorage.decryptString(buf));
        }
        if (raw.startsWith("b64:")) {
          return sanitizeToken(Buffer.from(raw.slice(4), "base64").toString("utf8"));
        }
        return "";
      } catch {
        return "";
      }
    },
    clear() {
      try {
        fsm.unlinkSync(filePath);
      } catch {
        /* already missing */
      }
    },
    hasToken() {
      return this.load().length > 0;
    },
  };
}

function tokenFilePathFor(userDataDir) {
  return path.join(userDataDir, TOKEN_FILE);
}

async function checkRemoteHealth({ remoteUrl, token = "", fetchImpl = fetch, timeoutMs = 6000 } = {}) {
  const norm = validateRemoteUrl(remoteUrl);
  if (!norm.ok) {
    return {
      ok: false,
      status: 0,
      code: "invalid",
      error: { code: "invalid", message: norm.error, detail: "" },
    };
  }
  const clean = sanitizeToken(token);
  let res;
  try {
    res = await fetchImpl(`${norm.url}/api/health`, {
      method: "GET",
      headers: buildAuthHeaders(clean),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    const timedOut = err && (err.name === "TimeoutError" || err.name === "AbortError");
    const detail = redactToken(err && err.message ? err.message : String(err || ""), clean);
    return {
      ok: false,
      status: 0,
      code: "unreachable",
      error: {
        code: "unreachable",
        message: timedOut ? "เซิร์ฟเวอร์ระยะไกลตอบกลับช้าเกินกำหนด" : "เชื่อมต่อเซิร์ฟเวอร์ระยะไกลไม่ได้",
        detail: `${norm.url}/api/health${detail ? ` · ${detail}` : ""}`,
      },
    };
  }
  if (res.status === 401 || res.status === 403) {
    return {
      ok: false,
      status: res.status,
      code: "auth",
      error: {
        code: "auth",
        message: "เซิร์ฟเวอร์ปฏิเสธโทเค็นการเข้าถึง",
        detail: `HTTP ${res.status} · ตรวจสอบโทเค็นการเข้าถึงในหน้าตั้งค่าการเชื่อมต่อ`,
      },
    };
  }
  if (!res.ok) {
    return {
      ok: false,
      status: res.status,
      code: "http",
      error: {
        code: "http",
        message: "เซิร์ฟเวอร์ระยะไกลตอบกลับด้วยข้อผิดพลาด",
        detail: `HTTP ${res.status} · ${norm.url}/api/health`,
      },
    };
  }
  return { ok: true, status: res.status, code: "ok", error: null };
}

function loadConnectionConfig({ store, tokenStore } = {}) {
  const mode = normalizeMode(store && typeof store.getConnectionMode === "function" ? store.getConnectionMode() : null);
  const rawUrl = store && typeof store.getRemoteServerUrl === "function" ? store.getRemoteServerUrl() : "";
  const norm = rawUrl ? validateRemoteUrl(rawUrl) : { ok: false, url: "", insecure: false, error: "" };
  const remoteUrl = norm.ok ? norm.url : "";
  const token = tokenStore ? tokenStore.load() : "";
  return {
    mode,
    remoteUrl,
    token,
    hasToken: Boolean(token),
    insecure: Boolean(norm.ok && norm.insecure),
  };
}

function publicConnectionConfig(config, { encryptionAvailable = false } = {}) {
  return {
    mode: normalizeMode(config && config.mode),
    remoteUrl: config && typeof config.remoteUrl === "string" ? config.remoteUrl : "",
    hasToken: Boolean(config && config.hasToken),
    insecure: Boolean(config && config.insecure),
    encryptionAvailable: Boolean(encryptionAvailable),
  };
}

function saveConnectionConfig({ store, tokenStore, mode, remoteUrl, token, clearToken = false, encryptionAvailable = false } = {}) {
  const nextMode = normalizeMode(mode);
  const currentUrl = store && typeof store.getRemoteServerUrl === "function" ? store.getRemoteServerUrl() : "";
  let nextUrl = "";
  if (nextMode === "remote") {
    const norm = validateRemoteUrl(remoteUrl);
    if (!norm.ok) {
      const current = loadConnectionConfig({ store, tokenStore });
      return { ok: false, error: norm.error, config: publicConnectionConfig(current, { encryptionAvailable }) };
    }
    nextUrl = norm.url;
  } else {
    // Keep the last valid remote URL so switching back to remote is one click.
    const previous = validateRemoteUrl(currentUrl);
    nextUrl = previous.ok ? previous.url : "";
  }
  if (tokenStore) {
    if (clearToken) tokenStore.clear();
    else if (typeof token === "string" && token.trim() !== "") tokenStore.save(token);
  }
  if (store) {
    if (typeof store.setConnectionMode === "function") store.setConnectionMode(nextMode);
    if (typeof store.setRemoteServerUrl === "function") store.setRemoteServerUrl(nextUrl);
  }
  const current = loadConnectionConfig({ store, tokenStore });
  return { ok: true, error: "", config: publicConnectionConfig(current, { encryptionAvailable }) };
}

/** Origin the renderer is allowed to talk to, based on the active connection mode. */
function activeOriginFor({ mode = DEFAULT_MODE, remoteUrl = "", localUrl = "" } = {}) {
  if (normalizeMode(mode) === "remote") {
    const norm = validateRemoteUrl(remoteUrl);
    return norm.ok ? new URL(norm.url).origin : null;
  }
  if (!localUrl) return null;
  try {
    return new URL(localUrl).origin;
  } catch {
    return null;
  }
}

module.exports = {
  DEFAULT_MODE,
  CONNECTION_MODES,
  TOKEN_FILE,
  isLocalHost,
  validateRemoteUrl,
  normalizeRemoteUrl,
  normalizeMode,
  sanitizeToken,
  buildAuthHeaders,
  authHeaderFor,
  redactToken,
  createTokenStore,
  tokenFilePathFor,
  checkRemoteHealth,
  loadConnectionConfig,
  saveConnectionConfig,
  publicConnectionConfig,
  activeOriginFor,
};
