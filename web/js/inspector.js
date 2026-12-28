/* Shared visual element inspector for Preview and Browser tabs.
 * Classic script loaded before preview_app.js, browser.js and app.js.
 * Tabs register a provider ({ getIframe, getState, getUrl, onStop }) and call
 * PARInspector.start(id) / stop(). Inspects same-origin iframe documents
 * (including loopback pages served through the local browser proxy).
 */
(function () {
  "use strict";

  const {
    $,
    cssEscape,
    selectorFor,
    domPath,
    rgbToHex,
    normalizeText,
    accessibleName,
    implicitRole,
    keyboardFocusable,
    round2,
    formatNumber,
    snippetText,
    describeElement,
    deviceLabel,
    frameMetrics,
    screenRectFor,
  } = window.PARInspectorCore;

  const t = (key, vars) => {
    const api = window.PARI18n;
    if (api && typeof api.t === "function") return api.t(key, vars);
    return key;
  };
  const toast = (message, type) => {
    if (window.PARPreview && typeof window.PARPreview.toast === "function") {
      window.PARPreview.toast(message, type);
    }
  };

  const providers = {};
  const state = {
    active: false,
    id: null,
    provider: null,
    iframe: null,
    doc: null,
    hovered: null,
    commentEl: null,
    popoverOpen: false,
    touchArmed: null,
    lastTouchAt: 0,
    layer: null,
    box: null,
    card: null,
    popover: null,
    cursorStyle: null,
    listeners: [],
    raf: 0,
  };


  function ensureLayer() {
    if (state.layer && state.layer.isConnected) return;
    const layer = document.createElement("div");
    layer.id = "par-inspector-layer";
    layer.className = "par-inspector-layer";
    layer.setAttribute("aria-hidden", "false");

    const box = document.createElement("div");
    box.className = "par-inspector-box";
    box.hidden = true;

    const card = document.createElement("div");
    card.className = "par-inspector-card";
    card.setAttribute("role", "status");
    card.hidden = true;

    const popover = document.createElement("form");
    popover.className = "par-inspector-popover";
    popover.hidden = true;
    popover.noValidate = true;

    const head = document.createElement("div");
    head.className = "par-inspector-popover-head";
    const selector = document.createElement("code");
    selector.className = "par-inspector-popover-selector";
    const close = document.createElement("button");
    close.type = "button";
    close.className = "par-inspector-close";
    close.textContent = "✕";
    close.setAttribute("aria-label", t("ปิด"));
    head.append(selector, close);

    const input = document.createElement("textarea");
    input.className = "par-inspector-input";
    input.rows = 2;
    input.placeholder = t("อธิบายสิ่งที่ต้องการแก้...");
    input.setAttribute("aria-label", t("อธิบายสิ่งที่ต้องการแก้..."));

    const foot = document.createElement("div");
    foot.className = "par-inspector-popover-foot";
    const hint = document.createElement("span");
    hint.className = "par-inspector-hint";
    hint.textContent = t("Enter เพื่อส่ง");
    const submit = document.createElement("button");
    submit.type = "submit";
    submit.className = "par-inspector-submit";
    submit.textContent = "✓";
    submit.title = t("แนบคอมเมนต์เข้าแชท");
    submit.setAttribute("aria-label", t("แนบคอมเมนต์เข้าแชท"));
    foot.append(hint, submit);

    popover.append(head, input, foot);
    layer.append(box, card, popover);
    document.body.append(layer);

    state.layer = layer;
    state.box = box;
    state.card = card;
    state.popover = popover;
    state.popoverSelector = selector;
    state.popoverInput = input;

    close.addEventListener("click", closePopover);
    popover.addEventListener("submit", (event) => {
      event.preventDefault();
      submitComment();
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        submitComment();
      }
    });
  }

  function ensureCursorStyle() {
    if (!state.doc) return;
    if (state.cursorStyle && state.cursorStyle.isConnected) return;
    const style = state.doc.createElement("style");
    style.id = "par-inspector-cursor";
    style.textContent = "html, html * { cursor: crosshair !important; }";
    (state.doc.head || state.doc.documentElement).append(style);
    state.cursorStyle = style;
  }

  function removeCursorStyle() {
    if (state.cursorStyle && state.cursorStyle.parentNode) state.cursorStyle.remove();
    state.cursorStyle = null;
  }

  function positionBox(el) {
    if (!state.box) return null;
    const mapped = screenRectFor(el);
    state.box.hidden = false;
    state.box.style.left = `${mapped.left}px`;
    state.box.style.top = `${mapped.top}px`;
    state.box.style.width = `${mapped.width}px`;
    state.box.style.height = `${mapped.height}px`;
    return mapped;
  }

  function hideHighlight() {
    if (state.box) state.box.hidden = true;
    if (state.card) state.card.hidden = true;
  }

  function renderCard(info) {
    const card = state.card;
    if (!card || !info) return;
    card.replaceChildren();

    const title = document.createElement("div");
    title.className = "par-inspector-card-title";
    title.textContent = info.selector;
    card.append(title);

    const size = document.createElement("div");
    size.className = "par-inspector-card-size";
    size.textContent = `${formatNumber(info.rect.width)} × ${formatNumber(info.rect.height)}`;
    card.append(size);

    const styles = document.createElement("div");
    styles.className = "par-inspector-card-section";
    const rows = [
      ["Color", null, info.styles.color],
      ["Font", null, `${info.styles.fontSize} ${info.styles.fontFamily}`.trim()],
      ["Padding", null, info.styles.padding],
    ];
    for (const [label, swatch, value] of rows) {
      const row = document.createElement("div");
      row.className = "par-inspector-row";
      const key = document.createElement("span");
      key.className = "par-inspector-key";
      key.textContent = label;
      row.append(key);
      if (label === "Color") {
        const dot = document.createElement("span");
        dot.className = "par-inspector-swatch";
        dot.style.backgroundColor = value === "transparent" ? "transparent" : value;
        row.append(dot);
      }
      const val = document.createElement("span");
      val.className = "par-inspector-value";
      val.textContent = value || "—";
      val.title = value || "";
      row.append(val);
      styles.append(row);
    }
    card.append(styles);

    const divider = document.createElement("div");
    divider.className = "par-inspector-divider";
    divider.textContent = "ACCESSIBILITY";
    card.append(divider);

    const a11y = document.createElement("div");
    a11y.className = "par-inspector-card-section";
    const a11yRows = [
      ["Name", info.accessibility.name || "—"],
      ["Role", info.accessibility.role || "—"],
      ["Keyboard-focusable", info.accessibility.keyboardFocusable ? "true" : "false"],
    ];
    for (const [label, value] of a11yRows) {
      const row = document.createElement("div");
      row.className = "par-inspector-row";
      const key = document.createElement("span");
      key.className = "par-inspector-key";
      key.textContent = label;
      const val = document.createElement("span");
      val.className = "par-inspector-value";
      val.textContent = value;
      val.title = value;
      row.append(key, val);
      a11y.append(row);
    }
    card.append(a11y);
  }

  function positionCard(mapped) {
    const card = state.card;
    if (!card || !mapped) return;
    card.hidden = false;
    const margin = 8;
    const cardWidth = card.offsetWidth || 240;
    const cardHeight = card.offsetHeight || 160;
    let left = mapped.left;
    let top = mapped.top + mapped.height + margin;
    if (left + cardWidth > window.innerWidth - margin) left = window.innerWidth - cardWidth - margin;
    if (left < margin) left = margin;
    if (top + cardHeight > window.innerHeight - margin) {
      const above = mapped.top - cardHeight - margin;
      top = above >= margin ? above : Math.max(margin, window.innerHeight - cardHeight - margin);
    }
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
  }

  function showTarget(el) {
    if (!el || !el.isConnected) return;
    const info = describeElement(el);
    if (!info) return;
    const mapped = positionBox(el);
    renderCard(info);
    positionCard(mapped);
  }

  function updateGeometry() {
    if (!state.active) return;
    const el = state.commentEl || state.hovered;
    if (!el || !el.isConnected) {
      hideHighlight();
      return;
    }
    const mapped = positionBox(el);
    if (state.popoverOpen) {
      if (state.card) state.card.hidden = true;
      positionPopover(mapped);
    } else {
      positionCard(mapped);
    }
  }

  function positionPopover(mapped) {
    const popover = state.popover;
    if (!popover || !mapped) return;
    const margin = 8;
    const width = popover.offsetWidth || 300;
    const height = popover.offsetHeight || 140;
    let left = mapped.left;
    let top = mapped.top + mapped.height + margin;
    if (left + width > window.innerWidth - margin) left = window.innerWidth - width - margin;
    if (left < margin) left = margin;
    if (top + height > window.innerHeight - margin) {
      const above = mapped.top - height - margin;
      top = above >= margin ? above : Math.max(margin, window.innerHeight - height - margin);
    }
    popover.style.left = `${left}px`;
    popover.style.top = `${top}px`;
  }

  // --------------------------------------------------------------- behavior

  function pickElement(target) {
    if (!target) return null;
    if (typeof target.closest === "function") return target.closest("*");
    return target.parentElement || null;
  }

  function openPopover(el) {
    ensureLayer();
    state.commentEl = el;
    state.popoverOpen = true;
    if (state.card) state.card.hidden = true;
    state.popoverSelector.textContent = selectorFor(el);
    state.popoverInput.value = "";
    state.popover.hidden = false;
    const mapped = screenRectFor(el);
    positionBox(el);
    positionPopover(mapped);
    state.popoverInput.focus();
  }

  function closePopover() {
    state.popoverOpen = false;
    state.commentEl = null;
    if (state.popover) state.popover.hidden = true;
  }

  function attachDocListeners(doc) {
    const win = doc.defaultView;
    if (!win) return;
    const add = (target, type, handler, options) => {
      target.addEventListener(type, handler, options);
      state.listeners.push(() => target.removeEventListener(type, handler, options));
    };
    add(doc, "pointermove", onPointerMove, true);
    add(doc, "pointerdown", onPointerDown, true);
    add(doc, "click", onClick, true);
    add(doc, "mouseout", onMouseOut, true);
    add(win, "scroll", updateGeometry, true);
    add(win, "resize", updateGeometry, true);
    add(doc, "keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        handleEscape();
      }
    }, true);
  }

  function detachDocListeners() {
    for (const off of state.listeners) {
      try {
        off();
      } catch (error) {
        // Listener target already detached with the document.
      }
    }
    state.listeners = [];
  }

  function onPointerMove(event) {
    if (!state.active || state.popoverOpen) return;
    if (event.pointerType === "touch") return;
    if (Date.now() - state.lastTouchAt < 600) return;
    const el = pickElement(event.target);
    if (!el || el === state.hovered) return;
    state.hovered = el;
    showTarget(el);
  }

  function onPointerDown(event) {
    if (!state.active) return;
    if (event.pointerType === "mouse") {
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    state.lastTouchAt = Date.now();
    const el = pickElement(event.target);
    if (!el) return;
    if (state.popoverOpen) {
      closePopover();
      state.touchArmed = el;
      state.hovered = el;
      showTarget(el);
      return;
    }
    if (state.touchArmed === el) {
      state.hovered = el;
      showTarget(el);
      openPopover(el);
    } else {
      state.touchArmed = el;
      state.hovered = el;
      showTarget(el);
    }
  }

  function onClick(event) {
    if (!state.active) return;
    event.preventDefault();
    event.stopPropagation();
    if (typeof event.stopImmediatePropagation === "function") event.stopImmediatePropagation();
    if (Date.now() - state.lastTouchAt < 600) return;
    if (state.popoverOpen) closePopover();
    const el = pickElement(event.target);
    if (!el) return;
    state.hovered = el;
    showTarget(el);
    openPopover(el);
  }

  function onMouseOut(event) {
    if (!state.active || state.popoverOpen) return;
    if (event.relatedTarget) return;
    state.hovered = null;
    hideHighlight();
  }

  function handleEscape() {
    if (state.popoverOpen) {
      closePopover();
      return;
    }
    stop();
  }

  function submitComment() {
    const comment = (state.popoverInput?.value || "").trim();
    if (!comment) {
      toast(t("ยังไม่ได้พิมพ์คอมเมนต์"), "error");
      if (state.popoverInput) state.popoverInput.focus();
      return;
    }
    const el = state.commentEl || state.hovered;
    if (!el) return;
    const info = describeElement(el);
    if (!info) return;
    const provider = state.provider || {};
    const context = {
      source: "ui-inspector",
      tab: state.id || "",
      url: provider.getUrl ? provider.getUrl() || "" : "",
      device: deviceLabel(provider.getState, provider),
      ...info,
      comment,
      capturedAt: new Date().toISOString(),
    };
    if (window.PARComposer && typeof window.PARComposer.attachUiElement === "function") {
      window.PARComposer.attachUiElement(context);
    }
    try {
      document.dispatchEvent(new CustomEvent("par:ui-comment", { detail: context }));
    } catch (error) {
      // CustomEvent is available in all supported browsers; ignore in tests.
    }
    toast(t("แนบองค์ประกอบ UI เข้าแชทแล้ว"));
    const prompt = $("#prompt");
    if (prompt && typeof prompt.focus === "function") prompt.focus();
    closePopover();
    stop();
  }

  function onIframeLoad() {
    if (!state.active) return;
    const previousDoc = state.doc;
    const doc = getSameOriginDoc(state.iframe);
    if (!doc) return;
    if (doc === previousDoc) return;
    detachDocListeners();
    state.doc = doc;
    state.cursorStyle = doc.getElementById("par-inspector-cursor");
    state.hovered = null;
    state.touchArmed = null;
    hideHighlight();
    ensureCursorStyle();
    attachDocListeners(doc);
  }

  function onParentChange() {
    if (!state.active) return;
    if (state.raf) cancelAnimationFrame(state.raf);
    state.raf = requestAnimationFrame(() => {
      state.raf = 0;
      updateGeometry();
    });
  }

  function getSameOriginDoc(iframe) {
    if (!iframe) return null;
    try {
      const doc = iframe.contentDocument;
      if (doc && doc.documentElement) return doc;
    } catch (error) {
      return null;
    }
    return null;
  }

  function register(id, provider) {
    providers[id] = provider;
  }

  function resolvePreviewTarget(provider) {
    const iframe = provider.getIframe ? provider.getIframe() : null;
    if (!iframe || iframe.id !== "preview-app-iframe") return iframe;
    if (provider.getUrl && provider.getUrl()) return iframe;
    const content = document.getElementById("preview-content");
    const frame = document.getElementById("preview-iframe");
    return content && !content.hidden && frame ? frame : iframe;
  }

  function start(id) {
    const provider = providers[id];
    if (!provider) return false;
    if (state.active) stop();
    const iframe = id === "preview" ? resolvePreviewTarget(provider) : provider.getIframe ? provider.getIframe() : null;
    const doc = getSameOriginDoc(iframe);
    if (!doc) {
      toast(t("ตรวจสอบได้เฉพาะหน้า same-origin หรือ localhost ที่ผ่าน proxy"), "error");
      if (provider.onStop) provider.onStop();
      return false;
    }
    ensureLayer();
    state.active = true;
    state.id = id;
    state.provider = provider;
    state.iframe = iframe;
    state.doc = doc;
    state.hovered = null;
    state.commentEl = null;
    state.touchArmed = null;
    state.popoverOpen = false;
    state.popover.hidden = true;
    state.box.hidden = true;
    state.card.hidden = true;
    ensureCursorStyle();
    attachDocListeners(doc);
    iframe.addEventListener("load", onIframeLoad);
    window.addEventListener("resize", onParentChange);
    window.addEventListener("scroll", onParentChange, true);
    document.addEventListener("par:preview-viewport-change", onParentChange);
    document.addEventListener("keydown", onParentKeydown, true);
    return true;
  }

  function onParentKeydown(event) {
    if (!state.active) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      if (typeof event.stopImmediatePropagation === "function") event.stopImmediatePropagation();
      handleEscape();
    }
  }

  function stop() {
    if (!state.active) return;
    const provider = state.provider;
    detachDocListeners();
    removeCursorStyle();
    if (state.iframe) state.iframe.removeEventListener("load", onIframeLoad);
    window.removeEventListener("resize", onParentChange);
    window.removeEventListener("scroll", onParentChange, true);
    document.removeEventListener("par:preview-viewport-change", onParentChange);
    document.removeEventListener("keydown", onParentKeydown, true);
    hideHighlight();
    closePopover();
    state.active = false;
    state.id = null;
    state.provider = null;
    state.iframe = null;
    state.doc = null;
    state.hovered = null;
    state.touchArmed = null;
    if (provider && typeof provider.onStop === "function") provider.onStop();
  }

  window.PARInspector = {
    register,
    start,
    stop,
    isActive: () => state.active,
    activeId: () => state.id,
    describeElement,
    selectorFor,
    domPath,
    rgbToHex,
    accessibleName,
    implicitRole,
    keyboardFocusable,
    formatNumber,
    _internal: state,
  };
})();
