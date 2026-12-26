import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import backendLib from "../src/lib/backend.js";

const { BackendSupervisor, resolveBackendPython, redactLogLine } = backendLib;

function tempProject() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "par-backend-"));
  fs.mkdirSync(path.join(root, "app"));
  fs.mkdirSync(path.join(root, "web"));
  fs.writeFileSync(path.join(root, "app", "main.py"), "");
  fs.writeFileSync(path.join(root, "web", "index.html"), "");
  return root;
}

function fakeChild(pid = 424242) {
  const child = new EventEmitter();
  child.pid = pid;
  child.stdout = new PassThrough();
  child.stderr = new PassThrough();
  child.exitCode = null;
  child.kill = () => {
    if (child.exitCode !== null) return;
    child.exitCode = 0;
    child.emit("exit", 0, null);
  };
  return child;
}

function makeSupervisor(root, overrides = {}) {
  const children = [];
  const statuses = [];
  const supervisor = new BackendSupervisor({
    root,
    userDataDir: path.join(root, "user"),
    env: {},
    platform: "linux",
    probe: () => true,
    findPort: async () => 8137,
    fetchImpl: async () => ({ ok: true }),
    spawnImpl: (command, args, options) => {
      const child = fakeChild();
      children.push({ child, command, args, options });
      return child;
    },
    ...overrides,
  });
  supervisor.on("status", (s) => statuses.push(s));
  return { supervisor, children, statuses };
}

test("pythonCandidates tries the project venv first, then platform fallbacks", () => {
  const linux = backendLib.pythonCandidates({ root: "/proj", platform: "linux", env: {} }).map((c) => c.command);
  assert.equal(linux[0], path.join("/proj", ".venv", "bin", "python"));
  assert.ok(linux.includes("python3"));

  const win = backendLib.pythonCandidates({ root: "C:\\proj", platform: "win32", env: {} });
  assert.equal(win[0].command, path.join("C:\\proj", ".venv", "Scripts", "python.exe"));
  assert.ok(win.some((c) => c.command === "py" && c.args.join(" ") === "-3"));

  const withEnv = backendLib.pythonCandidates({ root: "/proj", platform: "linux", env: { PAR_PYTHON: "/custom/python" } });
  assert.equal(withEnv[0].command, "/custom/python");
});

test("resolveBackendPython returns the first interpreter that imports the backend deps", () => {
  const root = tempProject();
  const venv = path.join(root, ".venv", "bin", "python");
  fs.mkdirSync(path.dirname(venv), { recursive: true });
  fs.writeFileSync(venv, "");
  const tried = [];
  const found = resolveBackendPython({
    root,
    platform: "linux",
    env: {},
    probe: (candidate) => {
      tried.push(candidate.command);
      return candidate.command === "python3";
    },
  });
  assert.equal(found.command, "python3");
  assert.deepEqual(tried, [venv, "python3"]);
  assert.equal(resolveBackendPython({ root, platform: "linux", env: {}, probe: () => false }), null);
});

test("supervisor walks through phases and reaches ready", async () => {
  const root = tempProject();
  const { supervisor, children, statuses } = makeSupervisor(root);
  const status = await supervisor.start();
  assert.equal(status.state, "ready");
  assert.equal(status.url, "http://127.0.0.1:8137");
  assert.deepEqual(statuses.map((s) => s.phase).filter(Boolean), ["python", "port", "boot", "ready"]);
  assert.equal(children.length, 1);
  assert.deepEqual(children[0].args.slice(-7), ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8137"]);
  assert.equal(children[0].options.env.APP_HOST, "127.0.0.1");
  assert.equal(children[0].options.env.APP_PORT, "8137");
  assert.equal(children[0].options.cwd, root);

  await supervisor.stop();
  assert.equal(supervisor.state, "stopped");
  assert.equal(supervisor.child, null);
});

test("supervisor reports a missing project", async () => {
  const missing = path.join(os.tmpdir(), "definitely-missing-project-xyz");
  const { supervisor } = makeSupervisor(missing);
  const status = await supervisor.start();
  assert.equal(status.state, "error");
  assert.equal(status.error.code, "NO_PROJECT");
});

test("supervisor reports missing python with the install hint", async () => {
  const root = tempProject();
  const { supervisor } = makeSupervisor(root, { probe: () => false });
  const status = await supervisor.start();
  assert.equal(status.state, "error");
  assert.equal(status.error.code, "NO_PYTHON");
  assert.match(status.error.message, /install\.bat/);
});

test("an early backend exit surfaces as an error with the log tail", async () => {
  const root = tempProject();
  const { supervisor } = makeSupervisor(root, {
    fetchImpl: async () => ({ ok: false }),
    readyTimeoutMs: 3000,
  });
  const promise = supervisor.start();
  await new Promise((r) => setTimeout(r, 30));
  const child = supervisor.child;
  child.stderr.write("Traceback: boom\n");
  child.exitCode = 1;
  child.emit("exit", 1, null);
  const status = await promise;
  assert.equal(status.state, "error");
  assert.equal(status.error.code, "EXIT");
  assert.match(status.error.detail, /Traceback: boom/);
});

test("a parsed .env supplies variables but the desktop forces loopback binding", async () => {
  const root = tempProject();
  fs.writeFileSync(path.join(root, ".env"), "MODEL_NAME=from-file\nAPP_HOST=0.0.0.0\nAPP_PORT=9000\n");
  const requestedPorts = [];
  const { supervisor, children } = makeSupervisor(root, {
    findPort: async (startPort) => {
      requestedPorts.push(startPort);
      return startPort;
    },
  });
  const status = await supervisor.start();
  assert.equal(status.state, "ready");
  assert.equal(status.port, 9000);
  assert.deepEqual(requestedPorts, [9000]);
  assert.equal(children[0].options.env.MODEL_NAME, "from-file");
  assert.equal(children[0].options.env.APP_HOST, "127.0.0.1");
});

test("log lines redact token-like assignments", () => {
  assert.equal(redactLogLine("PAR_API_TOKEN=abc123"), "PAR_API_TOKEN=***");
  assert.equal(redactLogLine("model_api_key: secret"), "model_api_key: ***");
  assert.equal(redactLogLine("GET /api/health 200"), "GET /api/health 200");
});
