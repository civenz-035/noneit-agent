/* Shared Workspace Shell HTTP & WebSocket helper.
 * Classic script loaded before files_ops_dialogs.js and workspace modules.
 * Exposes window.PARWorkspaceHttp for Bearer-token propagation and session keys.
 */
(() => {
  "use strict";

  const TOKEN_KEY = "par_api_token";

  function getToken() {
    try {
      return localStorage.getItem(TOKEN_KEY) || "";
    } catch {
      return "";
    }
  }

  function buildHeaders(rawHeaders, body) {
    const headers = { ...(rawHeaders || {}) };
    const token = getToken();
    const hasAuth = Object.keys(headers).some((k) => k.toLowerCase() === "authorization");
    if (token && !hasAuth) {
      headers.Authorization = `Bearer ${token}`;
    }
    const hasContentType = Object.keys(headers).some((k) => k.toLowerCase() === "content-type");
    if (body && typeof body === "string" && !hasContentType) {
      headers["Content-Type"] = "application/json";
    }
    return headers;
  }

  function wsFetch(path, options = {}) {
    const headers = buildHeaders(options.headers, options.body);
    return fetch(path, { credentials: "same-origin", ...options, headers });
  }

  function appendWsToken(url) {
    const text = String(url || "");
    const token = getToken();
    if (!token || !text) return text;
    if (/[?&]token=/.test(text)) return text;
    const sep = text.includes("?") ? "&" : "?";
    return `${text}${sep}token=${encodeURIComponent(token)}`;
  }

  function isSelfUiUrl(url) {
    const text = String(url || "").trim();
    if (!text) return true;
    try {
      const parsed = new URL(text, window.location.origin);
      if (!["http:", "https:"].includes(parsed.protocol)) return true;
      if (parsed.origin === window.location.origin) {
        const path = parsed.pathname.replace(/\/+$/, "");
        if (path === "/ui" || path.startsWith("/ui/")) return true;
      }
      return false;
    } catch {
      return true;
    }
  }

  function workspaceKey(detail) {
    const d = detail || {};
    const ws = d.workspace || d.effective || {};
    const sid = d.sessionId || window.PARWorkspacePicker?.getSessionId?.() || "";
    const kind = ws.kind || "";
    const node = ws.node || "";
    const root = ws.root || "";
    return `${sid}|${kind}|${node}|${root}`;
  }

  window.PARWorkspaceHttp = {
    getToken,
    fetch: wsFetch,
    appendWsToken,
    isSelfUiUrl,
    workspaceKey,
  };
})();
