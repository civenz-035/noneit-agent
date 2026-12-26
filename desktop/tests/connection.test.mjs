import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import connection from "../src/lib/connection.js";
import windowState from "../src/lib/window-state.js";
import ipcGuard from "../src/lib/ipc-guard.js";
import policy from "../src/lib/security-policy.js";

const {
  validateRemoteUrl,
  normalizeRemoteUrl,
  buildAuthHeaders,
  authHeaderFor,
  redactToken,
  sanitizeToken,
  createTokenStore,
  tokenFilePathFor,
  checkRemoteHealth,
  loadConnectionConfig,
  saveConnectionConfig,
  publicConnectionConfig,
  activeOriginFor,
  isLocalHost,
} = connection;
const { DesktopConfigStore } = windowState;
const { createSenderGuard } = ipcGuard;
const { buildAppCsp, APP_CSP } = policy;

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "par-conn-"));
}

function fakeSafeStorage({ available = true } = {}) {
  return {
    calls: 0,
    isEncryptionAvailable() {
      return available;
    },
    encryptString(text) {
      this.calls += 1;
      return Buffer.from(`enc:${text}`, "utf8");
    },
    decryptString(buf) {
      return buf.toString("utf8").replace(/^enc:/, "");
    },
  };
}

// ---------- URL validation ----------

test("validateRemoteUrl trims whitespace and strips trailing slashes", () => {
  const res = validateRemoteUrl("  https://example.com///  ");
  assert.equal(res.ok, true);
  assert.equal(res.url, "https://example.com");
  assert.equal(res.insecure, false);
  const withPath = validateRemoteUrl("https://example.com/agent/");
  assert.equal(withPath.url, "https://example.com/agent");
});

test("validateRemoteUrl adds a scheme: https for public hosts, http for local hosts", () => {
  assert.equal(validateRemoteUrl("example.com").url, "https://example.com");
  assert.equal(validateRemoteUrl("localhost:8137").url, "http://localhost:8137");
  assert.equal(validateRemoteUrl("192.168.1.20:8137").url, "http://192.168.1.20:8137");
  assert.equal(validateRemoteUrl("10.0.0.5").url, "http://10.0.0.5");
  assert.equal(validateRemoteUrl("172.20.0.1:8000").url, "http://172.20.0.1:8000");
  assert.equal(validateRemoteUrl("box.local:8000").url, "http://box.local:8000");
});

test("validateRemoteUrl rejects invalid schemes, credentials, query and empty input", () => {
  assert.equal(validateRemoteUrl("").ok, false);
  assert.equal(validateRemoteUrl("   ").ok, false);
  assert.equal(validateRemoteUrl("ftp://example.com").ok, false);
  assert.equal(validateRemoteUrl("file:///etc/passwd").ok, false);
  assert.equal(validateRemoteUrl("javascript:alert(1)").ok, false);
  assert.equal(validateRemoteUrl("https://user:pass@example.com").ok, false);
  assert.equal(validateRemoteUrl("https://example.com/?a=1").ok, false);
  assert.equal(validateRemoteUrl("https://example.com/#top").ok, false);
  assert.equal(validateRemoteUrl("http://").ok, false);
  assert.equal(validateRemoteUrl("not a url").ok, false);
});

test("validateRemoteUrl flags plain http to a public host as insecure", () => {
  const res = validateRemoteUrl("http://example.com");
  assert.equal(res.ok, true);
  assert.equal(res.insecure, true);
  assert.equal(validateRemoteUrl("http://127.0.0.1:8137").insecure, false);
});

test("normalizeRemoteUrl matches validateRemoteUrl and isLocalHost knows private ranges", () => {
  assert.deepEqual(normalizeRemoteUrl("example.com"), validateRemoteUrl("example.com"));
  assert.equal(isLocalHost("localhost"), true);
  assert.equal(isLocalHost("192.168.0.10"), true);
  assert.equal(isLocalHost("8.8.8.8"), false);
});

// ---------- auth headers ----------

