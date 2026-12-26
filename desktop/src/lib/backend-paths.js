"use strict";

const fs = require("node:fs");
const path = require("node:path");

function isAgentRoot(dir) {
  if (!dir) return false;
  try {
    return fs.existsSync(path.join(dir, "app", "main.py")) && fs.existsSync(path.join(dir, "web", "index.html"));
  } catch {
    return false;
  }
}

function venvPython(root, platform) {
  return platform === "win32"
    ? path.join(root, ".venv", "Scripts", "python.exe")
    : path.join(root, ".venv", "bin", "python");
}

/**
 * Python interpreters to try for the agent backend, most specific first.
 * `root` is the agent project folder (contains app/main.py).
 */
function pythonCandidates({ root, platform = process.platform, env = process.env }) {
  const list = [];
  const push = (command, args = []) => {
    if (command && !list.some((c) => c.command === command && c.args.join(" ") === args.join(" "))) {
      list.push({ command, args });
    }
  };
  if (env.PAR_PYTHON) push(env.PAR_PYTHON, []);
  push(venvPython(root, platform), []);
  if (platform === "win32") {
    const py = path.join(root, "venv", "Scripts", "python.exe");
    push(py, []);
    push("py", ["-3"]);
    push("python", []);
    push("python3", []);
  } else {
    push(path.join(root, "venv", "bin", "python"), []);
    push("python3", []);
    push("python", []);
  }
  return list;
}

/** `PAR_PROJECT_DIR` from .env or environment lets a packaged app point at an existing checkout. */
function resolveProjectRoot({ isPackaged, resourcesPath, devRoot, env = process.env, fileEnv = {}, userDataDir }) {
  const configured = (env.PAR_PROJECT_DIR || fileEnv.PAR_PROJECT_DIR || "").trim();
  if (configured && isAgentRoot(configured)) return configured;
  if (!isPackaged && isAgentRoot(devRoot)) return devRoot;
  if (isPackaged) {
    const bundled = path.join(resourcesPath, "agent");
    if (isAgentRoot(bundled) && !userDataDir) return bundled;
    if (isAgentRoot(bundled)) return seedAgentRoot(bundled, path.join(userDataDir, "agent"));
  }
  return devRoot;
}

const SEED_ENTRIES = ["app", "web", "skills", "requirements.txt", "requirements-dev.txt"];

/** Packaged builds cannot write inside resources, so copy the agent once to userData. */
function seedAgentRoot(bundled, target) {
  if (!isAgentRoot(target)) {
    fs.mkdirSync(target, { recursive: true });
    for (const entry of SEED_ENTRIES) {
      const from = path.join(bundled, entry);
      if (!fs.existsSync(from)) continue;
      fs.cpSync(from, path.join(target, entry), {
        recursive: true,
        filter: (src) => !/[\\/](__pycache__|\.pytest_cache)([\\/]|$)/.test(src) && !/\.(db|db-wal|db-shm)$/.test(src),
      });
    }
  }
  return target;
}

module.exports = { isAgentRoot, pythonCandidates, resolveProjectRoot, seedAgentRoot, venvPython };
