"use strict";

/** Permissions the agent UI may request, and only from the local backend origin. */
const APP_ORIGIN_PERMISSIONS = new Set(["media", "clipboard-sanitized-write", "fullscreen", "notifications"]);

/**
 * CSP for the agent UI document. Scripts stay local (generated previews use
 * inline scripts and Tailwind's CDN build inside sandboxed frames), frames may
 * show app previews, and nothing may load plugins or be the base for forms.
 */
const APP_CSP = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: http: https:",
  "media-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self' ws: wss: http: https:",
  "frame-src 'self' blob: data: http: https:",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

function originOf(url) {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

function wsOriginOf(origin) {
  try {
    const parsed = new URL(origin);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
    return parsed.origin;
  } catch {
    return null;
  }
}

/**
 * CSP scoped to the active backend origin (local 127.0.0.1:port or the
 * configured remote server). No wildcard origins: only `'self'`, the active
 * origin and its WebSocket counterpart are allowed for network and embeds.
 */
const WEB_PROTOCOLS = new Set(["http:", "https:"]);

function buildAppCsp(origin) {
  let parsed;
  try {
    parsed = new URL(origin);
  } catch {
    return APP_CSP;
  }
  if (!parsed.hostname || !WEB_PROTOCOLS.has(parsed.protocol)) return APP_CSP;
  const httpOrigin = parsed.origin;
  const wsOrigin = wsOriginOf(httpOrigin);
  return [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com",
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: ${httpOrigin}`,
    `media-src 'self' data: blob: ${httpOrigin}`,
    "font-src 'self' data:",
    `connect-src 'self' ${httpOrigin}${wsOrigin ? ` ${wsOrigin}` : ""}`,
    `frame-src 'self' blob: data: ${httpOrigin}`,
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    `form-action 'self' ${httpOrigin}`,
  ].join("; ");
}

module.exports = { APP_CSP, APP_ORIGIN_PERMISSIONS, originOf, wsOriginOf, buildAppCsp };
