// Live smoke check for the desktop shell.
//
// Launch the app with remote debugging, then run this script:
//   electron . --remote-debugging-port=9333
//   node scripts/smoke.mjs --cdp 9333 --out /tmp/par-shots
//
// It asserts that the status bar and ⌘K palette are mounted, filters work,
// a command executes, the page does not scroll horizontally, no console errors
// appear, and saves screenshots for a visual check.
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const args = {};
for (let i = 2; i < process.argv.length; i += 1) {
  const raw = process.argv[i];
  if (!raw.startsWith("--")) continue;
  const eq = raw.indexOf("=");
  if (eq > 0) {
    args[raw.slice(2, eq)] = raw.slice(eq + 1);
  } else {
    const next = process.argv[i + 1];
    if (next && !next.startsWith("--")) {
      args[raw.slice(2)] = next;
      i += 1;
    } else {
      args[raw.slice(2)] = "true";
    }
  }
}
const cdpPort = Number(args.cdp || 9333);
const outDir = args.out || "/tmp/par-shots";
const prefix = args.prefix || "desktop";

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function findPageTarget() {
  for (let i = 0; i < 40; i += 1) {
    try {
      const res = await fetch(`http://127.0.0.1:${cdpPort}/json/list`);
      const targets = await res.json();
      const page = targets.find((t) => t.type === "page" && /\/ui\//.test(t.url));
      if (page) return page;
    } catch {
      /* not up yet */
    }
    await sleep(500);
  }
  throw new Error("no /ui/ page target found on CDP port");
}

function connect(url) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    ws.addEventListener("open", () => resolve(ws));
    ws.addEventListener("error", (e) => reject(new Error(`CDP connect failed: ${e.message || "error"}`)));
  });
}

function makeClient(ws) {
  let nextId = 1;
  const pending = new Map();
  const events = [];
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
      else resolve(msg.result);
    } else if (msg.method) {
      events.push(msg);
    }
  });
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = nextId++;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });
  const evaluate = async (expression) => {
    const res = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (res.exceptionDetails) throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
    return res.result.value;
  };
  return { send, evaluate, events };
}

async function screenshot(client, file) {
  const res = await client.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  writeFileSync(file, Buffer.from(res.data, "base64"));
}

const target = await findPageTarget();
const ws = await connect(target.webSocketDebuggerUrl);
const client = makeClient(ws);
await client.send("Runtime.enable");
await client.send("Log.enable");
await client.send("Page.enable");

