import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";
import ipcGuard from "../src/lib/ipc-guard.js";

const { createSenderGuard, sanitizeDialogOptions, isSafeExternalUrl, clampBadge } = ipcGuard;

const shellFile = path.resolve("/app/desktop/src/shell/start.html");
const guard = createSenderGuard({ getBackendOrigin: () => "http://127.0.0.1:8137", shellFile });

test("sender guard accepts only the local backend origin and the start page", () => {
  assert.equal(guard({ senderFrame: { url: "http://127.0.0.1:8137/ui/" } }), true);
  assert.equal(guard({ senderFrame: { url: pathToFileURL(shellFile).href } }), true);
  assert.equal(guard({ senderFrame: { url: "http://127.0.0.1:8138/ui/" } }), false);
  assert.equal(guard({ senderFrame: { url: "https://evil.example/" } }), false);
  assert.equal(guard({ senderFrame: { url: "file:///etc/passwd" } }), false);
  assert.equal(guard({ senderFrame: { url: "about:blank" } }), false);
  assert.equal(guard({ senderFrame: null }), false);
});

test("sender guard refuses everything while the backend has no origin", () => {
  const unguarded = createSenderGuard({ getBackendOrigin: () => null, shellFile });
  assert.equal(unguarded({ senderFrame: { url: "http://127.0.0.1:8137/ui/" } }), false);
});

test("dialog options are sanitized and unknown keys dropped", () => {
  const cleaned = sanitizeDialogOptions({
    title: "Save",
    defaultPath: "/tmp/x",
    buttonLabel: "Save",
    evil: true,
    filters: [{ name: "Text", extensions: ["txt", "../bad", "md"] }, "nope"],
  });
  assert.deepEqual(cleaned, {
    title: "Save",
    defaultPath: "/tmp/x",
    buttonLabel: "Save",
    filters: [{ name: "Text", extensions: ["txt", "md"] }],
  });
  assert.deepEqual(sanitizeDialogOptions("bad"), {});
  assert.deepEqual(sanitizeDialogOptions({ filters: [{ name: "X", extensions: ["txt"] }] }, { allowFilters: false }), {});
});

test("external URLs allow only http and https", () => {
  assert.equal(isSafeExternalUrl("https://example.com"), true);
  assert.equal(isSafeExternalUrl("http://127.0.0.1:8000"), true);
  assert.equal(isSafeExternalUrl("javascript:alert(1)"), false);
  assert.equal(isSafeExternalUrl("file:///etc/passwd"), false);
  assert.equal(isSafeExternalUrl("smb://server/share"), false);
  assert.equal(isSafeExternalUrl(""), false);
});

test("badge count is clamped to 0..999", () => {
  assert.equal(clampBadge(-5), 0);
  assert.equal(clampBadge("abc"), 0);
  assert.equal(clampBadge(4.9), 4);
  assert.equal(clampBadge(5000), 999);
});