test("buildAuthHeaders returns a Bearer header only for a clean token", () => {
  assert.deepEqual(buildAuthHeaders("secret-token"), { Authorization: "Bearer secret-token" });
  assert.deepEqual(buildAuthHeaders("  secret-token  "), { Authorization: "Bearer secret-token" });
  assert.deepEqual(buildAuthHeaders(""), {});
  assert.deepEqual(buildAuthHeaders(undefined), {});
  assert.deepEqual(buildAuthHeaders("bad\ntoken"), {});
  assert.equal(sanitizeToken("a\r\nb"), "");
});

test("authHeaderFor attaches Bearer only to the configured remote origin", () => {
  const auth = { origin: "https://remote.example.com", token: "tok" };
  assert.equal(authHeaderFor("https://remote.example.com/api/health", auth), "Bearer tok");
  assert.equal(authHeaderFor("https://remote.example.com:443/ui/", auth), "Bearer tok");
  assert.equal(authHeaderFor("https://other.example.com/api/health", auth), null);
  assert.equal(authHeaderFor("http://remote.example.com/api/health", auth), null);
  assert.equal(authHeaderFor("https://remote.example.com.evil.test/", auth), null);
  assert.equal(authHeaderFor("http://127.0.0.1:8137/api/health", auth), null);
  assert.equal(authHeaderFor("", auth), null);
  assert.equal(authHeaderFor("https://remote.example.com/", { origin: auth.origin, token: "" }), null);
  assert.equal(authHeaderFor("https://remote.example.com/", { origin: "javascript:alert(1)", token: "tok" }), null);
});

test("redactToken removes the token from log and error text", () => {
  assert.equal(redactToken("failed with tok here", "tok"), "failed with *** here");
  assert.equal(redactToken("nothing to hide", ""), "nothing to hide");
  assert.equal(redactToken("null", "tok"), "null");
});

// ---------- token store ----------

test("token store encrypts with safeStorage and round-trips", () => {
  const dir = tempDir();
  const saf = fakeSafeStorage();
  const store = createTokenStore({ safeStorage: saf, filePath: tokenFilePathFor(dir) });
  assert.equal(store.isEncryptionAvailable(), true);
  const saved = store.save("super-secret");
  assert.equal(saved.ok, true);
  assert.equal(saved.encrypted, true);
  const raw = fs.readFileSync(tokenFilePathFor(dir), "utf8");
  assert.ok(raw.startsWith("v1:"));
  assert.ok(!raw.includes("super-secret"));
  assert.equal(store.load(), "super-secret");
  assert.equal(store.hasToken(), true);
  store.clear();
  assert.equal(store.load(), "");
  assert.equal(store.hasToken(), false);
});

test("token store falls back gracefully when safeStorage is unavailable", () => {
  const dir = tempDir();
  const store = createTokenStore({
    safeStorage: fakeSafeStorage({ available: false }),
    filePath: tokenFilePathFor(dir),
  });
  assert.equal(store.isEncryptionAvailable(), false);
  const saved = store.save("fallback-secret");
  assert.equal(saved.ok, true);
  assert.equal(saved.encrypted, false);
  const raw = fs.readFileSync(tokenFilePathFor(dir), "utf8");
  assert.ok(raw.startsWith("b64:"));
  assert.ok(!raw.includes("fallback-secret"));
  assert.equal(store.load(), "fallback-secret");
  if (process.platform !== "win32") {
    assert.equal(fs.statSync(tokenFilePathFor(dir)).mode & 0o777, 0o600);
  }
});

test("token store without safeStorage still saves and clears", () => {
  const dir = tempDir();
  const store = createTokenStore({ safeStorage: null, filePath: tokenFilePathFor(dir) });
  assert.equal(store.save("token-only").ok, true);
  assert.equal(store.load(), "token-only");
  store.save("");
  assert.equal(store.load(), "");
  // decrypt failure returns empty, never throws
  fs.writeFileSync(tokenFilePathFor(dir), "v1:AAAA", { mode: 0o600 });
  assert.equal(createTokenStore({ safeStorage: null, filePath: tokenFilePathFor(dir) }).load(), "");
});

// ---------- config persistence ----------

