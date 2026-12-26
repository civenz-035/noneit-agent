// Static checks for the desktop shell: every source file parses and required
// assets exist. Run with `npm --prefix desktop run check`.
import { execFileSync } from "node:child_process";
import { readdirSync, statSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

const files = walk(path.join(root, "src")).filter((f) => f.endsWith(".js"));
let failed = 0;
for (const file of files) {
  try {
    execFileSync(process.execPath, ["--check", file], { stdio: "pipe" });
  } catch (err) {
    failed += 1;
    console.error(`syntax error: ${path.relative(root, file)}`);
    console.error(String(err.stderr || err.message));
  }
}

const required = [
  "src/main.js",
  "src/preload.js",
  "src/shell/start.html",
  "src/chrome/desktop-chrome.css",
  "assets/icon.png",
  "assets/tray.png",
  "build/icon.ico",
  "build/icon.png",
  "electron-builder.yml",
];
for (const rel of required) {
  if (!existsSync(path.join(root, rel))) {
    failed += 1;
    console.error(`missing required file: ${rel}`);
  }
}

if (failed) {
  console.error(`desktop check failed (${failed})`);
  process.exit(1);
}
console.log(`desktop check passed (${files.length} source files)`);
