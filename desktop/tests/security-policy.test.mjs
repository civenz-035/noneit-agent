import test from "node:test";
import assert from "node:assert/strict";
import policy from "../src/lib/security-policy.js";

const { APP_CSP, APP_ORIGIN_PERMISSIONS, originOf } = policy;

test("CSP blocks plugins and remote scripts while allowing local app previews", () => {
  assert.match(APP_CSP, /default-src 'self'/);
  assert.match(APP_CSP, /object-src 'none'/);
  assert.match(APP_CSP, /script-src 'self'/);
  assert.match(APP_CSP, /frame-src 'self' blob: data: http: https:/);
  assert.doesNotMatch(APP_CSP, /unsafe-eval/);
});

test("only the permissions the UI actually uses are allowed", () => {
  assert.ok(APP_ORIGIN_PERMISSIONS.has("media"));
  assert.ok(APP_ORIGIN_PERMISSIONS.has("clipboard-sanitized-write"));
  assert.ok(!APP_ORIGIN_PERMISSIONS.has("geolocation"));
  assert.ok(!APP_ORIGIN_PERMISSIONS.has("openExternal"));
  assert.ok(!APP_ORIGIN_PERMISSIONS.has("serial"));
});

test("originOf normalises URLs and rejects garbage", () => {
  assert.equal(originOf("http://127.0.0.1:8137/ui/?x=1"), "http://127.0.0.1:8137");
  assert.equal(originOf("not a url"), null);
});
