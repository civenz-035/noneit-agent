"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { EventEmitter } = require("node:events");
const { spawn, spawnSync } = require("node:child_process");
const { buildBackendEnv, readEnvFile } = require("./env-file");
const { findFreePort } = require("./ports");
const { pythonCandidates } = require("./backend-paths");

const HOST = "127.0.0.1";
const HEALTH_PATH = "/api/health";
const IMPORT_PROBE = "import uvicorn, fastapi, httpx, yaml";

function probePython(candidate, { cwd, env, spawnSyncImpl = spawnSync } = {}) {
  try {
    const res = spawnSyncImpl(candidate.command, [...candidate.args, "-c", IMPORT_PROBE], {
      cwd,
      env,
      timeout: 15000,
      windowsHide: true,
      encoding: "utf8",
    });
    return res.status === 0;
  } catch {
    return false;
  }
}

/** First interpreter that can import the backend dependencies. */
function resolveBackendPython(opts) {
  const { root, platform = process.platform, env = {}, probe = probePython } = opts;
  for (const candidate of pythonCandidates({ root, platform, env })) {
    if (candidate.command.includes(path.sep) && !fs.existsSync(candidate.command)) continue;
    if (probe(candidate, opts)) return { ...candidate, checked: true };
  }
  return null;
}

function redactLogLine(line) {
  return String(line).replace(/((?:TOKEN|KEY|SECRET|PASSWORD)[A-Z0-9_]*\s*[=:]\s*)\S+/gi, "$1***");
}

class BackendSupervisor extends EventEmitter {
  constructor({
    root,
    userDataDir,
    env = process.env,
    platform = process.platform,
    spawnImpl = spawn,
    fetchImpl = (...args) => fetch(...args),
    probe = probePython,
    findPort = findFreePort,
    startPort,
    readyTimeoutMs = 60000,
    log = () => {},
  }) {
    super();
    this.root = root;
    this.userDataDir = userDataDir;
    this.env = env;
    this.platform = platform;
    this.spawnImpl = spawnImpl;
    this.fetchImpl = fetchImpl;
    this.probe = probe;
    this.findPort = findPort;
    this.startPort = startPort;
    this.readyTimeoutMs = readyTimeoutMs;
    this.log = log;
    this.child = null;
    this.port = null;
    this.state = "stopped";
    this.error = null;
    this.phase = null;
    this.logTail = [];
    this.logFile = path.join(userDataDir, "logs", "backend.log");
    this._stopping = false;
    this._startPromise = null;
  }

  get url() {
    return this.port ? `http://${HOST}:${this.port}` : null;
  }

  getStatus() {
    return {
      state: this.state,
      phase: this.phase,
      port: this.port,
      url: this.url,
      error: this.error,
      pid: this.child ? this.child.pid : null,
      logFile: this.logFile,
      projectRoot: this.root,
    };
  }

  _setState(state, extra = {}) {
    this.state = state;
    Object.assign(this, extra);
    this.emit("status", this.getStatus());
  }

  _appendLog(chunk) {
    const text = String(chunk || "");
    if (!text) return;
    for (const raw of text.split(/\r?\n/)) {
      if (!raw.trim()) continue;
      const line = redactLogLine(raw);
      this.logTail.push(line);
    }
    if (this.logTail.length > 200) this.logTail = this.logTail.slice(-200);
    try {
      fs.mkdirSync(path.dirname(this.logFile), { recursive: true });
      fs.appendFileSync(this.logFile, text);
    } catch {
      /* logging must never crash the app */
    }
  }

  _startPortFromEnv(fileEnv) {
    if (Number.isInteger(this.startPort) && this.startPort > 0) return this.startPort;
    const parsed = parseInt(fileEnv.APP_PORT || this.env.APP_PORT || "8000", 10);
    return Number.isInteger(parsed) && parsed > 0 && parsed < 65536 ? parsed : 8000;
  }

  async start() {
    if (this._startPromise) return this._startPromise;
    this._startPromise = this._start().finally(() => {
      this._startPromise = null;
    });
    return this._startPromise;
  }

