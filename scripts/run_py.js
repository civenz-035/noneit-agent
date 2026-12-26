"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const root = path.resolve(__dirname, "..");

function venvPython(base) {
  if (!base) return null;
  if (fs.existsSync(base) && fs.statSync(base).isFile()) return base;
  const candidates =
    process.platform === "win32"
      ? [path.join(base, "Scripts", "python.exe"), path.join(base, "python.exe")]
      : [path.join(base, "bin", "python"), path.join(base, "python")];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) return candidate;
  }
  return null;
}

function candidates() {
  const list = [];
  for (const value of [process.env.PAR_PYTHON, process.env.PYTHON]) {
    if (!value) continue;
    const resolved = venvPython(value) || (fs.existsSync(value) ? value : null);
    if (resolved) list.push({ cmd: resolved, prefix: [] });
  }
  const projectVenv = process.env.PAR_VENV
    ? path.resolve(root, process.env.PAR_VENV)
    : path.join(root, ".venv");
  const local = venvPython(projectVenv);
  if (local) list.push({ cmd: local, prefix: [] });
  if (process.platform === "win32") {
    list.push({ cmd: "py", prefix: ["-3"] }, { cmd: "python", prefix: [] });
  } else {
    list.push({ cmd: "python3", prefix: [] }, { cmd: "python", prefix: [] });
  }
  return list;
}

function main() {
  const args = process.argv.slice(2);
  let lastError = null;
  for (const { cmd, prefix } of candidates()) {
    const result = spawnSync(cmd, [...prefix, ...args], { cwd: process.cwd(), stdio: "inherit" });
    if (result.error && result.error.code === "ENOENT") {
      lastError = result.error;
      continue;
    }
    if (result.error) {
      console.error(`run_py: ${result.error.message}`);
      process.exit(1);
    }
    process.exit(typeof result.status === "number" ? result.status : 1);
  }
  console.error(`run_py: no Python interpreter found${lastError ? ` (${lastError.message})` : ""}`);
  console.error("Set PAR_PYTHON to a Python executable or create .venv in the project root.");
  process.exit(1);
}

main();