const results = [];
function check(name, condition, detail = "") {
  results.push({ name, pass: Boolean(condition), detail });
  console.log(`${condition ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
}

const chrome = `(() => {
  const host = document.getElementById("par-desktop-root");
  const shadow = host && host.shadowRoot;
  return shadow;
})()`;

// Wait for the chrome + status to settle.
for (let i = 0; i < 30; i += 1) {
  const state = await client.evaluate(`(() => {
    const s = ${chrome};
    if (!s) return null;
    return { state: s.querySelector(".pw-dot")?.dataset.state, text: s.querySelector(".pw-status-text")?.textContent };
  })()`);
  if (state && state.state === "ready") break;
  await sleep(500);
}

const initial = await client.evaluate(`(() => {
  const s = ${chrome};
  const bar = s.querySelector(".pw-statusbar");
  const rect = bar.getBoundingClientRect();
  const main = document.querySelector(".main");
  const mainRect = main ? main.getBoundingClientRect() : null;
  return {
    host: Boolean(s),
    theme: s.querySelector(".pw-root").dataset.theme,
    dot: s.querySelector(".pw-dot").dataset.state,
    status: s.querySelector(".pw-status-text").textContent,
    port: s.querySelector(".pw-port").textContent,
    workspace: s.querySelector(".pw-ws-name").textContent,
    barTop: rect.top, barBottom: rect.bottom, barHeight: rect.height,
    innerHeight: window.innerHeight, innerWidth: window.innerWidth,
    mainBottom: mainRect ? mainRect.bottom : null,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    parDesktop: typeof window.parDesktop,
    desktopKeys: window.parDesktop ? Object.keys(window.parDesktop).sort() : [],
    title: document.title,
  };
})()`);

check("desktop chrome mounted in shadow root", initial.host === true);
check("status bar reports ready", initial.dot === "ready" && initial.status === "พร้อม", `${initial.dot} / ${initial.status}`);
check("status bar shows backend port", /\d+/.test(initial.port), initial.port);
check("status bar shows workspace folder", Boolean(initial.workspace) && initial.workspace !== "โฟลเดอร์ทำงาน", initial.workspace);
check("status bar sits at the bottom edge", Math.abs(initial.barBottom - initial.innerHeight) <= 1 && Math.abs(initial.barHeight - 30) <= 0.5, `${initial.barTop}-${initial.barBottom} of ${initial.innerHeight}`);
check("main column ends above the status bar", initial.mainBottom !== null && initial.mainBottom <= initial.barTop + 0.5, `${initial.mainBottom} <= ${initial.barTop}`);
check("no horizontal overflow (desktop)", initial.scrollWidth <= initial.innerWidth && initial.bodyScrollWidth <= initial.innerWidth, `${initial.scrollWidth}/${initial.innerWidth}`);
check("bridge exposed as window.parDesktop", initial.parDesktop === "object", initial.desktopKeys.join(","));

mkdirSync(outDir, { recursive: true });
await screenshot(client, path.join(outDir, `${prefix}-1280.png`));

// Open palette with the keyboard shortcut.
await client.evaluate(`window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true, cancelable: true }))`);
await sleep(400);
const paletteOpen = await client.evaluate(`(() => {
  const s = ${chrome};
  const b = s.querySelector(".pw-backdrop");
  const input = s.querySelector(".pw-input");
  const rows = s.querySelectorAll(".pw-item").length;
  const rect = s.querySelector(".pw-palette").getBoundingClientRect();
  return { open: !b.hidden, rows, focused: document.activeElement === input || s.activeElement === input, width: rect.width, innerWidth: window.innerWidth, active: input.getAttribute("aria-activedescendant"), label: s.querySelector(".pw-group-label")?.textContent };
})()`);
check("Ctrl+K opens the command palette", paletteOpen.open === true, `${paletteOpen.rows} rows`);
check("palette lists commands grouped", paletteOpen.rows >= 8 && Boolean(paletteOpen.label), `${paletteOpen.label} (${paletteOpen.rows})`);
check("palette is keyboard focused with an active option", paletteOpen.focused && Boolean(paletteOpen.active));
check("palette fits the window width", paletteOpen.width <= paletteOpen.innerWidth);
await screenshot(client, path.join(outDir, `${prefix}-palette.png`));

// Type a Thai query and check filtering.
const filtered = await client.evaluate(`(() => {
  const s = ${chrome};
  const input = s.querySelector(".pw-input");
  input.value = "รีสตาร์ต";
  input.dispatchEvent(new Event("input", { bubbles: true }));
  const items = [...s.querySelectorAll(".pw-item-title")].map((n) => n.textContent);
  return items;
})()`);
check("Thai query filters commands", filtered.length > 0 && filtered.every((t) => /รีสตาร์ต|เซิร์ฟเวอร์/.test(t)), filtered.join(" | "));

// Run a real command: toggle theme, check page + chrome themes, then toggle back.
const beforeTheme = await client.evaluate(`document.documentElement.getAttribute("data-theme") || "dark"`);
await client.evaluate(`(() => {
  const s = ${chrome};
  const input = s.querySelector(".pw-input");
  input.value = "สลับธีม";
  input.dispatchEvent(new Event("input", { bubbles: true }));
})()`);
await sleep(100);
await client.evaluate(`(() => {
  const s = ${chrome};
  const input = s.querySelector(".pw-input");
  input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
})()`);
await sleep(500);
const afterTheme = await client.evaluate(`(() => {
  const s = ${chrome};
  return { page: document.documentElement.getAttribute("data-theme") || "dark", chrome: s.querySelector(".pw-root").dataset.theme, open: !s.querySelector(".pw-backdrop").hidden };
})()`);
check("Enter runs the selected command (theme toggle)", afterTheme.page !== beforeTheme && afterTheme.open === false, `${beforeTheme} → ${afterTheme.page}`);
check("chrome follows the page theme", afterTheme.chrome === afterTheme.page, afterTheme.chrome);
await screenshot(client, path.join(outDir, `${prefix}-light.png`));

// Toggle back to the default theme for a dark-theme screenshot.
await client.evaluate(`document.querySelector("#theme-toggle")?.click()`);
await sleep(400);
await screenshot(client, path.join(outDir, `${prefix}-dark.png`));

// Sessions in the palette.
await client.evaluate(`window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true, cancelable: true }))`);
await sleep(700);
const sessionRows = await client.evaluate(`(() => {
  const s = ${chrome};
  return [...s.querySelectorAll(".pw-group-label")].map((n) => n.textContent);
})()`);
check("palette loads commands and sessions", sessionRows.includes("ทำงาน"), sessionRows.join(","));
await client.evaluate(`window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }))`);
await sleep(200);
const closed = await client.evaluate(`(${chrome}).querySelector(".pw-backdrop").hidden`);
check("Escape closes the palette", closed === true);

// Mobile-width layout pass.
await client.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
await sleep(400);
const mobile = await client.evaluate(`(() => {
  const s = ${chrome};
  const bar = s.querySelector(".pw-statusbar");
  return {
    innerWidth: window.innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    barOverflow: bar.scrollWidth > bar.clientWidth + 1,
    barHeight: bar.getBoundingClientRect().height,
    kbdHiddenPort: getComputedStyle(s.querySelector(".pw-port")).display === "none",
    mainBottom: document.querySelector(".main")?.getBoundingClientRect().bottom,
    barTop: bar.getBoundingClientRect().top,
  };
})()`);
check("no horizontal overflow at 390px", mobile.scrollWidth <= 390 && mobile.bodyScrollWidth <= 390, `${mobile.scrollWidth}/${mobile.innerWidth}`);
check("status bar does not overflow at 390px", mobile.barOverflow === false, `height ${mobile.barHeight}`);
check("status bar compresses at 390px (port hidden)", mobile.kbdHiddenPort === true);
check("main column still ends above the bar at 390px", mobile.mainBottom <= mobile.barTop + 0.5, `${mobile.mainBottom} <= ${mobile.barTop}`);
await client.evaluate(`window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true, cancelable: true }))`);
await sleep(350);
const mobilePalette = await client.evaluate(`(() => {
  const s = ${chrome};
  const rect = s.querySelector(".pw-palette").getBoundingClientRect();
  return { left: rect.left, right: rect.right, width: rect.width, innerWidth: window.innerWidth, rows: s.querySelectorAll(".pw-item").length };
})()`);
check("palette fits at 390px", mobilePalette.left >= 0 && mobilePalette.right <= mobilePalette.innerWidth, `${Math.round(mobilePalette.left)}..${Math.round(mobilePalette.right)} of ${mobilePalette.innerWidth}`);
await screenshot(client, path.join(outDir, `${prefix}-mobile-palette.png`));
await client.evaluate(`window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }))`);
await sleep(250);
await screenshot(client, path.join(outDir, `${prefix}-mobile.png`));
await client.send("Emulation.clearDeviceMetricsOverride");

// Console errors collected during the run.
const errors = client.events.filter(
  (e) => (e.method === "Runtime.exceptionThrown") || (e.method === "Runtime.consoleAPICalled" && e.params.type === "error") || (e.method === "Log.entryAdded" && e.params.entry.level === "error")
);
check("no console errors or exceptions", errors.length === 0, errors.map((e) => e.params?.entry?.text || e.params?.exceptionDetails?.text || "error").slice(0, 3).join(" | "));

const failed = results.filter((r) => !r.pass);
console.log(`\n${results.length - failed.length}/${results.length} checks passed; screenshots in ${outDir}`);
ws.close();
process.exit(failed.length ? 1 : 0);
