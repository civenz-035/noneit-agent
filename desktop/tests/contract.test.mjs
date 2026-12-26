import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const preload = fs.readFileSync(path.join(root, "src", "preload.js"), "utf8");
const main = fs.readFileSync(path.join(root, "src", "main.js"), "utf8");
const dts = fs.readFileSync(path.join(root, "src", "par-desktop.d.ts"), "utf8");

function matchAll(text, re) {
  return [...text.matchAll(re)].map((m) => m[1]);
}

test("every IPC channel used by preload is registered in main and vice versa", () => {
  const preloadChannels = new Set([
    ...matchAll(preload, /ipcRenderer\.invoke\("([^"]+)"/g),
    ...matchAll(preload, /ipcRenderer\.send\("([^"]+)"/g),
  ]);
  const mainChannels = new Set([
    ...matchAll(main, /\bhandle\("(desktop:[^"]+)"/g),
    ...matchAll(main, /\bon\("(desktop:[^"]+)"/g),
  ]);
  assert.ok(preloadChannels.size >= 15);
  assert.deepEqual([...preloadChannels].sort(), [...mainChannels].sort());
});

test("the renderer runs with contextIsolation on and nodeIntegration off", () => {
  assert.match(main, /contextIsolation:\s*true/);
  assert.match(main, /nodeIntegration:\s*false/);
  assert.match(main, /webSecurity:\s*true/);
  assert.match(main, /preload:\s*PRELOAD/);
  assert.equal(/nodeIntegration:\s*true|contextIsolation:\s*false|webSecurity:\s*false/.test(main), false);
});

test("preload exposes a single namespaced bridge and no raw ipcRenderer", () => {
  assert.match(preload, /contextBridge\.exposeInMainWorld\("parDesktop", desktop\)/);
  assert.equal(/exposeInMainWorld\([^)]*ipcRenderer/.test(preload), false);
});

test("the typed contract documents the exposed bridge", () => {
  for (const member of ["info():", "backend:", "dialogs:", "window:", "shell:", "app:", "onCommand("]) {
    assert.ok(dts.includes(member), `par-desktop.d.ts is missing ${member}`);
  }
  assert.ok(dts.includes("parDesktop?: ParDesktop"));
});

test("main registers the deep-link protocol and single-instance lock", () => {
  assert.match(main, /requestSingleInstanceLock/);
  assert.match(main, /setAsDefaultProtocolClient/);
  assert.match(main, /second-instance/);
});

test("preload injects chrome only on http(s) pages and wires the start page on file pages", () => {
  assert.match(preload, /location\.protocol === "file:"/);
  assert.match(preload, /location\.protocol === "http:"/);
  assert.match(preload, /mountDesktopChrome/);
});
