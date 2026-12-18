/* Shared visual element inspector for Preview and Browser tabs.
 * Classic script loaded before preview_app.js, browser.js and app.js.
 * Tabs register a provider ({ getIframe, getState, getUrl, onStop }) and call
 * PARInspector.start(id) / stop(). Inspects same-origin iframe documents
 * (including loopback pages served through the local browser proxy).
 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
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

  // ------------------------------------------------------------ pure helpers

  function cssEscape(el, value) {
    const win = el && el.ownerDocument && el.ownerDocument.defaultView;
    const CSSApi = (win && win.CSS) || (typeof CSS !== "undefined" ? CSS : null);
    if (CSSApi && typeof CSSApi.escape === "function") return CSSApi.escape(String(value));
    return String(value).replace(/[^a-zA-Z0-9_-]/g, "\\$&");
  }

  function selectorFor(el) {
    if (!el || el.nodeType !== 1) return "";
    const tag = el.tagName.toLowerCase();
    let sel = tag;
    if (el.id) {
      sel += "#" + cssEscape(el, el.id);
    } else if (el.classList && el.classList.length) {
      const classes = Array.from(el.classList).slice(0, 2);
      sel += "." + classes.map((name) => cssEscape(el, name)).join(".");
    }
    return sel;
  }

  function domPath(el) {
    if (!el || el.nodeType !== 1) return "";
    const parts = [];
    let cur = el;
    const rootEl = el.ownerDocument ? el.ownerDocument.documentElement : null;
    while (cur && cur.nodeType === 1 && cur !== rootEl) {
      const tag = cur.tagName.toLowerCase();
      const parent = cur.parentElement;
      if (!parent) {
        parts.unshift(tag);
        break;
      }
      const siblings = Array.from(parent.children).filter((child) => child.tagName === cur.tagName);
      const index = siblings.indexOf(cur) + 1;
      parts.unshift(siblings.length > 1 ? `${tag}:nth-of-type(${index})` : tag);
      cur = parent;
    }
    return parts.join(" > ");
  }

  function rgbToHex(value) {
    const text = String(value || "").trim();
    if (!text || text === "transparent") return "transparent";
    if (text.startsWith("#")) return text.toLowerCase();
    const match = /^rgba?\(\s*([\d.]+%?)[,\s]+([\d.]+%?)[,\s]+([\d.]+%?)(?:[\s,/]+([\d.]+%?))?\s*\)$/i.exec(text);
    if (!match) return text;
    const channel = (part) => {
      const n = part.endsWith("%") ? (parseFloat(part) / 100) * 255 : parseFloat(part);
      return Math.max(0, Math.min(255, Math.round(n)));
    };
    const toHex = (n) => n.toString(16).padStart(2, "0");
    const r = channel(match[1]);
    const g = channel(match[2]);
    const b = channel(match[3]);
    let alpha = 1;
    if (match[4] !== undefined) {
      alpha = match[4].endsWith("%") ? parseFloat(match[4]) / 100 : parseFloat(match[4]);
    }
    if (alpha <= 0) return "transparent";
    if (alpha < 1) return `#${toHex(r)}${toHex(g)}${toHex(b)}${toHex(Math.round(alpha * 255))}`;
    return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
  }

  function normalizeText(value, max) {
    const clean = String(value || "").replace(/\s+/g, " ").trim();
    if (max && clean.length > max) return clean.slice(0, max - 1) + "…";
    return clean;
  }

  function accessibleName(el) {
    if (!el || el.nodeType !== 1) return "";
    const doc = el.ownerDocument;
    const attr = (name) => normalizeText(el.getAttribute(name), 60);
    if (el.hasAttribute("aria-label")) {
      const label = attr("aria-label");
      if (label) return label;
    }
    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      const text = normalizeText(
        labelledBy
          .split(/\s+/)
          .map((id) => {
            const node = doc.getElementById(id);
            return node ? node.textContent : "";
          })
          .join(" "),
        60
      );
      if (text) return text;
    }
    if (el.id) {
      const label = doc.querySelector(`label[for="${cssEscape(el, el.id)}"]`);
      if (label) {
        const text = normalizeText(label.textContent, 60);
        if (text) return text;
      }
    }
    for (const name of ["alt", "title", "placeholder"]) {
      const text = attr(name);
      if (text) return text;
    }
    const wrappingLabel = el.closest && el.closest("label");
    if (wrappingLabel) {
      const text = normalizeText(wrappingLabel.textContent, 60);
      if (text) return text;
    }
    const text = normalizeText(el.textContent, 60);
    if (text) return text;
    return "—";
  }

  function implicitRole(el) {
    if (!el || el.nodeType !== 1) return "";
    const explicit = normalizeText(el.getAttribute("role"), 40);
    if (explicit) return explicit.split(/\s+/)[0];
    const tag = el.tagName.toLowerCase();
    if (tag === "a" || tag === "area") return el.hasAttribute("href") ? "link" : "generic";
    if (tag === "button") return "button";
    if (tag === "input") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["button", "submit", "reset", "image"].includes(type)) return "button";
      if (type === "checkbox") return "checkbox";
      if (type === "radio") return "radio";
      if (type === "range") return "slider";
      if (type === "number") return "spinbutton";
      if (type === "search") return "searchbox";
      if (type === "hidden") return "generic";
      return "textbox";
    }
    if (tag === "select") return el.multiple ? "listbox" : "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "img") return el.getAttribute("alt") === "" ? "presentation" : "img";
    if (/^h[1-6]$/.test(tag)) return "heading";
    if (tag === "nav") return "navigation";
    if (tag === "main") return "main";
    if (tag === "header") return "banner";
    if (tag === "footer") return "contentinfo";
    if (tag === "aside") return "complementary";
    if (tag === "form") return "form";
    if (tag === "section") return "region";
    if (tag === "article") return "article";
    if (tag === "ul" || tag === "ol") return "list";
    if (tag === "li") return "listitem";
    if (tag === "table") return "table";
    if (tag === "tr") return "row";
    if (tag === "td") return "cell";
    if (tag === "th") return "columnheader";
    if (tag === "dialog") return "dialog";
    if (tag === "p") return "paragraph";
    return tag;
  }

  function keyboardFocusable(el) {
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName.toLowerCase();
    if (el.disabled === true) return false;
    const tabindex = el.getAttribute("tabindex");
    if (tabindex !== null && tabindex !== "") return Number(tabindex) >= 0;
    if (tag === "a" || tag === "area") return el.hasAttribute("href");
    if (tag === "button" || tag === "select" || tag === "textarea") return true;
    if (tag === "input") return (el.getAttribute("type") || "").toLowerCase() !== "hidden";
    if (el.isContentEditable) return true;
    return false;
  }

  function round2(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return 0;
    return Math.round(n * 100) / 100;
  }

  function formatNumber(value) {
    const rounded = round2(value);
    return Number.isInteger(rounded) ? String(rounded) : String(rounded).replace(/0+$/, "");
  }

  function snippetText(el) {
    if (!el) return "";
    const aria = el.getAttribute && el.getAttribute("aria-label");
    if (aria) return normalizeText(aria, 80);
    return normalizeText(el.textContent, 80);
  }

  function describeElement(el) {
    if (!el || el.nodeType !== 1) return null;
    const win = el.ownerDocument.defaultView;
    const rect = el.getBoundingClientRect();
    const cs = win.getComputedStyle(el);
    const family = String(cs.fontFamily || "")
      .split(",")[0]
      .trim()
      .replace(/^["']|["']$/g, "");
    const padding = `${cs.paddingTop} ${cs.paddingRight} ${cs.paddingBottom} ${cs.paddingLeft}`;
    return {
      selector: selectorFor(el),
      path: domPath(el),
      tag: el.tagName.toLowerCase(),
      id: el.id || "",
      classes: el.classList ? Array.from(el.classList) : [],
      text: snippetText(el),
      rect: {
        x: round2(rect.x),
        y: round2(rect.y),
        width: round2(rect.width),
        height: round2(rect.height),
      },
      styles: {
        color: rgbToHex(cs.color),
        backgroundColor: rgbToHex(cs.backgroundColor),
        fontSize: cs.fontSize,
        fontFamily: family,
        padding,
      },
      accessibility: {
        name: accessibleName(el),
        role: implicitRole(el),
        keyboardFocusable: keyboardFocusable(el),
      },
    };
  }

  function deviceLabel(getState, provider) {
    const info = (typeof getState === "function" ? getState() : null) || {};
    const name = info.device || "desktop";
    const width = Math.round(info.deviceWidth || 0);
    const height = Math.round(info.deviceHeight || 0);
    if (width && height) return `${name} ${width}×${height}`;
    return name;
  }

  // --------------------------------------------------------------- UI layer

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

  function frameMetrics() {
    const iframe = state.iframe;
    const info = (state.provider && state.provider.getState && state.provider.getState()) || {};
    const iframeRect = info.frameRect || info.iframeRect || iframe.getBoundingClientRect();
    const rawScale = info.scale != null ? info.scale : info.scaleFactor;
    const scale = Number(rawScale) > 0 ? Number(rawScale) : 1;
    return { iframeRect, scale };
  }

  function screenRectFor(el) {
    const rect = el.getBoundingClientRect();
    const { iframeRect, scale } = frameMetrics();
    return {
      raw: rect,
      left: iframeRect.left + rect.left * scale,
      top: iframeRect.top + rect.top * scale,
      width: rect.width * scale,
      height: rect.height * scale,
    };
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

  function start(id) {
    const provider = providers[id];
    if (!provider) return false;
    if (state.active) stop();
    const iframe = provider.getIframe ? provider.getIframe() : null;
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
