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

module.exports = { APP_CSP, APP_ORIGIN_PERMISSIONS, originOf };