test("connection config persists local/remote mode and URL, keeps token private", () => {
  const dir = tempDir();
  const store = new DesktopConfigStore(dir);
  const saf = fakeSafeStorage();
  const tokenStore = createTokenStore({ safeStorage: saf, filePath: tokenFilePathFor(dir) });

  let cfg = loadConnectionConfig({ store, tokenStore });
  assert.equal(cfg.mode, "local");
  assert.equal(cfg.remoteUrl, "");
  assert.equal(cfg.hasToken, false);

  const saved = saveConnectionConfig({
    store,
    tokenStore,
    mode: "remote",
    remoteUrl: "https://remote.example.com/",
    token: "secret",
  });
  assert.equal(saved.ok, true);
  assert.equal(saved.config.mode, "remote");
  assert.equal(saved.config.remoteUrl, "https://remote.example.com");
  assert.equal(saved.config.hasToken, true);
  assert.equal("token" in saved.config, false);

  const reopened = new DesktopConfigStore(dir);
  cfg = loadConnectionConfig({ store: reopened, tokenStore });
  assert.equal(cfg.mode, "remote");
  assert.equal(cfg.remoteUrl, "https://remote.example.com");
  assert.equal(cfg.token, "secret");

  const bad = saveConnectionConfig({ store, tokenStore, mode: "remote", remoteUrl: "ftp://bad" });
  assert.equal(bad.ok, false);
  assert.ok(bad.error.length > 0);

  // Switching back to local keeps the saved remote URL for one-click return.
  const back = saveConnectionConfig({ store, tokenStore, mode: "local" });
  assert.equal(back.ok, true);
  assert.equal(back.config.mode, "local");
  assert.equal(back.config.remoteUrl, "https://remote.example.com");
  assert.equal(back.config.hasToken, true);

  const cleared = saveConnectionConfig({ store, tokenStore, mode: "remote", remoteUrl: "https://remote.example.com", clearToken: true });
  assert.equal(cleared.ok, true);
  assert.equal(cleared.config.hasToken, false);
});

test("publicConnectionConfig never includes the token field", () => {
  const pub = publicConnectionConfig({ mode: "remote", remoteUrl: "https://x.test", token: "secret", hasToken: true }, { encryptionAvailable: true });
  assert.deepEqual(pub, {
    mode: "remote",
    remoteUrl: "https://x.test",
    hasToken: true,
    insecure: false,
    encryptionAvailable: true,
  });
  assert.equal("token" in pub, false);
});

// ---------- health check ----------

test("checkRemoteHealth succeeds on 2xx and sends Bearer only when a token is set", async () => {
  const calls = [];
  const fetchImpl = async (url, opts) => {
    calls.push({ url, opts });
    return { ok: true, status: 200 };
  };
  const res = await checkRemoteHealth({ remoteUrl: "https://remote.example.com/", token: "tok", fetchImpl });
  assert.equal(res.ok, true);
  assert.equal(calls[0].url, "https://remote.example.com/api/health");
  assert.deepEqual(calls[0].opts.headers, { Authorization: "Bearer tok" });

  await checkRemoteHealth({ remoteUrl: "https://remote.example.com", fetchImpl });
  assert.deepEqual(calls[1].opts.headers, {});
});

test("checkRemoteHealth maps 401/403 to auth failure and never echoes the token", async () => {
  for (const status of [401, 403]) {
    const res = await checkRemoteHealth({
      remoteUrl: "https://remote.example.com",
      token: "tok-123",
      fetchImpl: async () => ({ ok: false, status }),
    });
    assert.equal(res.ok, false);
    assert.equal(res.code, "auth");
    assert.equal(res.status, status);
    assert.ok(!JSON.stringify(res).includes("tok-123"));
  }
});

test("checkRemoteHealth maps other HTTP errors, network errors, timeouts and bad URLs", async () => {
  const httpErr = await checkRemoteHealth({
    remoteUrl: "https://remote.example.com",
    fetchImpl: async () => ({ ok: false, status: 500 }),
  });
  assert.equal(httpErr.code, "http");

  const netErr = await checkRemoteHealth({
    remoteUrl: "https://remote.example.com",
    token: "tok",
    fetchImpl: async () => {
      const err = new Error("connect ECONNREFUSED tok");
      throw err;
    },
  });
  assert.equal(netErr.code, "unreachable");
  assert.ok(!JSON.stringify(netErr).includes("tok"));

  const timeoutErr = await checkRemoteHealth({
    remoteUrl: "https://remote.example.com",
    fetchImpl: async () => {
      const err = new Error("aborted");
      err.name = "TimeoutError";
      throw err;
    },
  });
  assert.equal(timeoutErr.code, "unreachable");

  const invalid = await checkRemoteHealth({ remoteUrl: "ftp://x", fetchImpl: async () => assert.fail("must not fetch") });
  assert.equal(invalid.code, "invalid");
});

