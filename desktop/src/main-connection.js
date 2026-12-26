"use strict";

const {
  validateRemoteUrl,
  normalizeMode,
  buildAuthHeaders,
  checkRemoteHealth,
  createTokenStore,
  tokenFilePathFor,
  loadConnectionConfig,
  saveConnectionConfig,
  publicConnectionConfig,
  activeOriginFor,
  redactToken,
} = require("./lib/connection");

function createConnectionController(deps) {
  let tokenStore = null;
  let connection = { mode: "local", remoteUrl: "", token: "", hasToken: false, insecure: false };
  let remoteStatus = null;
  let remoteCheckSeq = 0;

  function localBackendUrl() {
    const backend = deps.getBackend();
    return backend && backend.url ? backend.url : "";
  }

  function isRemoteMode() {
    return connection.mode === "remote";
  }

  function activeBaseUrl() {
    if (isRemoteMode()) return connection.remoteUrl || "";
    return localBackendUrl();
  }

  function backendOrigin() {
    return activeOriginFor({
      mode: connection.mode,
      remoteUrl: connection.remoteUrl,
      localUrl: localBackendUrl(),
    });
  }

  function remoteAuth() {
    if (!isRemoteMode() || !connection.token || !connection.remoteUrl) return null;
    const origin = activeOriginFor({ mode: "remote", remoteUrl: connection.remoteUrl });
    return origin ? { origin, token: connection.token } : null;
  }

  function authHeadersFor(url) {
    if (!isRemoteMode() || !connection.token) return {};
    try {
      const origin = activeOriginFor({ mode: "remote", remoteUrl: connection.remoteUrl });
      return origin && new URL(url).origin === origin ? buildAuthHeaders(connection.token) : {};
    } catch {
      return {};
    }
  }

  function activeStatus() {
    if (isRemoteMode()) {
      return (
        remoteStatus || {
          state: "starting",
          phase: "remote",
          port: null,
          url: connection.remoteUrl || null,
          error: null,
          mode: "remote",
        }
      );
    }
    const backend = deps.getBackend();
    const status = backend ? backend.getStatus() : { state: "stopped", phase: null, port: null, url: null, error: null };
    return { ...status, mode: "local" };
  }

  function connectionPublicConfig() {
    return publicConnectionConfig(connection, {
      encryptionAvailable: Boolean(tokenStore && tokenStore.isEncryptionAvailable()),
    });
  }

  function setRemoteStatus(patch) {
    remoteStatus = {
      state: "starting",
      phase: "remote",
      port: null,
      url: connection.remoteUrl || null,
      error: null,
      mode: "remote",
      ...patch,
    };
    deps.broadcast(remoteStatus);
    return remoteStatus;
  }

  async function loadStartPage() {
    const win = deps.getMainWindow();
    if (!win || win.isDestroyed()) return;
    deps.setAppLoaded(false);
    await win.loadFile(deps.getStartPage()).catch(() => {});
  }

  async function connectRemote() {
    const seq = ++remoteCheckSeq;
    if (!validateRemoteUrl(connection.remoteUrl).ok) {
      return setRemoteStatus({
        state: "error",
        phase: null,
        error: {
          code: "invalid",
          message: "ยังไม่ได้ตั้งค่า URL ของเซิร์ฟเวอร์ระยะไกล",
          detail: "กรอก URL เช่น https://example.com หรือ http://127.0.0.1:8137",
        },
      });
    }
    // Show the start page (with progress) while the health check runs.
    if (deps.isAppLoaded()) await loadStartPage();
    setRemoteStatus({ state: "starting", phase: "remote", error: null });
    const result = await checkRemoteHealth({ remoteUrl: connection.remoteUrl, token: connection.token });
    if (seq !== remoteCheckSeq) return activeStatus();
    if (!result.ok) {
      return setRemoteStatus({
        state: "error",
        phase: null,
        error: {
          code: result.error.code,
          message: result.error.message,
          detail: redactToken(result.error.detail || "", connection.token),
        },
      });
    }
    setRemoteStatus({ state: "ready", phase: "ready", error: null });
    if (!deps.isAppLoaded()) deps.loadApp();
    deps.restoreSessions();
    for (const link of deps.takeDeepLinks()) deps.handleDeepLink(link);
    return activeStatus();
  }

  async function retryActiveConnection() {
    if (isRemoteMode()) {
      if (!deps.isAppLoaded()) await loadStartPage();
      return connectRemote();
    }
    return deps.getBackend().restart();
  }

  /** Start whichever backend the saved connection mode points at (used on boot and after settings save). */
  async function applyConnectionMode() {
    remoteCheckSeq += 1;
    if (isRemoteMode()) {
      const backend = deps.getBackend();
      if (backend && backend.state !== "stopped") await backend.stop().catch(() => {});
      return connectRemote();
    }
    remoteStatus = null;
    deps.broadcast(activeStatus());
    const backend = deps.getBackend();
    if (backend) {
      if (backend.state === "ready" || backend.state === "starting") {
        await backend.restart().catch(() => {});
      } else {
        await backend.start().catch(() => {});
      }
    }
    return activeStatus();
  }

  function reloadConfig() {
    connection = loadConnectionConfig({ store: deps.getConfigStore(), tokenStore });
  }

  function initialize({ store, safeStorage, userDataDir }) {
    tokenStore = createTokenStore({ safeStorage, filePath: tokenFilePathFor(userDataDir) });
    connection = loadConnectionConfig({ store, tokenStore });
    if (process.env.PAR_REMOTE_URL) {
      const envUrl = validateRemoteUrl(process.env.PAR_REMOTE_URL);
      if (envUrl.ok) {
        connection = { ...connection, mode: "remote", remoteUrl: envUrl.url, insecure: envUrl.insecure };
      }
    }
  }

  async function saveConfig(payload = {}) {
    const mode = normalizeMode(payload && payload.mode);
    const saved = saveConnectionConfig({
      store: deps.getConfigStore(),
      tokenStore,
      mode,
      remoteUrl: payload && payload.remoteUrl,
      token: payload && payload.token,
      clearToken: Boolean(payload && payload.clearToken),
      encryptionAvailable: Boolean(tokenStore && tokenStore.isEncryptionAvailable()),
    });
    if (!saved.ok) return saved;
    reloadConfig();
    await loadStartPage();
    remoteCheckSeq += 1;
    const status = await applyConnectionMode();
    return { ok: true, error: "", config: connectionPublicConfig(), status };
  }

  async function testRemote(payload = {}) {
    const url = payload && typeof payload.remoteUrl === "string" ? payload.remoteUrl : "";
    const rawToken = payload && typeof payload.token === "string" ? payload.token.trim() : "";
    const token = rawToken || connection.token;
    const result = await checkRemoteHealth({ remoteUrl: url, token });
    return {
      ok: result.ok,
      code: result.code,
      status: result.status,
      error: result.error ? { ...result.error, detail: redactToken(result.error.detail || "", token) } : null,
    };
  }

  return {
    initialize,
    isRemoteMode,
    activeBaseUrl,
    backendOrigin,
    remoteAuth,
    authHeadersFor,
    activeStatus,
    connectionPublicConfig,
    remoteUrl: () => connection.remoteUrl,
    setRemoteStatus,
    connectRemote,
    retryActiveConnection,
    applyConnectionMode,
    saveConfig,
    testRemote,
  };
}

module.exports = { createConnectionController };
