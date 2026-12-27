#!/usr/bin/env node
"use strict";

/**
 * Single-source-of-truth version sync for the monorepo.
 * Root `VERSION` (MAJOR.MINOR.PATCH) drives every manifest:
 *   package.json (root, desktop, mobile, tools/ui-comments),
 *   mobile/app.json (expo.version), pyproject.toml [project] version,
 *   and par/__init__.py __version__.
 * Pure Node built-ins (fs, path). Flags: --check | --sync | --bump <patch|minor|major|x.y.z>
 */

const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const VERSION_FILE = path.join(ROOT, "VERSION");
const SEMVER = /^\d+\.\d+\.\d+$/;

function readVersionFile() {
  const raw = fs.readFileSync(VERSION_FILE, "utf8").trim();
  if (!SEMVER.test(raw)) {
    throw new Error(`VERSION does not contain a valid MAJOR.MINOR.PATCH version: ${JSON.stringify(raw)}`);
  }
  return raw;
}

// Each target: exists() decides if it applies; read() returns the current version (or null); write(v) updates it.
const targets = [
  {
    name: "package.json",
    file: "package.json",
    read: (abs) => JSON.parse(fs.readFileSync(abs, "utf8")).version || null,
    write: (abs, v) => updateJsonVersion(abs, v),
  },
  {
    name: "desktop/package.json",
    file: "desktop/package.json",
    read: (abs) => JSON.parse(fs.readFileSync(abs, "utf8")).version || null,
    write: (abs, v) => updateJsonVersion(abs, v),
  },
  {
    name: "mobile/package.json",
    file: "mobile/package.json",
    read: (abs) => JSON.parse(fs.readFileSync(abs, "utf8")).version || null,
    write: (abs, v) => updateJsonVersion(abs, v),
  },
  {
    name: "tools/ui-comments/package.json",
    file: "tools/ui-comments/package.json",
    read: (abs) => JSON.parse(fs.readFileSync(abs, "utf8")).version || null,
    write: (abs, v) => updateJsonVersion(abs, v),
  },
  {
    name: "mobile/app.json (expo.version)",
    file: "mobile/app.json",
    read: (abs) => {
      const json = JSON.parse(fs.readFileSync(abs, "utf8"));
      return (json.expo && json.expo.version) || null;
    },
    write: (abs, v) => updateJsonVersion(abs, v, ["expo", "version"]),
  },
  {
    name: "pyproject.toml ([project] version)",
    file: "pyproject.toml",
    exists: (abs) => fs.existsSync(abs) && /^\[project\]/m.test(fs.readFileSync(abs, "utf8")),
    read: (abs) => {
      const m = fs.readFileSync(abs, "utf8").match(/^\[project\][\s\S]*?^version\s*=\s*"([^"]+)"/m);
      return m ? m[1] : null;
    },
    write: (abs, v) => {
      const text = fs.readFileSync(abs, "utf8");
      const next = text.replace(/^(\[project\][\s\S]*?^version\s*=\s*)"[^"]*"/m, `$1"${v}"`);
      if (next === text) throw new Error("pyproject.toml: could not update version");
      fs.writeFileSync(abs, next);
    },
  },
  {
    name: "par/__init__.py (__version__)",
    file: "par/__init__.py",
    exists: (abs) => fs.existsSync(abs) && /__version__\s*=\s*"[\d.]+"/.test(fs.readFileSync(abs, "utf8")),
    read: (abs) => {
      const m = fs.readFileSync(abs, "utf8").match(/__version__\s*=\s*"([^"]+)"/);
      return m ? m[1] : null;
    },
    write: (abs, v) => {
      const text = fs.readFileSync(abs, "utf8");
      const next = text.replace(/(__version__\s*=\s*)"[^"]*"/, `$1"${v}"`);
      if (next === text) throw new Error("par/__init__.py: could not update __version__");
      fs.writeFileSync(abs, next);
    },
  },
];

function updateJsonVersion(abs, version, keyPath = ["version"]) {
  const text = fs.readFileSync(abs, "utf8");
  const m = text.match(/(\n\s*"[^"]+"\s*:\s*)/); // detect indentation style
  const indent = m && m[1].includes("  ") ? 2 : 4;
  const json = JSON.parse(text);
  let node = json;
  for (const key of keyPath.slice(0, -1)) {
    if (!node[key]) node[key] = {};
    node = node[key];
  }
  node[keyPath[keyPath.length - 1]] = version;
  const eol = text.endsWith("\n") ? "\n" : "";
  fs.writeFileSync(abs, JSON.stringify(json, null, indent) + eol);
}

function activeTargets() {
  return targets
    .map((t) => ({ ...t, abs: path.join(ROOT, t.file) }))
    .filter((t) => (t.exists ? t.exists(t.abs) : fs.existsSync(t.abs)));
}

function check() {
  const version = readVersionFile();
  let ok = true;
  console.log(`VERSION = ${version}`);
  for (const t of activeTargets()) {
    let current;
    try {
      current = t.read(t.abs);
    } catch (err) {
      current = `unreadable: ${err.message}`;
    }
    const match = current === version;
    ok = ok && match;
    console.log(`  ${match ? "OK " : "DRIFT"}  ${t.name}: ${current}`);
  }
  if (!ok) {
    console.error("Version drift detected. Run `npm run version:sync` to fix.");
    process.exitCode = 1;
  } else {
    console.log("All targets match VERSION.");
  }
}

function sync() {
  const version = readVersionFile();
  for (const t of activeTargets()) {
    const current = t.read(t.abs);
    if (current !== version) {
      t.write(t.abs, version);
      console.log(`synced ${t.name}: ${current} -> ${version}`);
    } else {
      console.log(`ok     ${t.name} already ${version}`);
    }
  }
}

function bump(arg) {
  if (!arg) {
    console.error("Usage: node scripts/version_sync.js --bump <patch|minor|major|x.y.z>");
    process.exitCode = 1;
    return;
  }
  const oldVersion = readVersionFile();
  let next;
  if (SEMVER.test(arg)) {
    next = arg;
  } else {
    const [maj, min, pat] = oldVersion.split(".").map(Number);
    if (arg === "patch") next = `${maj}.${min}.${pat + 1}`;
    else if (arg === "minor") next = `${maj}.${min + 1}.0`;
    else if (arg === "major") next = `${maj + 1}.0.0`;
    else {
      console.error(`Invalid bump level: ${JSON.stringify(arg)} (use patch|minor|major|x.y.z)`);
      process.exitCode = 1;
      return;
    }
  }
  if (!SEMVER.test(next)) {
    console.error(`Invalid SemVer: ${next}`);
    process.exitCode = 1;
    return;
  }
  fs.writeFileSync(VERSION_FILE, `${next}\n`);
  console.log(`bumped ${oldVersion} -> ${next}`);
  sync();
}

function main() {
  const [flag, arg] = process.argv.slice(2);
  if (flag === "--check") check();
  else if (flag === "--sync") sync();
  else if (flag === "--bump") bump(arg);
  else {
    console.error("Usage: node scripts/version_sync.js --check|--sync|--bump <patch|minor|major|x.y.z>");
    process.exitCode = 1;
  }
}

main();
