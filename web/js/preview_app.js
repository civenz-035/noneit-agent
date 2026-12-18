/* Responsive app preview: control bar (inspect / fullscreen / device switcher
 * / reload) plus smart auto-discovery of a previewable UI in the workspace.
 * Classic script (no build step), loaded after preview.js and before app.js.
 * app.js calls PARPreviewApp.init() once auth is settled.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const DEVICES = {
    mobile: { width: 390, height: 844, label: "Mobile 390×844" },
    tablet: { width: 820, height: 1180, label: "Tablet 820×1180" },
    desktop: { width: 0, height: 0, label: "Desktop 100%" }, // 0 = fill container
  };

  const state = {
    device: "mobile",
    inspect: false,
    fullscreen: false,
    appUrl: null,
    status: "empty", // running | static | unstarted | empty | loading | error
    autostart: false,
    framework: null,
    observer: null,
    scale: 1,
    lastUpdatedAt: null,
  };

  function api(path, options = {}) {
    const token = localStorage.getItem("par_api_token") || "";
    const headers = { ...(options.headers || {}) };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (options.body) headers["Content-Type"] = "application/json";
    return fetch(path, { credentials: "same-origin", ...options, headers });
  }

  function toast(message, type) {
    if (window.PARPreview && typeof window.PARPreview.toast === "function") {
      window.PARPreview.toast(message, type);
    }
  }

  // ------------------------------------------------------------ layout

  function fitDevice() {
    const viewport = $("#preview-app-viewport");
    const frame = $("#preview-app-frame");
    if (!viewport || !frame || state.status !== "ready") return;

    const device = DEVICES[state.device];
    if (!device.width) {
      // Desktop: the frame fills the viewport, no scaling.
      frame.style.width = "100%";
      frame.style.height = "100%";
      frame.style.transform = "none";
      viewport.classList.remove("is-scaled");
      state.scale = 1;
      syncViewportState();
      return;
    }

    const box = viewport.getBoundingClientRect();
    const scale = Math.min(
      1,
      (box.width - 24) / device.width,
      (box.height - 24) / device.height
    );
    viewport.classList.add("is-scaled");
    frame.style.width = `${device.width}px`;
    frame.style.height = `${device.height}px`;
    frame.style.transform = `scale(${scale})`;
    state.scale = scale;
    syncViewportState();
  }

  function syncViewportState() {
    const viewport = $("#preview-app-viewport");
    if (viewport) {
      viewport.dataset.device = state.device;
      viewport.dataset.scale = String(state.scale);
    }
  }

  // Exported for the Phase 3 inspect layer.
  function getViewportTransformState() {
    const viewport = $("#preview-app-viewport");
    const frame = $("#preview-app-frame");
    const device = DEVICES[state.device];
    const box = frame ? frame.getBoundingClientRect() : null;
    return {
      device: state.device,
      deviceWidth: device.width || (box ? box.width : 0),
      deviceHeight: device.height || (box ? box.height : 0),
      scale: state.scale,
      inspect: state.inspect,
      fullscreen: state.fullscreen,
      viewportRect: viewport ? viewport.getBoundingClientRect() : null,
      frameRect: box,
      transformOrigin: "top center",
    };
  }

  function setDevice(device) {
    if (!DEVICES[device]) return;
    state.device = device;
    ["mobile", "tablet", "desktop"].forEach((name) => {
      const btn = $(`#preview-device-${name}`);
      if (btn) btn.setAttribute("aria-pressed", String(name === device));
    });
    fitDevice();
  }

  function toggleFullscreen(force) {
    state.fullscreen = typeof force === "boolean" ? force : !state.fullscreen;
    document.body.classList.toggle("preview-app-fullscreen", state.fullscreen);
    const btn = $("#preview-fullscreen");
    if (btn) btn.setAttribute("aria-pressed", String(state.fullscreen));
    requestAnimationFrame(fitDevice);
  }

  const LOOPBACK_HOSTS = ["localhost", "127.0.0.1", "::1"];
  const PROXY_PATH = "/api/agent/workspace/browser/proxy";

  function isLoopbackTarget(url) {
    try {
      const parsed = new URL(url, window.location.origin);
      const host = String(parsed.hostname || "").toLowerCase().replace(/^\[|\]$/g, "");
      return ["http:", "https:"].includes(parsed.protocol) && LOOPBACK_HOSTS.includes(host);
    } catch (error) {
      return false;
    }
  }

  function toFrameUrl(url) {
    try {
      const parsed = new URL(url, window.location.origin);
      if (parsed.origin !== window.location.origin && isLoopbackTarget(parsed.href)) {
        return `${PROXY_PATH}?url=${encodeURIComponent(parsed.href)}&_=${Date.now()}`;
      }
    } catch (error) {
      // Fall back to direct URL below.
    }
    const sep = url.includes("?") ? "&" : "?";
    return `${url}${sep}_=${Date.now()}`;
  }

  function reload() {
    const iframe = $("#preview-app-iframe");
    if (iframe && state.appUrl) {
      iframe.src = toFrameUrl(state.appUrl);
    }
  }

  // ------------------------------------------------------------ states

  function syncPanelSolo() {
    const panel = $("#workspace-panel-preview");
    const proposalContent = $("#preview-content");
    if (panel) {
      panel.classList.toggle("preview-app-only", !proposalContent || proposalContent.hidden);
    }
  }

  function showApp(url) {
    state.status = "ready";
    state.appUrl = url;
    $("#preview-app").hidden = false;
    $("#preview-app-empty").hidden = true;
    const frame = $("#preview-app-frame");
    if (frame) frame.hidden = false;
    syncPanelSolo();
    reload();
    requestAnimationFrame(fitDevice);
  }

  function showEmpty(status, hint, startable) {
    state.status = status;
    state.appUrl = null;
    $("#preview-app").hidden = false;
    $("#preview-app-empty").hidden = false;
    const frame = $("#preview-app-frame");
    if (frame) frame.hidden = true;
    syncPanelSolo();
    const hintEl = $("#preview-app-empty-hint");
    if (hintEl) hintEl.textContent = hint;
    const startRow = $("#preview-app-start-row");
    if (startRow) startRow.hidden = !startable;
    const askRow = $("#preview-app-ask");
    if (askRow) askRow.hidden = Boolean(startable);
    const checkbox = $("#preview-app-autostart");
    if (checkbox) checkbox.checked = state.autostart;
    syncViewportState();
  }

  function setStatus(status, payload = {}) {
    const app = payload.app || {};
    if (status === "running" || status === "static") {
      $("#preview-app-name").textContent = app.name || t("App preview");
      showApp(app.url);
      return;
    }
    if (status === "unstarted") {
      state.framework = app.framework || app.kind || null;
      $("#preview-app-name").textContent = t("App preview");
      showEmpty(
        "unstarted",
        t("พบแอป {framework} ที่ยังไม่ได้เริ่ม ({command})", {
          framework: state.framework || "",
          command: (app.command || "").replace("{port}", "…"),
        }),
        true
      );
      return;
    }
    if (status === "loading") {
      state.appUrl = null;
      $("#preview-app").hidden = false;
      $("#preview-app-empty").hidden = false;
      const frame = $("#preview-app-frame");
      if (frame) frame.hidden = true;
      const hintEl = $("#preview-app-empty-hint");
      if (hintEl) hintEl.textContent = t("กำลังค้นหา UI ใน workspace…");
      const startRow = $("#preview-app-start-row");
      if (startRow) startRow.hidden = true;
      const askRow = $("#preview-app-ask");
      if (askRow) askRow.hidden = true;
      syncViewportState();
      return;
    }
    $("#preview-app-name").textContent = t("App preview");
    showEmpty(
      "empty",
      t("ไม่พบเซิร์ฟเวอร์, เว็บ static หรือโปรเจกต์แอปใน workspace นี้"),
      false
    );
  }

  // ------------------------------------------------------------ discovery

  function openPreviewPanel() {
    if (window.innerWidth >= 900 && window.PARWorkspace && typeof window.PARWorkspace.open === "function") {
      window.PARWorkspace.open("preview");
      return;
    }
    if (window.PARPreview && typeof window.PARPreview.open === "function") {
      window.PARPreview.open();
    }
  }

  async function discover(options = {}) {
    if (state.status === "loading" && !options.open) return;
    setStatus("loading");
    try {
      const res = await api("/api/agent/workspace/preview/discover");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.autostart = Boolean(data.autostart);
      const nextUpdatedAt = data.updated_at || null;
      const pushedNew =
        nextUpdatedAt !== null &&
        state.lastUpdatedAt !== null &&
        nextUpdatedAt !== state.lastUpdatedAt;
      state.lastUpdatedAt = nextUpdatedAt;
      setStatus(data.status, data);
      if (data.status === "unstarted" && state.autostart) {
        await startApp();
      }
      if (options.open || pushedNew) {
        openPreviewPanel();
      }
    } catch (error) {
      setStatus("error");
      if (window.PAR_DEBUG) console.error("[preview-app] discover failed", error);
    }
  }

  async function setAutostart(enabled) {
    try {
      const res = await api("/api/agent/workspace/preview/autostart", {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      state.autostart = enabled;
    } catch (error) {
      toast(t("บันทึกออโต้สตาร์ทไม่สำเร็จ: {message}", { message: error.message }), "error");
    }
  }

  async function startApp() {
    const button = $("#preview-app-start");
    if (button) {
      button.disabled = true;
      button.textContent = "…";
    }
    try {
      const res = await api("/api/agent/workspace/preview/start", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setStatus("running", data);
      toast(t("เริ่มแอปแล้ว: {command}", { command: data.command || "" }));
    } catch (error) {
      const msg = error.message || String(error);
      const hint = $("#preview-app-empty-hint");
      if (hint) {
        hint.textContent = t("เริ่มแอปไม่สำเร็จ: {message}", { message: msg });
        hint.title = msg;
      }
      toast(t("เริ่มแอปไม่สำเร็จ: {message}", { message: msg }), "error");
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = "▶ Run";
      }
    }
  }

  // ------------------------------------------------------------ bind

  function destroy() {
    if (state.observer) {
      state.observer.disconnect();
      state.observer = null;
    }
    window.removeEventListener("resize", fitDevice);
    if (window.PARInspector && window.PARInspector.isActive() && window.PARInspector.activeId() === "preview") {
      window.PARInspector.stop();
    }
    const iframe = $("#preview-app-iframe");
    if (iframe) iframe.src = "about:blank";
  }

  function syncInspectButton() {
    const btn = $("#preview-inspect");
    if (btn) btn.setAttribute("aria-pressed", String(state.inspect));
  }

  function setInspect(enabled) {
    if (!enabled) {
      const wasActive =
        window.PARInspector &&
        window.PARInspector.isActive() &&
        window.PARInspector.activeId() === "preview";
      state.inspect = false;
      syncInspectButton();
      if (wasActive) window.PARInspector.stop();
      return;
    }
    if (!window.PARInspector) return;
    state.inspect = true;
    syncInspectButton();
    const ok = window.PARInspector.start("preview");
    if (!ok) {
      state.inspect = false;
      syncInspectButton();
    }
  }

  function bind() {
    if (state.observer) state.observer.disconnect();
    const viewport = $("#preview-app-viewport");
    if (viewport && typeof ResizeObserver === "function") {
      state.observer = new ResizeObserver(() => fitDevice());
      state.observer.observe(viewport);
    }
    window.removeEventListener("resize", fitDevice);
    window.addEventListener("resize", fitDevice);

    $("#preview-device-mobile")?.addEventListener("click", () => setDevice("mobile"));
    $("#preview-device-tablet")?.addEventListener("click", () => setDevice("tablet"));
    $("#preview-device-desktop")?.addEventListener("click", () => setDevice("desktop"));
    $("#preview-reload")?.addEventListener("click", reload);
    $("#preview-fullscreen")?.addEventListener("click", () => toggleFullscreen());
    $("#preview-inspect")?.addEventListener("click", () => {
      setInspect(!state.inspect);
      document.dispatchEvent(
        new CustomEvent("par:preview-inspect", {
          detail: { enabled: state.inspect, viewport: getViewportTransformState() },
        })
      );
    });
    $("#preview-app-start")?.addEventListener("click", startApp);
    $("#preview-app-autostart")?.addEventListener("change", (event) => {
      setAutostart(event.target.checked);
    });

    // Workspace switched elsewhere (files.js "open folder"): rediscover.
    document.addEventListener("par:workspaceroot", () => {
      discover();
    });
  }

  window.PARPreviewApp = {
    init() {
      if (window.self !== window.top) return;
      if (window.PARInspector && typeof window.PARInspector.register === "function") {
        window.PARInspector.register("preview", {
          getIframe: () => $("#preview-app-iframe"),
          getState: getViewportTransformState,
          getUrl: () => state.appUrl || "",
          onStop: () => {
            state.inspect = false;
            syncInspectButton();
          },
        });
      }
      bind();
      if (window.PARWorkspace && typeof window.PARWorkspace.registerLifecycle === "function") {
        window.PARWorkspace.registerLifecycle("preview", {
          onMount: () => bind(),
          onActivate: () => requestAnimationFrame(fitDevice),
          onDestroy: () => destroy(),
        });
      }
      setDevice(state.device);
      discover();
    },
    refresh: discover,
    setDevice,
    setInspect,
    reload,
    toggleFullscreen,
    getViewportTransformState,
  };
})();
