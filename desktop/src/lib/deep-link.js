"use strict";

const PROTOCOL = "noneit-agent";

/**
 * Deep links:
 *   noneit-agent://session/<id>     open that session in a work window
 *   noneit-agent://open?session=<id> same, query form
 *   noneit-agent://new              new chat in the main window
 */
function parseDeepLink(raw) {
  if (typeof raw !== "string") return null;
  let url;
  try {
    url = new URL(raw.trim());
  } catch {
    return null;
  }
  if (url.protocol !== `${PROTOCOL}:`) return null;
  const host = url.hostname.toLowerCase();
  const segments = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  const sessionId = (url.searchParams.get("session") || (host === "session" ? segments[0] : "") || "").trim();
  if ((host === "session" && sessionId) || (host === "open" && sessionId)) {
    return { action: "session", sessionId: sessionId.slice(0, 128) };
  }
  if (host === "open") return { action: "open" };
  if (host === "new") return { action: "new" };
  return null;
}

function findDeepLink(argv) {
  for (const arg of argv || []) {
    if (typeof arg === "string" && arg.startsWith(`${PROTOCOL}://`)) {
      const parsed = parseDeepLink(arg);
      if (parsed) return parsed;
    }
  }
  return null;
}

module.exports = { PROTOCOL, parseDeepLink, findDeepLink };
