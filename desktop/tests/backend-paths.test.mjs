import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import backendPaths from "../src/lib/backend-paths.js";

const { isAgentRoot, resolveProjectRoot, seedAgentRoot } = backendPaths;

function makeAgent(dir) {
  fs.mkdirSync(path.join(dir, "app"), { recursive: true });
  fs.mkdirSync(path.join(dir, "web"), { recursive: true });
  fs.writeFileSync(path.join(dir, "app", "main.py"), "");
  fs.writeFileSync(path.join(dir, "web", "index.html"), "");
  return dir;
}

test("isAgentRoot needs both app/main.py and web/index.html", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "par-root-"));
  assert.equal(isAgentRoot(tmp), false);
  makeAgent(tmp);
  assert.equal(isAgentRoot(tmp), true);
  assert.equal(isAgentRoot(null), false);
});

test("resolveProjectRoot prefers PAR_PROJECT_DIR, then dev root when unpackaged", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "par-roots-"));
  const dev = makeAgent(path.join(base, "dev"));
  const configured = makeAgent(path.join(base, "configured"));
  assert.equal(resolveProjectRoot({ isPackaged: false, devRoot: dev, env: { PAR_PROJECT_DIR: configured } }), configured);
  assert.equal(resolveProjectRoot({ isPackaged: false, devRoot: dev, env: {} }), dev);
  assert.equal(resolveProjectRoot({ isPackaged: false, devRoot: dev, env: { PAR_PROJECT_DIR: path.join(base, "nope") } }), dev);
});

test("packaged builds seed the bundled agent into userData once", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "par-pack-"));
  const resources = path.join(base, "resources");
  const bundled = makeAgent(path.join(resources, "agent"));
  fs.mkdirSync(path.join(bundled, "app", "__pycache__"), { recursive: true });
  fs.writeFileSync(path.join(bundled, "app", "__pycache__", "x.pyc"), "");
  fs.writeFileSync(path.join(bundled, "requirements.txt"), "fastapi\n");
  const userData = path.join(base, "userData");

  const resolved = resolveProjectRoot({ isPackaged: true, resourcesPath: resources, devRoot: "/dev", env: {}, userDataDir: userData });
  assert.equal(resolved, path.join(userData, "agent"));
  assert.equal(isAgentRoot(resolved), true);
  assert.equal(fs.existsSync(path.join(resolved, "app", "__pycache__")), false);
  assert.equal(fs.readFileSync(path.join(resolved, "requirements.txt"), "utf8"), "fastapi\n");

  // A second launch keeps the user's writable copy.
  fs.writeFileSync(path.join(resolved, "marker.txt"), "keep");
  assert.equal(seedAgentRoot(bundled, resolved), resolved);
  assert.equal(fs.readFileSync(path.join(resolved, "marker.txt"), "utf8"), "keep");
});
