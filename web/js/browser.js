/* Built-in workspace Browser tab: URL bar, history, device switcher, reload,
 * inspect toggle, and local-only proxying of loopback dev servers so the
 * shared element inspector can reach cross-origin localhost pages.
 * Classic script loaded after workspace.js and before app.js.
 */
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const DEVICES = {
    mobile: { width: 390, height: 844 },
    tablet: { width: 820, height: 1180 },
    desktop: { width: 1280, height: 800 },
  };
  const MIN_SCALE = 0.1;
  const MAX_SCALE = 1;
  const GUTTER = 24;
  const LOOPBACK_HOSTS = ["localhost", "127.0.0.1", "::1"];
  const PROXY_PATH = "/api/agent/workspace/browser/proxy";

  const state = {
    bound: false,
    device: "desktop",
    scale: 1,
    history: [],
    index: -1,
    currentTarget: "",
    proxied: false,
    inspect: false,
    loading: false,
    observer: null,
  };

  function api(path, options = {}) {
    if (window.PARWorkspaceHttp?.fetch) return window.PARWorkspaceHttp.fetch(path, options);
    const token = localStorage.getItem("par_api_token") || "";
    const headers = { ...(options.headers || {}) };
    if (token) headers.Authorization = `Bearer ${token}`;
    return fetch(path, { credentials: "same-origin", ...options, headers });
  }

  function isSelfUiUrl(url) {
    if (window.PARWorkspaceHttp?.isSelfUiUrl) return window.PARWorkspaceHttp.isSelfUiUrl(url);
    const text = String(url || "").trim();
    if (!text) return true;
    try {
      const parsed = new URL(text, window.location.origin);
      if (parsed.origin === window.location.origin) {
        const path = parsed.pathname.replace(/\/+$/, "");
        if (path === "/ui" || path.startsWith("/ui/")) return true;
      }
      return false;
    } catch {
      return true;
    }
  }

  function toast(message, type) {
    if (window.PARPreview && typeof window.PARPreview.toast === "function") {
      window.PARPreview.toast(message, type);
    }
  }

  function t(key) {
    const i18n = window.PARI18n;
    return i18n && typeof i18n.t === "function" ? i18n.t(key) : key;
  }

  function isLoopbackHost(hostname) {
    return LOOPBACK_HOSTS.includes(String(hostname || "").toLowerCase().replace(/^\[|\]$/g, ""));
  }

  function isLoopbackTarget(url) {
    try {
      const parsed = new URL(url);
      return ["http:", "https:"].includes(parsed.protocol) && isLoopbackHost(parsed.hostname);
    } catch (error) {
      return false;
    }
  }

  function resolveTarget(raw) {
    let text = String(raw || "").trim();
    if (!text) return "";
    if (/^(javascript|data|file|vbscript):/i.test(text)) return "";
    if (text.startsWith("/") && !text.startsWith("//")) {
      try {
        return new URL(text, window.location.origin).href;
      } catch (error) {
        return "";
      }
    }
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) {
      const hostPart = text.split(/[/:?#]/)[0].toLowerCase();
      const scheme = isLoopbackHost(hostPart) ? "http://" : "https://";
      text = scheme + text;
    }
    try {
      const parsed = new URL(text);
      if (!["http:", "https:"].includes(parsed.protocol)) return "";
      return parsed.href;
    } catch (error) {
      return "";
    }
  }

  function needsProxy(target) {
    try {
      const parsed = new URL(target);
      return parsed.origin !== window.location.origin && isLoopbackTarget(target);
    } catch (error) {
      return false;
    }
  }

  function proxyUrlFor(target) {
    return `${PROXY_PATH}?url=${encodeURIComponent(target)}`;
  }

  function navigationSrc(target, cacheBust) {
    if (needsProxy(target)) {
      let src = proxyUrlFor(target);
      if (cacheBust) src += `&_=${Date.now()}`;
      return { src, proxied: true };
    }
    let src = target;
    if (cacheBust) {
      try {
        const parsed = new URL(target, window.location.origin);
        parsed.searchParams.set("_par_reload", String(Date.now()));
        src = parsed.href;
      } catch (error) {
        src = target;
      }
    }
    return { src, proxied: false };
  }

  // ------------------------------------------------------------ layout

  function fitDevice() {
    const viewport = $("#browser-viewport");
    const frame = $("#browser-frame");
    if (!viewport || !frame) return;
    const device = DEVICES[state.device] || DEVICES.desktop;
    const box = viewport.getBoundingClientRect();
    const availWidth = Math.max(0, box.width - GUTTER);
    const availHeight = Math.max(0, box.height - GUTTER);
    // Render the iframe at its true device viewport (1280px for desktop) and
    // scale the frame down to fit. A 100%-width iframe inherits the narrow
    // workspace/split pane width and triggers mobile CSS breakpoints.
    const fitScale = Math.min(
      MAX_SCALE,
      availWidth > 0 ? availWidth / device.width : 0,
      availHeight > 0 ? availHeight / device.height : 0
    );
    const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, fitScale || MIN_SCALE));
    viewport.classList.add("is-scaled");
    frame.style.width = `${device.width}px`;
    frame.style.height = `${device.height}px`;
    frame.style.transform = `scale(${scale})`;
    state.scale = scale;
    syncViewportState();
  }

  function syncViewportState() {
    const viewport = $("#browser-viewport");
    if (!viewport) return;
    viewport.dataset.device = state.device;
    viewport.dataset.scale = String(state.scale);
  }

  function getTransformState() {
    const viewport = $("#browser-viewport");
    const frame = $("#browser-frame");
    const device = DEVICES[state.device];
    const box = frame ? frame.getBoundingClientRect() : null;
    return {
      device: state.device,
      deviceWidth: device.width || (box ? box.width : 0),
      deviceHeight: device.height || (box ? box.height : 0),
      scale: state.scale,
      inspect: state.inspect,
      viewportRect: viewport ? viewport.getBoundingClientRect() : null,
      frameRect: box,
      transformOrigin: "top center",
    };
  }

  function setDevice(device) {
    if (!DEVICES[device]) return;
    state.device = device;
    ["mobile", "tablet", "desktop"].forEach((name) => {
      const btn = $(`#browser-device-${name}`);
      if (btn) btn.setAttribute("aria-pressed", String(name === device));
    });
    fitDevice();
  }

  // ------------------------------------------------------------ navigation

  function syncBar() {
    const input = $("#browser-url");
    if (input && document.activeElement !== input) input.value = state.currentTarget;
    const back = $("#browser-back");
    const forward = $("#browser-forward");
    if (back) back.disabled = state.index <= 0;
    if (forward) forward.disabled = state.index >= state.history.length - 1;
    const openExternal = $("#browser-open-external");
    if (openExternal) {
      openExternal.disabled = !state.currentTarget;
      if (state.currentTarget) openExternal.dataset.target = state.currentTarget;
    }
  }

  function loadTarget(target, options = {}) {
    const { push = true, cacheBust = false } = options;
    const url = resolveTarget(target);
    if (!url || isSelfUiUrl(url)) {
      const empty = $("#browser-empty");
      if (empty) empty.hidden = false;
      toast(t("URL ไม่ถูกต้อง"), "error");
      return false;
    }
    if (push) {
      state.history = state.history.slice(0, state.index + 1);
      state.history.push(url);
      state.index = state.history.length - 1;
    }
    state.currentTarget = url;
    const nav = navigationSrc(url, cacheBust);
    state.proxied = nav.proxied;
    const iframe = $("#browser-iframe");
    const empty = $("#browser-empty");
    if (empty) empty.hidden = true;
    if (iframe) {
      state.loading = true;
      iframe.src = nav.src;
    }
    const input = $("#browser-url");
    if (input) input.value = url;
    syncBar();
    return true;
  }

  function reload() {
    if (!state.currentTarget) return;
    loadTarget(state.currentTarget, { push: false, cacheBust: true });
  }

  function goBack() {
    if (state.index <= 0 || state.loading) return;
    state.index -= 1;
    loadTarget(state.history[state.index], { push: false });
  }

  function goForward() {
    if (state.index >= state.history.length - 1 || state.loading) return;
    state.index += 1;
    loadTarget(state.history[state.index], { push: false });
  }

  function getDoc() {
    const iframe = $("#browser-iframe");
    if (!iframe) return null;
    try {
      const doc = iframe.contentDocument;
      return doc && doc.documentElement ? doc : null;
    } catch (error) {
      return null;
    }
  }

  function handleAnchorClick(event) {
    if (event.defaultPrevented) return;
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = event.target && event.target.closest ? event.target.closest("a[href]") : null;
    if (!anchor) return;
    const href = anchor.getAttribute("href") || "";
    if (!href || href.startsWith("javascript:")) return;
    let target;
    try {
      target = new URL(anchor.href, state.currentTarget || window.location.href).href;
    } catch (error) {
      return;
    }
    if (!/^https?:\/\//i.test(target)) return;
    event.preventDefault();
    let sameOrigin = false;
    try {
      sameOrigin = new URL(target).origin === window.location.origin;
    } catch (error) {
      sameOrigin = false;
    }
    const external = !sameOrigin && !isLoopbackTarget(target);
    if (anchor.target === "_blank" || external) {
      window.open(target, "_blank", "noopener");
      return;
    }
    loadTarget(target, { push: true });
  }

  function handleFormSubmit(event) {
    if (event.defaultPrevented) return;
    const form = event.target;
    if (!form || String(form.method || "get").toLowerCase() !== "get") return;
    event.preventDefault();
    try {
      const base = state.currentTarget || window.location.href;
      const url = new URL(form.getAttribute("action") || base, base);
      const data = new FormData(form);
      for (const [key, value] of data.entries()) {
        if (typeof value === "string") url.searchParams.append(key, value);
      }
      loadTarget(url.href, { push: true });
    } catch (error) {
      // Fall back to the browser's default form submission.
    }
  }

  function wireDocument() {
    const doc = getDoc();
    if (!doc || doc === state.wiredDoc) return;
    state.wiredDoc = doc;
    doc.addEventListener("click", handleAnchorClick);
    doc.addEventListener("submit", handleFormSubmit);
  }

  function onIframeLoad() {
    state.loading = false;
    wireDocument();
    const iframe = $("#browser-iframe");
    const empty = $("#browser-empty");
    if (empty) empty.hidden = true;
    if (state.inspect && window.PARInspector && window.PARInspector.isActive()) {
      // Inspector reattaches to the new document through its own load hook.
    }
    if (iframe && !state.currentTarget) syncBar();
  }

  // ------------------------------------------------------------ inspector

  function ensureProvider() {
    if (!window.PARInspector || typeof window.PARInspector.register !== "function") return;
    window.PARInspector.register("browser", {
      getIframe: () => $("#browser-iframe"),
      getState: getTransformState,
      getUrl: () => state.currentTarget,
      onStop: () => {
        state.inspect = false;
        syncInspectButton();
      },
    });
  }

  function syncInspectButton() {
    const btn = $("#browser-inspect");
    if (btn) btn.setAttribute("aria-pressed", String(state.inspect));
  }

  function setInspect(enabled) {
    if (!enabled) {
      const wasActive =
        window.PARInspector &&
        window.PARInspector.isActive() &&
        window.PARInspector.activeId() === "browser";
      state.inspect = false;
      syncInspectButton();
      if (wasActive) window.PARInspector.stop();
      return;
    }
    if (!window.PARInspector) return;
    state.inspect = true;
    syncInspectButton();
    const ok = window.PARInspector.start("browser");
    if (!ok) {
      state.inspect = false;
      syncInspectButton();
    }
  }

  // ------------------------------------------------------------ default page

  async function ensureDefault() {
    if (state.history.length || state.loading) return;
    let target = "";
    try {
      const sid = window.PARWorkspacePicker?.getSessionId?.() || "";
      const query = sid ? `?session_id=${encodeURIComponent(sid)}` : "";
      const res = await api(`/api/agent/workspace/preview/discover${query}`);
      if (res.ok) {
        const data = await res.json();
        const app = data.app || {};
        if ((data.tier === 1 || data.tier === 2) && app.url) {
          target = new URL(app.url, window.location.origin).href;
        }
      }
    } catch (error) {
      // Leave empty state visible on failure.
    }
    if (!target || isSelfUiUrl(target)) {
      const empty = $("#browser-empty");
      if (empty) empty.hidden = false;
      return;
    }
    loadTarget(target, { push: true });
  }

  // ------------------------------------------------------------ wiring

  function bind() {
    if (state.bound) return;
    state.bound = true;
    const form = $("#browser-url-form");
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const input = $("#browser-url");
        if (input) loadTarget(input.value, { push: true });
      });
    }
    $("#browser-back")?.addEventListener("click", goBack);
    $("#browser-forward")?.addEventListener("click", goForward);
    $("#browser-reload")?.addEventListener("click", reload);
    $("#browser-device-mobile")?.addEventListener("click", () => setDevice("mobile"));
    $("#browser-device-tablet")?.addEventListener("click", () => setDevice("tablet"));
    $("#browser-device-desktop")?.addEventListener("click", () => setDevice("desktop"));
    $("#browser-inspect")?.addEventListener("click", () => setInspect(!state.inspect));
    $("#browser-open-external")?.addEventListener("click", (event) => {
      const target = event.currentTarget.dataset.target || state.currentTarget;
      if (target) window.open(target, "_blank", "noopener");
    });
    $("#browser-iframe")?.addEventListener("load", onIframeLoad);
    const viewport = $("#browser-viewport");
    if (viewport && typeof ResizeObserver === "function") {
      if (state.observer) state.observer.disconnect();
      state.observer = new ResizeObserver(() => fitDevice());
      state.observer.observe(viewport);
    }
    window.addEventListener("resize", fitDevice);
    ensureProvider();
    syncBar();
    syncInspectButton();
  }

  function destroy() {
    if (state.observer) {
      state.observer.disconnect();
      state.observer = null;
    }
    window.removeEventListener("resize", fitDevice);
    state.bound = false;
    state.wiredDoc = null;
    if (window.PARInspector && window.PARInspector.isActive() && window.PARInspector.activeId() === "browser") {
      window.PARInspector.stop();
    }
    const iframe = $("#browser-iframe");
    if (iframe) iframe.src = "about:blank";
  }

  window.PARBrowser = {
    init() {
      if (window.self !== window.top) return;
      bind();
      if (window.PARWorkspace && typeof window.PARWorkspace.registerLifecycle === "function") {
        window.PARWorkspace.registerLifecycle("browser", {
          onMount: () => {
            bind();
            ensureProvider();
            ensureDefault();
            requestAnimationFrame(fitDevice);
          },
          onActivate: () => requestAnimationFrame(fitDevice),
          onDestroy: () => destroy(),
        });
      }
    },
    navigate(url) {
      return loadTarget(url, { push: true });
    },
    getState: getTransformState,
    getUrl: () => state.currentTarget,
    _internal: state,
  };
})();
