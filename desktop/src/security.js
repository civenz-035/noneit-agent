"use strict";

const { shell } = require("electron");
const { isSafeExternalUrl } = require("./lib/ipc-guard");
const { APP_CSP, APP_ORIGIN_PERMISSIONS, originOf, buildAppCsp } = require("./lib/security-policy");
const { authHeaderFor } = require("./lib/connection");

/**
 * Session-level policy: deny every permission request except the few the agent
 * UI needs (microphone for voice input, clipboard write, notifications) and
 * only for the local backend origin. Adds a CSP header to the backend pages.
 */
function configureSessionSecurity(session, { getBackendOrigin, getRemoteAuth }) {
  const allowed = (wc, permission, requestingOrigin) => {
    const backend = getBackendOrigin();
    if (!backend) return false;
    const frameOrigin = (wc && originOf(wc.getURL && wc.getURL())) || requestingOrigin;
    return originOf(frameOrigin) === backend && APP_ORIGIN_PERMISSIONS.has(permission);
  };

  session.setPermissionRequestHandler((wc, permission, callback, details) => {
    callback(allowed(wc, permission, details && details.requestingUrl));
  });

  session.setPermissionCheckHandler((wc, permission, requestingOrigin) => {
    return allowed(wc, permission, requestingOrigin);
  });

  session.webRequest.onHeadersReceived((details, callback) => {
    const backend = getBackendOrigin();
    if (!backend || details.resourceType !== "mainFrame" || originOf(details.url) !== backend) {
      callback({ responseHeaders: details.responseHeaders });
      return;
    }
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        "Content-Security-Policy": [buildAppCsp(backend)],
      },
    });
  });

  if (typeof getRemoteAuth === "function") {
    session.webRequest.onBeforeSendHeaders((details, callback) => {
      const auth = getRemoteAuth();
      const header = auth ? authHeaderFor(details.url, auth) : null;
      if (header) {
        details.requestHeaders.Authorization = header;
      }
      callback({ requestHeaders: details.requestHeaders });
    });
  }
}

/** Navigation policy per window: stay on the local backend, send the rest to the browser. */
function hardenWebContents(webContents, { getBackendOrigin }) {
  webContents.setWindowOpenHandler(({ url }) => {
    const backend = getBackendOrigin();
    if (backend && originOf(url) === backend) {
      webContents.loadURL(url);
    } else if (isSafeExternalUrl(url)) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  webContents.on("will-navigate", (event, url) => {
    const backend = getBackendOrigin();
    const target = originOf(url);
    if (backend && target === backend) return;
    if (target === "file:" && url.endsWith("/src/shell/start.html")) return;
    event.preventDefault();
    if (isSafeExternalUrl(url)) shell.openExternal(url);
  });

  webContents.on("will-attach-webview", (event) => {
    event.preventDefault();
  });
}

module.exports = { APP_CSP, APP_ORIGIN_PERMISSIONS, configureSessionSecurity, hardenWebContents, originOf, buildAppCsp };