// ---------- active origin, guard, CSP ----------

test("activeOriginFor returns remote origin only in remote mode", () => {
  assert.equal(activeOriginFor({ mode: "local", remoteUrl: "https://remote.example.com", localUrl: "http://127.0.0.1:8137" }), "http://127.0.0.1:8137");
  assert.equal(activeOriginFor({ mode: "remote", remoteUrl: "https://remote.example.com/ui", localUrl: "http://127.0.0.1:8137" }), "https://remote.example.com");
  assert.equal(activeOriginFor({ mode: "remote", remoteUrl: "ftp://x", localUrl: "http://127.0.0.1:8137" }), null);
  assert.equal(activeOriginFor({ mode: "local", localUrl: "" }), null);
});

test("IPC sender guard accepts the configured remote origin only when remote is configured", () => {
  let mode = "local";
  let remoteUrl = "";
  let localUrl = "http://127.0.0.1:8137";
  const guard = createSenderGuard({
    getBackendOrigin: () => activeOriginFor({ mode, remoteUrl, localUrl }),
    shellFile: "/app/shell/start.html",
  });
  const event = (url) => ({ senderFrame: { url } });

  assert.equal(guard(event("http://127.0.0.1:8137/ui/")), true);
  assert.equal(guard(event("https://remote.example.com/ui/")), false);

  mode = "remote";
  remoteUrl = "https://remote.example.com";
  assert.equal(guard(event("https://remote.example.com/ui/")), true);
  assert.equal(guard(event("http://127.0.0.1:8137/ui/")), false);
  assert.equal(guard(event("https://evil.example.com/ui/")), false);

  mode = "remote";
  remoteUrl = "not a url";
  assert.equal(guard(event("https://remote.example.com/ui/")), false);
});

test("buildAppCsp scopes network and embeds to the active origin with no wildcards", () => {
  const csp = buildAppCsp("https://remote.example.com");
  assert.match(csp, /default-src 'self'/);
  assert.match(csp, /object-src 'none'/);
  assert.match(csp, /script-src 'self'/);
  assert.match(csp, /connect-src 'self' https:\/\/remote\.example\.com wss:\/\/remote\.example\.com/);
  assert.match(csp, /img-src 'self' data: blob: https:\/\/remote\.example\.com/);
  assert.match(csp, /frame-src 'self' blob: data: https:\/\/remote\.example\.com/);
  assert.equal(csp.includes("*"), false);
  assert.equal(/connect-src[^;]*\bhttp:/.test(csp), false);
  assert.equal(/frame-src[^;]*\bhttp: https:/.test(csp), false);

  const local = buildAppCsp("http://127.0.0.1:8137");
  assert.match(local, /connect-src 'self' http:\/\/127\.0\.0\.1:8137 ws:\/\/127\.0\.0\.1:8137/);
  assert.equal(local.includes("remote.example.com"), false);

  assert.equal(buildAppCsp("javascript:alert(1)"), APP_CSP);
  assert.equal(buildAppCsp(null), APP_CSP);
});

test("connection IPC channels exist in both preload and main", () => {
  const root = path.resolve(import.meta.dirname, "..");
  const preload = fs.readFileSync(path.join(root, "src/preload.js"), "utf8");
  const main = fs.readFileSync(path.join(root, "src/main.js"), "utf8");
  const channels = [
    "desktop:connection:get-config",
    "desktop:connection:save-config",
    "desktop:connection:test",
    "desktop:connection:retry",
  ];
  for (const ch of channels) {
    assert.ok(preload.includes(`"${ch}"`), `preload missing ${ch}`);
    assert.ok(main.includes(`"${ch}"`), `main missing ${ch}`);
  }
});
