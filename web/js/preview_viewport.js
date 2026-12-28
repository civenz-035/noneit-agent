/* Auto-scaling preview viewport: Fit / Phone / Tablet / Desktop presets + live scale badge.
 * Classic script loaded before preview_app.js.
 * Scales the active preview stage: the live app frame when running, otherwise
 * the same-origin file/variant preview iframe when it is showing.
 * Exposes window.PARPreviewViewport = { init, setDevice, setScaleMode, fit, getState, getTransformState, destroy, PRESETS, DEVICES }.
 */
(() => {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const GUTTER = 24;
  const MIN_SCALE = 0.25;
  const MAX_SCALE = 1;
  const PRESETS = ["fit", "mobile", "tablet", "desktop"];
  const DEVICES = {
    mobile: { width: 390, height: 844, label: "Mobile 390×844" },
    tablet: { width: 820, height: 1180, label: "Tablet 820×1180" },
    desktop: { width: 1280, height: 800, label: "Desktop 1280×800" },
  };

  let config = null;
  let observer = null;
  let raf = 0;
  let bound = false;
  let activeViewport = null;
  let state = { mode: "fit", device: "mobile", width: 0, height: 0, scale: 1 };

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function emitChange() {
    const detail = {
      device: state.device,
      mode: state.mode,
      width: state.width,
      height: state.height,
      scale: state.scale,
    };
    if (config) {
      if (typeof config.onScaleChange === "function") {
        config.onScaleChange(state.scale, state.mode, state.device);
      }
      if (typeof config.onChange === "function") config.onChange({ ...detail });
    }
    document.dispatchEvent(new CustomEvent("par:preview-viewport-change", { detail }));
  }

  function updateBadge() {
    const badge = document.getElementById("preview-scale-badge");
    if (badge) badge.textContent = `${Math.round(state.scale * 100)}%`;
  }

  function syncPresetButtons() {
    document.querySelectorAll("[data-viewport-mode]").forEach((btn) => {
      const active = btn.dataset.viewportMode === state.mode;
      btn.setAttribute("aria-pressed", String(active));
      btn.classList.toggle("is-active", active);
    });
  }

  function resolveTarget() {
    if (!config) return null;
    const drawer = document.getElementById("preview-drawer");
    const fileOnly =
      drawer &&
      drawer.classList.contains("has-file-preview") &&
      !drawer.classList.contains("has-live-app-url") &&
      !drawer.classList.contains("show-app-preview");
    if (fileOnly) {
      const content = document.getElementById("preview-content");
      const viewport = content ? content.querySelector(".iframe-container") : null;
      const frame = document.getElementById("preview-iframe");
      if (content && !content.hidden && viewport && frame) {
        return { viewportEl: viewport, frameEl: frame };
      }
    }
    return { viewportEl: config.viewportEl, frameEl: config.frameEl };
  }

  function resetFrame(viewport, frame) {
    frame.style.removeProperty("width");
    frame.style.removeProperty("height");
    frame.style.removeProperty("transform");
    if (viewport) viewport.classList.remove("is-fit", "is-scaled");
    state.device = "mobile";
    state.width = 0;
    state.height = 0;
    state.scale = 1;
  }

  function applyGeometry() {
    const target = resolveTarget();
    if (!target || !target.viewportEl || !target.frameEl) return;
    const viewport = target.viewportEl;
    const frame = target.frameEl;
    if (activeViewport && activeViewport !== viewport) {
      activeViewport.classList.remove("is-fit", "is-scaled");
    }
    activeViewport = viewport;
    const box = viewport.getBoundingClientRect();
    if (box.width <= 0 || box.height <= 0) {
      resetFrame(viewport, frame);
      return;
    }
    const availWidth = Math.max(0, box.width - GUTTER);
    const availHeight = Math.max(0, box.height - GUTTER);

    if (state.mode === "fit") {
      viewport.classList.add("is-fit");
      viewport.classList.add("is-scaled");
      frame.style.width = "100%";
      frame.style.height = "100%";
      frame.style.transform = "none";
      state.device = "mobile";
      state.width = Math.max(0, Math.round(box.width));
      state.height = Math.max(0, Math.round(box.height));
      state.scale = 1;
    } else {
      const device = DEVICES[state.mode] || DEVICES.mobile;
      viewport.classList.remove("is-fit");
      viewport.classList.add("is-scaled");
      frame.style.width = `${device.width}px`;
      frame.style.height = `${device.height}px`;
      const fitScale = Math.min(
        MAX_SCALE,
        availWidth > 0 ? availWidth / device.width : 0,
        availHeight > 0 ? availHeight / device.height : 0
      );
      const scale = clamp(fitScale || MIN_SCALE, MIN_SCALE, MAX_SCALE);
      frame.style.transform = `scale(${scale})`;
      state.device = state.mode;
      state.width = device.width;
      state.height = device.height;
      state.scale = scale;
    }
  }

  function fit() {
    applyGeometry();
    updateBadge();
    syncPresetButtons();
    emitChange();
    return { ...state };
  }

  function scheduleFit() {
    if (raf) cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      raf = 0;
      fit();
    });
  }

  function setScaleMode(mode) {
    if (!PRESETS.includes(mode)) return;
    state.mode = mode;
    if (mode !== "fit") state.device = mode;
    fit();
  }

  function setDevice(device) {
    if (!DEVICES[device]) return;
    state.device = device;
    if (state.mode !== "fit") state.mode = device;
    fit();
  }

  function getState() {
    return { ...state };
  }

  function getTransformState() {
    const target = resolveTarget();
    const viewport = target ? target.viewportEl : null;
    const frame = target ? target.frameEl : null;
    const deviceKey = state.device || "mobile";
    const device = DEVICES[deviceKey] || DEVICES.desktop;
    const box = frame ? frame.getBoundingClientRect() : null;
    return {
      device: deviceKey,
      mode: state.mode || "fit",
      deviceWidth: state.width || device.width || (box ? box.width : 0),
      deviceHeight: state.height || device.height || (box ? box.height : 0),
      scale: state.scale != null ? state.scale : 1,
      viewportRect: viewport ? viewport.getBoundingClientRect() : null,
      frameRect: box,
      transformOrigin: "top center",
    };
  }

  function bindGlobal() {
    if (bound) return;
    bound = true;
    window.addEventListener("resize", scheduleFit);
    document.addEventListener("click", (event) => {
      const btn = event.target && event.target.closest && event.target.closest("[data-viewport-mode]");
      if (!btn) return;
      const mode = btn.dataset.viewportMode;
      if (PRESETS.includes(mode)) {
        event.preventDefault();
        setScaleMode(mode);
      }
    });
    document.addEventListener("par:preview-proposal-change", scheduleFit);
  }

  function init(options = {}) {
    config = {
      viewportEl: options.viewportEl || $("#preview-app-viewport"),
      frameEl: options.frameEl || $("#preview-app-frame"),
      onChange: options.onChange,
      onScaleChange: options.onScaleChange,
    };
    if (typeof options.mode === "string" && PRESETS.includes(options.mode)) state.mode = options.mode;
    if (typeof options.device === "string" && DEVICES[options.device]) state.device = options.device;
    if (!state.mode || state.mode === "fit") state.device = "mobile";
    bindGlobal();
    if (observer) observer.disconnect();
    if (typeof ResizeObserver === "function") {
      observer = new ResizeObserver(scheduleFit);
      if (config.viewportEl) observer.observe(config.viewportEl);
      const fileViewport = $("#preview-content .iframe-container");
      if (fileViewport) observer.observe(fileViewport);
    }
    fit();
    return { ...state };
  }

  function destroy() {
    if (observer) {
      observer.disconnect();
      observer = null;
    }
    if (raf) {
      cancelAnimationFrame(raf);
      raf = 0;
    }
    if (activeViewport) {
      activeViewport.classList.remove("is-fit", "is-scaled");
      activeViewport = null;
    }
    config = null;
  }

  window.PARPreviewViewport = {
    init,
    setDevice,
    setScaleMode,
    fit,
    getState,
    getTransformState,
    destroy,
    PRESETS,
    DEVICES,
  };
})();
