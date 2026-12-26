import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import windowState from "../src/lib/window-state.js";

const { sanitizeBounds, centeredBounds, DesktopConfigStore, MIN_WIDTH, MIN_HEIGHT } = windowState;

const displays = [
  { workArea: { x: 0, y: 0, width: 1920, height: 1040 } },
  { workArea: { x: 1920, y: 0, width: 2560, height: 1400 } },
];

test("no saved state centres a default window on the primary display", () => {
  const result = sanitizeBounds(null, displays);
  assert.equal(result.maximized, false);
  assert.equal(result.bounds.width, 1280);
  assert.equal(result.bounds.x, (1920 - 1280) / 2);
  assert.equal(result.bounds.y, (1040 - 820) / 2);
});

test("saved state on a connected display is restored including maximized", () => {
  const result = sanitizeBounds({ x: 2000, y: 100, width: 1400, height: 900, maximized: true }, displays);
  assert.deepEqual(result, { bounds: { x: 2000, y: 100, width: 1400, height: 900 }, maximized: true });
});

test("state on a disconnected monitor moves back to the primary display", () => {
  const result = sanitizeBounds({ x: 9000, y: 100, width: 1200, height: 800, maximized: true }, displays);
  assert.equal(result.maximized, false);
  assert.deepEqual(result.bounds, { x: (1920 - 1280) / 2, y: (1040 - 820) / 2, width: 1280, height: 820 });
});

test("tiny saved sizes are clamped to the minimum window size", () => {
  const result = sanitizeBounds({ x: 100, y: 100, width: 200, height: 100 }, displays);
  assert.equal(result.bounds.width, MIN_WIDTH);
  assert.equal(result.bounds.height, MIN_HEIGHT);
});

test("a window on a disconnected monitor is re-centred on the primary display", () => {
  const result = sanitizeBounds({ x: 9000, y: 10, width: 1200, height: 800 }, displays);
  assert.equal(result.bounds.x, (1920 - 1280) / 2);
  assert.equal(result.bounds.y, (1040 - 820) / 2);
});

test("a window spanning a secondary display keeps its position", () => {
  const result = sanitizeBounds({ x: 1900, y: 10, width: 1200, height: 800 }, displays);
  assert.equal(result.bounds.x, 1900);
  assert.equal(result.bounds.y, 10);
});

test("centeredBounds shrinks to fit a work area smaller than the default", () => {
  const bounds = centeredBounds({ workArea: { x: 0, y: 0, width: 800, height: 600 } }, { width: 1280, height: 820 });
  assert.equal(bounds.width, 800);
  assert.equal(bounds.height, 600);
  assert.equal(bounds.x, 0);
  assert.equal(bounds.y, 0);
});

test("DesktopConfigStore persists keys, window state and trims session history", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "par-desktop-"));
  const store = new DesktopConfigStore(dir);
  store.set("projectRoot", "/tmp/project");
  store.saveWindowState({ x: 1, y: 2, width: 900, height: 700, maximized: false });
  for (let i = 0; i < 15; i += 1) store.saveSessionWindow(`session-${i}`, { x: i, y: i, width: 900, height: 700 });
  store.saveOpenSessions([{ sessionId: "a" }, { sessionId: "b" }, null, { sessionId: 3 }]);

  const reopened = new DesktopConfigStore(dir);
  assert.equal(reopened.get("projectRoot"), "/tmp/project");
  assert.equal(reopened.getWindowState().width, 900);
  assert.ok(reopened.getSessionWindowBounds("session-14"));
  assert.equal(reopened.getSessionWindowBounds("session-0"), null);
  assert.deepEqual(reopened.getOpenSessions(), [{ sessionId: "a" }, { sessionId: "b" }]);
});