  async _start() {
    if (this.child && this.state === "ready") return this.getStatus();
    this._stopping = false;
    this.error = null;
    this._setState("starting", { phase: "python" });

    if (!fs.existsSync(path.join(this.root, "app", "main.py"))) {
      return this._fail({
        code: "NO_PROJECT",
        message: "ไม่พบโฟลเดอร์โปรเจกต์ของ NoneIT Agent (ต้องมี app/main.py)",
      });
    }

    const fileEnv = readEnvFile(path.join(this.root, ".env"));
    const baseEnv = buildBackendEnv({ fileEnv, processEnv: this.env, port: 0 });
    const python = resolveBackendPython({
      root: this.root,
      platform: this.platform,
      env: baseEnv,
      probe: this.probe,
      cwd: this.root,
      env: baseEnv,
    });
    if (!python) {
      return this._fail({
        code: "NO_PYTHON",
        message:
          "ยังไม่พบ Python ที่ติดตั้ง dependencies ของโปรเจกต์ (uvicorn, fastapi) — รัน install.bat หรือ install.sh ในโฟลเดอร์โปรเจกต์ก่อน แล้วกดลองอีกครั้ง",
      });
    }

    this._setState("starting", { phase: "port" });
    let port;
    try {
      port = await this.findPort(this._startPortFromEnv(fileEnv), { host: HOST });
    } catch (err) {
      return this._fail({ code: "NO_PORT", message: err.message });
    }
    if (this._stopping) return this.getStatus();

    const env = buildBackendEnv({ fileEnv, processEnv: this.env, port });
    const args = [...python.args, "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", String(port)];
    this._setState("starting", { phase: "boot", port });

    let exited = null;
    const child = this.spawnImpl(python.command, args, {
      cwd: this.root,
      env,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      detached: this.platform !== "win32",
    });
    this.child = child;
    if (child.stdout) child.stdout.on("data", (d) => this._appendLog(d));
    if (child.stderr) child.stderr.on("data", (d) => this._appendLog(d));
    child.once("error", (err) => {
      exited = { code: "SPAWN", message: `เริ่มเซิร์ฟเวอร์ไม่สำเร็จ: ${err.message}` };
    });
    child.once("exit", (code, signal) => {
      if (this.child === child) this.child = null;
      if (!this._stopping) {
        exited = exited || {
          code: "EXIT",
          message: `เซิร์ฟเวอร์หยุดทำงาน (code ${code ?? "-"}${signal ? `, ${signal}` : ""})`,
        };
        this._fail({ ...exited, detail: this.logTail.slice(-12).join("\n") });
      }
    });

    const deadline = Date.now() + this.readyTimeoutMs;
    while (Date.now() < deadline) {
      if (this._stopping) return this.getStatus();
      if (exited) return this._fail({ ...exited, detail: this.logTail.slice(-12).join("\n") });
      if (await this._healthy(port)) {
        this._setState("ready", { phase: "ready", port, error: null });
        return this.getStatus();
      }
      await new Promise((r) => setTimeout(r, 250));
    }
    const timeout = { code: "TIMEOUT", message: "เซิร์ฟเวอร์ไม่ตอบสนองภายในเวลาที่กำหนด", detail: this.logTail.slice(-12).join("\n") };
    await this.stop();
    return this._fail(timeout);
  }

  async _healthy(port) {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 1500);
      const res = await this.fetchImpl(`http://${HOST}:${port}${HEALTH_PATH}`, { signal: controller.signal });
      clearTimeout(timer);
      return Boolean(res && res.ok);
    } catch {
      return false;
    }
  }

  _fail(info) {
    this.error = { code: info.code || "ERROR", message: info.message || "เกิดข้อผิดพลาด", detail: info.detail || "" };
    this._setState("error", { error: this.error });
    return this.getStatus();
  }

  async stop() {
    this._stopping = true;
    const child = this.child;
    this.child = null;
    if (child && child.exitCode === null) {
      await new Promise((resolve) => {
        let done = false;
        const finish = () => {
          if (done) return;
          done = true;
          resolve();
        };
        child.once("exit", finish);
        try {
          if (this.platform === "win32") {
            spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true });
          } else {
            try {
              process.kill(-child.pid, "SIGTERM");
            } catch {
              child.kill("SIGTERM");
            }
            setTimeout(() => {
              try {
                process.kill(-child.pid, "SIGKILL");
              } catch {
                /* already gone */
              }
              finish();
            }, 4000).unref();
          }
        } catch {
          finish();
        }
        setTimeout(finish, 5000).unref();
      });
    }
    if (this.state !== "error") this._setState("stopped", { phase: null });
    else this.emit("status", this.getStatus());
  }

  async restart() {
    await this.stop();
    this._stopping = false;
    return this.start();
  }
}

module.exports = { BackendSupervisor, resolveBackendPython, probePython, redactLogLine, pythonCandidates, HOST, HEALTH_PATH };
