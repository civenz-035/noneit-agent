"use strict";

const fs = require("node:fs");

/** Parse a .env file the same way start.sh/run.ps1 export it: KEY=VALUE, last wins. */
function parseEnvText(text) {
  const out = {};
  for (const rawLine of String(text || "").split(/\r?\n/)) {
    let line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    if (line.startsWith("export ")) line = line.slice(7).trim();
    const eq = line.indexOf("=");
    if (eq <= 0) continue;
    const key = line.slice(0, eq).trim();
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) continue;
    let value = line.slice(eq + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"') && value.length >= 2) ||
      (value.startsWith("'") && value.endsWith("'") && value.length >= 2)
    ) {
      value = value.slice(1, -1);
    } else {
      const hash = value.indexOf(" #");
      if (hash >= 0) value = value.slice(0, hash).trim();
    }
    out[key] = value;
  }
  return out;
}

function readEnvFile(filePath) {
  try {
    return parseEnvText(fs.readFileSync(filePath, "utf8"));
  } catch {
    return {};
  }
}

/**
 * Process environment wins over .env, matching `set -a && source .env` after the
 * shell already had its own variables, and the desktop adds a few defaults.
 */
function buildBackendEnv({ fileEnv = {}, processEnv = {}, port, host = "127.0.0.1" }) {
  const merged = { ...fileEnv, ...processEnv };
  merged.APP_ENV = processEnv.APP_ENV || fileEnv.APP_ENV || "development";
  merged.APP_HOST = host;
  merged.APP_PORT = String(port);
  merged.PYTHONUNBUFFERED = "1";
  merged.PYTHONIOENCODING = "utf-8";
  return merged;
}

module.exports = { parseEnvText, readEnvFile, buildBackendEnv };
