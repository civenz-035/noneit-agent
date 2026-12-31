/* Built-in workspace Terminal tab: xterm.js over a WebSocket PTY.
 * Classic script loaded after workspace.js and before app.js, which calls
 * PARTerminal.init() once auth is settled. xterm.js is loaded lazily from a
 * CDN; if that fails the tab falls back to a plain <pre> console with line
 * input so the terminal still works.
 */
(() => {
  const XTERM_VERSION = "5.5.0";
  const FIT_VERSION = "0.10.0";
  const XTERM_CSS = `https://cdn.jsdelivr.net/npm/@xterm/xterm@${XTERM_VERSION}/css/xterm.min.css`;
  const XTERM_JS = `https://cdn.jsdelivr.net/npm/@xterm/xterm@${XTERM_VERSION}/lib/xterm.min.js`;
  const FIT_JS = `https://cdn.jsdelivr.net/npm/@xterm/addon-fit@${FIT_VERSION}/lib/addon-fit.min.js`;
  const PING_MS = 25000;
  const PROFILE_STORAGE_KEY = "noneit.terminalProfile.v1";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const state = {
    ws: null,
    term: null,
    fit: null,
    mode: null, // "xterm" | "fallback"
    ready: false,
    pending: [],
    pingTimer: null,
    resizeObserver: null,
    connecting: false,
    disposed: false,
    profiles: [],
    profile: "default",
    profilesLoading: false,
    profileToken: 0,
    connectedProfile: null,
  };

  function setStatus(text, kind) {
    const el = $("#terminal-status");
    if (!el) return;
    el.textContent = text;
    el.dataset.kind = kind || "";
  }

  function setMeta(shell, cwd) {
    const el = $("#terminal-meta");
    if (!el) return;
    const parts = [shell, cwd].filter(Boolean);
    el.textContent = parts.join(" · ");
    el.title = parts.join(" · ");
  }

  function workspaceTargetKey() {
    const ws =
      window.PARWorkspacePicker?.getWorkspace?.() ||
      window.PARWorkspacePicker?.getEffective?.();
    if (!ws || !ws.root) return "local";
    return `${ws.kind || "local"}:${ws.node || ""}:${ws.root}`;
  }

  function readProfileMap() {
    try {
      const raw = JSON.parse(localStorage.getItem(PROFILE_STORAGE_KEY) || "{}");
      return raw && typeof raw === "object" ? raw : {};
    } catch (_) {
      return {};
    }
  }

  function savedProfile() {
    const id = readProfileMap()[workspaceTargetKey()];
    return typeof id === "string" && id ? id : "default";
  }

  function persistProfile(id) {
    try {
      const map = readProfileMap();
      map[workspaceTargetKey()] = id || "default";
      localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(map));
    } catch (_) {
      /* private mode: keep selection in memory */
    }
  }

  function profileLabel(item) {
    return item.id === "default" ? t("ค่าเริ่มต้นของเชลล์") : item.label || item.id;
  }

  function renderProfileSelect() {
    const select = $("#terminal-profile-select");
    if (!select) return;
    const profiles = state.profiles.length
      ? state.profiles
      : [{ id: "default", label: "Default" }];
    select.replaceChildren();
    for (const item of profiles) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = profileLabel(item);
      select.appendChild(option);
    }
    select.value = state.profile;
    select.disabled = false;
  }

  async function loadProfiles() {
    if (state.profilesLoading) return;
    state.profilesLoading = true;
    const token = ++state.profileToken;
    const sid = window.PARWorkspacePicker?.getSessionId?.() || null;
    const query = sid ? `?session_id=${encodeURIComponent(sid)}` : "";
    try {
      const url = `/api/agent/workspace/terminal/profiles${query}`;
      const res = window.PARWorkspaceHttp?.fetch
        ? await window.PARWorkspaceHttp.fetch(url)
        : await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (token !== state.profileToken) return;
      state.profiles = Array.isArray(data.profiles) && data.profiles.length
        ? data.profiles
        : [{ id: "default", label: "Default" }];
      const ids = state.profiles.map((item) => item.id);
      const wanted = savedProfile();
      if (ids.includes(wanted)) state.profile = wanted;
      else if (ids.includes(data.active)) state.profile = data.active;
      else state.profile = ids[0] || "default";
      if (state.profile !== wanted) persistProfile(state.profile);
      renderProfileSelect();
      const host = $("#terminal-host");
      const visible = host && !host.closest("[hidden]");
      if (visible && state.connectedProfile && state.connectedProfile !== state.profile) {
        state.disposed = false;
        restart();
      }
    } catch (_) {
      if (token !== state.profileToken) return;
      state.profiles = [{ id: "default", label: "Default" }];
      state.profile = "default";
      const select = $("#terminal-profile-select");
      if (select) select.disabled = true;
    } finally {
      if (token === state.profileToken) state.profilesLoading = false;
    }
  }

  function loadCss(href) {
    if (document.querySelector(`link[data-terminal-cdn="${href}"]`)) return;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.dataset.terminalCdn = href;
    document.head.appendChild(link);
  }

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[data-terminal-cdn="${src}"]`);
      if (existing) {
        if (existing.dataset.loaded === "1") resolve();
        else existing.addEventListener("load", () => resolve(), { once: true });
        if (existing.dataset.failed === "1") reject(new Error("cdn failed"));
        return;
      }
      const script = document.createElement("script");
      script.src = src;
      script.async = true;
      script.dataset.terminalCdn = src;
      script.addEventListener("load", () => {
        script.dataset.loaded = "1";
        resolve();
      });
      script.addEventListener("error", () => {
        script.dataset.failed = "1";
        reject(new Error(`failed to load ${src}`));
      });
      document.head.appendChild(script);
    });
  }

  async function ensureXterm() {
    if (window.Terminal && window.FitAddon) return true;
    const savedDefine = window.define;
    try {
      loadCss(XTERM_CSS);
      if (savedDefine && savedDefine.amd) window.define = undefined;
      if (!window.Terminal) await loadScript(XTERM_JS);
      if (!window.FitAddon) await loadScript(FIT_JS);
      return Boolean(window.Terminal && window.FitAddon);
    } catch (error) {
      console.warn("[terminal] xterm CDN unavailable, using fallback console", error);
      return false;
    } finally {
      if (savedDefine !== undefined) window.define = savedDefine;
    }
  }

  function themeColors() {
    const styles = getComputedStyle(document.documentElement);
    const bg = styles.getPropertyValue("--bg-elevated").trim() || "#111418";
    const fg = styles.getPropertyValue("--text").trim() || "#e6e6e6";
    return { background: bg, foreground: fg, cursor: fg };
  }

  function buildXterm(host) {
    host.innerHTML = "";
    const term = new window.Terminal({
      cursorBlink: true,
      convertEol: true,
      fontFamily: "'Cascadia Code', 'Fira Code', Consolas, 'Courier New', monospace",
      fontSize: 13,
      scrollback: 5000,
      theme: themeColors(),
    });
    const fit = new window.FitAddon.FitAddon();
    term.loadAddon(fit);
    term.open(host);
    try {
      fit.fit();
    } catch (_) {}
    term.onData((data) => sendInput(data));
    term.focus();
    return { term, fit };
  }

  function buildFallback(host) {
    host.innerHTML = "";
    const wrap = document.createElement("div");
    wrap.className = "terminal-fallback";
    const output = document.createElement("pre");
    output.className = "terminal-fallback-output";
    output.setAttribute("aria-live", "polite");
    const row = document.createElement("form");
    row.className = "terminal-fallback-input-row";
    const prompt = document.createElement("span");
    prompt.textContent = "$";
    prompt.className = "terminal-fallback-prompt";
    const input = document.createElement("input");
    input.type = "text";
    input.className = "terminal-fallback-input";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("aria-label", "Terminal input");
    row.append(prompt, input);
    wrap.append(output, row);
    host.appendChild(wrap);
    row.addEventListener("submit", (event) => {
      event.preventDefault();
      sendInput(input.value + "\n");
      input.value = "";
      output.scrollTop = output.scrollHeight;
    });
    input.addEventListener("keydown", (event) => {
      if (event.ctrlKey && event.key.toLowerCase() === "c") {
        event.preventDefault();
        sendInput("\x03");
      }
    });
    input.focus();
    return { output, input };
  }

  function writeOutput(data) {
    if (!data) return;
    if (state.mode === "xterm" && state.term) {
      state.term.write(data);
    } else if (state.mode === "fallback" && state.fallbackOutput) {
      state.fallbackOutput.textContent += data;
      state.fallbackOutput.scrollTop = state.fallbackOutput.scrollHeight;
    } else {
      state.pending.push(data);
    }
  }

  function flushPending() {
    const chunks = state.pending.splice(0);
    chunks.forEach(writeOutput);
  }

  function send(payload) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(payload));
    }
  }

  function sendInput(data) {
    send({ type: "input", data });
  }

  function fitAndResize() {
    if (!state.ready) return;
    if (state.mode === "xterm" && state.term) {
      try {
        state.fit.fit();
        send({ type: "resize", cols: state.term.cols, rows: state.term.rows });
      } catch (_) {}
    } else {
      send({ type: "resize", cols: 100, rows: 30 });
    }
  }

  async function connect() {
    if (state.connecting || (state.ws && state.ws.readyState <= WebSocket.OPEN)) return;
    const host = $("#terminal-host");
    if (!host) return;
    state.connecting = true;
    setStatus(t("กำลังเชื่อมต่อ…"), "connecting");

    const ok = await ensureXterm();
    if (state.disposed) {
      state.connecting = false;
      return;
    }
    if (state.mode === "xterm" && state.term) {
      state.term.dispose();
      state.term = null;
      state.fit = null;
    }
    if (ok) {
      state.mode = "xterm";
      const built = buildXterm(host);
      state.term = built.term;
      state.fit = built.fit;
    } else {
      state.mode = "fallback";
      const built = buildFallback(host);
      state.fallbackOutput = built.output;
      state.fallbackInput = built.input;
    }
    state.pending = [];

    const cols = state.mode === "xterm" ? state.term.cols : 100;
    const rows = state.mode === "xterm" ? state.term.rows : 30;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const sid = window.PARWorkspacePicker?.getSessionId?.() || null;
    const sidParam = sid ? `&session_id=${encodeURIComponent(sid)}` : "";
    const profileParam = `&profile=${encodeURIComponent(state.profile || "default")}`;
    state.connectedProfile = state.profile || "default";
    const rawUrl = `${proto}//${location.host}/api/agent/workspace/terminal/ws?cols=${cols}&rows=${rows}${sidParam}${profileParam}`;
    const url = window.PARWorkspaceHttp?.appendWsToken
      ? window.PARWorkspaceHttp.appendWsToken(rawUrl)
      : rawUrl;

    let ws;
    try {
      ws = new WebSocket(url);
    } catch (error) {
      state.connecting = false;
      setStatus(t("เชื่อมต่อไม่สำเร็จ"), "error");
      writeOutput(`\r\n[${error.message}]\r\n`);
      return;
    }
    state.ws = ws;

    ws.onopen = () => {
      state.connecting = false;
      setStatus(t("เชื่อมต่อแล้ว"), "connected");
      fitAndResize();
      startPing();
    };
    ws.onmessage = (event) => {
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch (_) {
        return;
      }
      if (msg.type === "output") {
        writeOutput(msg.data);
      } else if (msg.type === "ready") {
        state.ready = true;
        setMeta(msg.shell, msg.cwd);
        flushPending();
        fitAndResize();
        if (state.mode === "xterm" && state.term) state.term.focus();
      } else if (msg.type === "exit") {
        state.ready = false;
        setStatus(t("ออกจากเชลล์แล้ว"), "exited");
        writeOutput(`\r\n[exit ${msg.code}]\r\n`);
      }
    };
    ws.onerror = () => {
      state.connecting = false;
      setStatus(t("การเชื่อมต่อมีปัญหา"), "error");
    };
    ws.onclose = (event) => {
      state.connecting = false;
      state.ready = false;
      stopPing();
      if (state.ws === ws) state.ws = null;
      if (state.disposed) return;
      if (event.code === 4401) setStatus(t("ต้องเข้าสู่ระบบก่อน"), "error");
      else if (event.code === 4403) setStatus(event.reason || t("เทอร์มินัลถูกปิดใช้งาน"), "error");
      else if (event.code === 4429) setStatus(t("เปิดเทอร์มินัลครบจำนวนสูงสุดแล้ว"), "error");
      else if (event.code === 1011) setStatus(t("เซิร์ฟเวอร์ปิดการเชื่อมต่อ"), "error");
      else setStatus(t("ตัดการเชื่อมต่อแล้ว"), "disconnected");
    };
  }

  function startPing() {
    stopPing();
    state.pingTimer = setInterval(() => send({ type: "ping" }), PING_MS);
  }

  function stopPing() {
    if (state.pingTimer) {
      clearInterval(state.pingTimer);
      state.pingTimer = null;
    }
  }

  function disconnect() {
    stopPing();
    state.ready = false;
    state.connecting = false;
    state.pending = [];
    if (state.ws) {
      const ws = state.ws;
      state.ws = null;
      try {
        ws.close(1000);
      } catch (_) {}
    }
  }

  function clearScreen() {
    if (state.mode === "xterm" && state.term) {
      state.term.clear();
    } else if (state.fallbackOutput) {
      state.fallbackOutput.textContent = "";
    }
  }

  function sendCtrlC() {
    sendInput("\x03");
    if (state.mode === "fallback" && state.fallbackInput) state.fallbackInput.focus();
  }

  function restart() {
    disconnect();
    state.ready = false;
    connect();
  }

  function teardownView() {
    state.disposed = true;
    state.connectedProfile = null;
    disconnect();
    if (state.resizeObserver) {
      state.resizeObserver.disconnect();
      state.resizeObserver = null;
    }
    if (state.term) {
      try {
        state.term.dispose();
      } catch (_) {}
      state.term = null;
      state.fit = null;
    }
    state.fallbackOutput = null;
    state.fallbackInput = null;
    state.mode = null;
  }

  function bind() {
    $("#terminal-restart")?.addEventListener("click", () => {
      state.disposed = false;
      restart();
    });
    $("#terminal-clear")?.addEventListener("click", clearScreen);
    $("#terminal-ctrlc")?.addEventListener("click", sendCtrlC);
    $("#terminal-profile-select")?.addEventListener("change", (event) => {
      state.profile = event.target.value || "default";
      persistProfile(state.profile);
      state.disposed = false;
      restart();
    });
    const host = $("#terminal-host");
    if (host && "ResizeObserver" in window) {
      state.resizeObserver = new ResizeObserver(() => {
        if (!host.closest("[hidden]")) fitAndResize();
      });
      state.resizeObserver.observe(host);
    }
    window.addEventListener("resize", () => {
      const host = $("#terminal-host");
      if (host && !host.closest("[hidden]")) fitAndResize();
    });
  }

  if (window.PARWorkspace && typeof window.PARWorkspace.registerLifecycle === "function") {
    window.PARWorkspace.registerLifecycle("terminal", {
      onMount() {
        state.disposed = false;
        connect();
      },
      onActivate() {
        if (!state.disposed && !state.ws) connect();
        if (state.mode === "xterm" && state.term) {
          requestAnimationFrame(() => {
            fitAndResize();
            state.term.focus();
          });
        }
        if (state.mode === "fallback" && state.fallbackInput) state.fallbackInput.focus();
      },
      onDestroy() {
        teardownView();
        setStatus(t("ตัดการเชื่อมต่อแล้ว"), "disconnected");
        setMeta("", "");
      },
    });
  }

  document.addEventListener("par:session-workspace-change", () => {
    state.profilesLoading = false;
    state.profile = savedProfile();
    loadProfiles();
    const host = $("#terminal-host");
    const visible = host && !host.closest("[hidden]");
    if (visible && !state.disposed) restart();
    else if (state.ws) disconnect();
  });

  document.addEventListener("par:langchange", () => {
    if (state.profiles.length) renderProfileSelect();
  });

  window.PARTerminal = {
    init() {
      state.profile = savedProfile();
      bind();
      loadProfiles();
    },
    restart,
    fit: fitAndResize,
    reloadProfiles: loadProfiles,
  };
})();
