"use strict";

const { fileURLToPath } = require("node:url");

/**
 * Only our own renderer pages may call privileged IPC:
 *  - the agent UI served from the local backend origin, or
 *  - the bundled start page (file://.../src/shell/start.html).
 */
function createSenderGuard({ getBackendOrigin, shellFile }) {
  const shellPath = shellFile ? require("node:path").resolve(shellFile) : null;
  return function isTrustedSender(event) {
    try {
      const frameUrl = event && event.senderFrame && event.senderFrame.url;
      if (!frameUrl) return false;
      const parsed = new URL(frameUrl);
      if (parsed.protocol === "file:") {
        return Boolean(shellPath) && require("node:path").resolve(fileURLToPath(parsed)) === shellPath;
      }
      const origin = getBackendOrigin();
      return Boolean(origin) && parsed.origin === origin;
    } catch {
      return false;
    }
  };
}

function sanitizeDialogOptions(raw, { allowFilters = true } = {}) {
  const input = raw && typeof raw === "object" ? raw : {};
  const options = {
    title: typeof input.title === "string" ? input.title.slice(0, 120) : undefined,
    defaultPath: typeof input.defaultPath === "string" ? input.defaultPath.slice(0, 1024) : undefined,
    buttonLabel: typeof input.buttonLabel === "string" ? input.buttonLabel.slice(0, 60) : undefined,
  };
  if (allowFilters && Array.isArray(input.filters)) {
    options.filters = input.filters
      .filter((f) => f && typeof f.name === "string" && Array.isArray(f.extensions))
      .slice(0, 10)
      .map((f) => ({
        name: f.name.slice(0, 60),
        extensions: f.extensions.filter((e) => typeof e === "string" && /^[A-Za-z0-9*]+$/.test(e)).slice(0, 20),
      }));
  }
  return Object.fromEntries(Object.entries(options).filter(([, v]) => v !== undefined));
}

function isSafeExternalUrl(raw) {
  try {
    const url = new URL(raw);
    return url.protocol === "https:" || url.protocol === "http:";
  } catch {
    return false;
  }
}

function clampBadge(raw) {
  const n = Number(raw);
  if (!Number.isFinite(n) || n <= 0) return 0;
  return Math.min(Math.floor(n), 999);
}

module.exports = { createSenderGuard, sanitizeDialogOptions, isSafeExternalUrl, clampBadge };
