/* Shared visual element inspector DOM helpers.
 * Classic script loaded before inspector.js.
 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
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


  function frameMetrics() {
    const iframe = state.iframe;
    const info = (state.provider && state.provider.getState && state.provider.getState()) || {};
    const iframeRect = info.frameRect || info.iframeRect || iframe.getBoundingClientRect();
    const deviceWidth = Number(info.deviceWidth) || 0;
    const deviceHeight = Number(info.deviceHeight) || 0;
    const rawScale = info.scale != null ? info.scale : info.scaleFactor;
    let scale = Number(rawScale);
    if (!(scale > 0)) {
      const widthScale = deviceWidth > 0 && iframeRect ? iframeRect.width / deviceWidth : 0;
      const heightScale = deviceHeight > 0 && iframeRect ? iframeRect.height / deviceHeight : 0;
      scale = widthScale > 0 ? widthScale : heightScale > 0 ? heightScale : 1;
    }
    return { iframeRect, scale, deviceWidth, deviceHeight };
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


  window.PARInspectorCore = {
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
  };
})();
