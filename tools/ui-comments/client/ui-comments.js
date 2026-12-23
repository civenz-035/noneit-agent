/* ui-comments element inspector: drop into any page with
 *   <script src="http://127.0.0.1:43117/widget.js"></script>
 * Click the launcher (bottom right), click any element, type a comment, "Attach to chat".
 * The comment is POSTed to the local bridge and exposed to agents via MCP or CLI.
 */
(function () {
  "use strict";
  if (window.UIComments && window.UIComments.__loaded) return;

  const SCRIPT = document.currentScript;
  const BRIDGE = (function () {
    if (window.UI_COMMENTS_BRIDGE) return String(window.UI_COMMENTS_BRIDGE).replace(/\/$/, "");
    try {
      if (SCRIPT && SCRIPT.src) return new URL(SCRIPT.src).origin;
    } catch (_) {}
    return "http://127.0.0.1:43117";
  })();
  const NO_LAUNCHER = SCRIPT && SCRIPT.hasAttribute("data-no-launcher");

  const MAX_TEXT = 200;
  const state = { active: false, target: null, overlay: null, popover: null, toast: null, savedTitle: null };

  const el = (tag, style, text) => {
    const node = document.createElement(tag);
    if (style) node.style.cssText = style;
    if (text) node.textContent = text;
    return node;
  };

  function inShadow(e) {
    return !!(e && e.target && state.overlay && state.overlay.contains(e.target));
  }

  function describe(node) {
    if (!node || node === document.documentElement || node === document.body) return "";
    const tag = node.tagName.toLowerCase();
    if (node.id) return "#" + node.id;
    const classes = (node.getAttribute("class") || "").trim().split(/\s+/).filter(Boolean).slice(0, 2);
    return tag + classes.map((c) => "." + c).join("");
  }

  function cssSelector(node) {
    if (!node || node.nodeType !== 1) return "";
    if (node.id) {
      try {
        if (document.querySelectorAll("#" + CSS.escape(node.id)).length === 1) return "#" + node.id;
      } catch (_) {}
    }
    const parts = [];
    let current = node;
    while (current && current.nodeType === 1 && current !== document.body && current !== document.documentElement) {
      let part = current.tagName.toLowerCase();
      if (current.id) {
        try {
          if (document.querySelectorAll("#" + CSS.escape(current.id)).length === 1) {
            parts.unshift("#" + current.id);
            break;
          }
        } catch (_) {}
      }
      const cls = (current.getAttribute("class") || "").trim().split(/\s+/).filter(Boolean)[0];
      if (cls) part += "." + CSS.escape(cls);
      const parent = current.parentElement;
      if (parent) {
        const same = Array.prototype.filter.call(parent.children, (child) => child.tagName === current.tagName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(current) + 1})`;
      }
      parts.unshift(part);
      current = current.parentElement;
    }
    return parts.join(" > ");
  }

  function nodePath(node) {
    const parts = [];
    let current = node;
    while (current && current.nodeType === 1 && current !== document.body) {
      parts.unshift(describe(current));
      current = current.parentElement;
    }
    return parts.join(" > ");
  }

  function accessibleInfo(node) {
    let current = node;
    while (current && current.nodeType === 1) {
      const label = current.getAttribute("aria-label");
      const role = current.getAttribute("role");
      const alt = current.tagName === "IMG" && current.getAttribute("alt");
      const tag = current.tagName.toLowerCase();
      const focusable = tag === "a" && current.hasAttribute("href") || ["button", "input", "select", "textarea"].includes(tag) || current.hasAttribute("tabindex");
      if (label || role || alt || focusable) {
        return { name: String(label || alt || "").slice(0, 120), role: role || (alt ? "img" : ""), keyboardFocusable: !!focusable };
      }
      current = current.parentElement;
    }
    return { name: "", role: "", keyboardFocusable: false };
  }

  function buildContext(node, comment) {
    const rect = node.getBoundingClientRect();
    const cs = window.getComputedStyle(node);
    const classes = (node.getAttribute("class") || "").trim().split(/\s+/).filter(Boolean).slice(0, 20);
    return {
      source: "ui-comments",
      page: (document.title || "").slice(0, 200),
      url: location.href,
      device: `${window.innerWidth}x${window.innerHeight}`,
      selector: cssSelector(node),
      path: nodePath(node),
      tag: node.tagName.toLowerCase(),
      id: node.id || "",
      classes,
      text: (node.innerText || node.textContent || "").trim().replace(/\s+/g, " ").slice(0, MAX_TEXT),
      rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      styles: {
        color: cs.color,
        backgroundColor: cs.backgroundColor,
        fontSize: cs.fontSize,
        fontFamily: cs.fontFamily,
        padding: cs.padding,
      },
      accessibility: accessibleInfo(node),
      comment,
      capturedAt: new Date().toISOString(),
    };
  }

  function ensureOverlay() {
    if (state.overlay) return state.overlay;
    const root = el("div", "position:fixed;inset:0;z-index:2147483000;pointer-events:none;");
    const box = el(
      "div",
      "position:fixed;display:none;border:2px solid #2563eb;background:rgba(37,99,235,.12);border-radius:4px;box-shadow:0 0 0 1px rgba(255,255,255,.6);pointer-events:none;transition:all .06s ease;"
    );
    const label = el(
      "div",
      "position:fixed;display:none;background:#111827;color:#fff;font:600 11px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;padding:3px 6px;border-radius:4px;pointer-events:none;max-width:70vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
    );
    root.appendChild(box);
    root.appendChild(label);
    (document.body || document.documentElement).appendChild(root);
    state.overlay = root;
    state.overlay.__box = box;
    state.overlay.__label = label;
    return root;
  }

  function moveHighlight(node) {
    ensureOverlay();
    const box = state.overlay.__box;
    const label = state.overlay.__label;
    if (!node || node === document.documentElement || node === document.body) {
      box.style.display = "none";
      label.style.display = "none";
      return;
    }
    const rect = node.getBoundingClientRect();
    box.style.display = "block";
    box.style.left = rect.left + "px";
    box.style.top = rect.top + "px";
    box.style.width = rect.width + "px";
    box.style.height = rect.height + "px";
    label.style.display = "block";
    label.textContent = describe(node) + ` · ${Math.round(rect.width)}×${Math.round(rect.height)}`;
    const top = rect.top > 24 ? rect.top - 22 : rect.bottom + 4;
    label.style.left = Math.max(4, rect.left) + "px";
    label.style.top = top + "px";
    label.style.maxWidth = Math.max(80, window.innerWidth - Math.max(4, rect.left) - 8) + "px";
  }

  function toast(message, tone) {
    if (!state.toast) {
      const node = el(
        "div",
        "position:fixed;right:16px;bottom:72px;z-index:2147483100;background:#111827;color:#fff;font:500 13px/1.4 system-ui,sans-serif;padding:8px 12px;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.25);opacity:0;transition:opacity .15s;pointer-events:none;max-width:320px;"
      );
      document.body.appendChild(node);
      state.toast = node;
    }
    const node = state.toast;
    node.style.background = tone === "error" ? "#b91c1c" : "#111827";
    node.textContent = message;
    node.style.opacity = "1";
    clearTimeout(node.__timer);
    node.__timer = setTimeout(() => {
      node.style.opacity = "0";
    }, 2600);
  }

  function closePopover() {
    if (state.popover) {
      state.popover.remove();
      state.popover = null;
    }
    if (state.savedTitle !== null) {
      document.title = state.savedTitle;
      state.savedTitle = null;
    }
  }

  function openPopover(node) {
    closePopover();
    const rect = node.getBoundingClientRect();
    const wrap = el(
      "div",
      "position:fixed;z-index:2147483050;width:min(320px,calc(100vw - 24px));background:#fff;color:#111827;border:1px solid #d1d5db;border-radius:10px;box-shadow:0 16px 40px rgba(0,0,0,.25);font:13px/1.45 system-ui,sans-serif;padding:10px;pointer-events:auto;"
    );
    wrap.setAttribute("data-ui-comments", "popover");
    wrap.addEventListener("pointerdown", (e) => e.stopPropagation());
    wrap.addEventListener("click", (e) => e.stopPropagation());

    const head = el("div", "display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;");
    const title = el("div", "font:600 12px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;color:#2563eb;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;", describe(node));
    const close = el("button", "border:0;background:transparent;color:#6b7280;font-size:16px;line-height:1;cursor:pointer;padding:2px 4px;", "×");
    close.type = "button";
    close.setAttribute("aria-label", "Close");
    close.addEventListener("click", stop);
    head.appendChild(title);
    head.appendChild(close);

    const textarea = el(
      "textarea",
      "width:100%;box-sizing:border-box;min-height:72px;resize:vertical;border:1px solid #d1d5db;border-radius:6px;padding:8px;font:13px/1.4 system-ui,sans-serif;color:#111827;background:#fff;outline:none;"
    );
    textarea.placeholder = "What should change on this element?";
    textarea.setAttribute("aria-label", "Comment");

    const row = el("div", "display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:8px;");
    const hint = el("span", "font-size:11px;color:#6b7280;", "Esc to cancel");
    const actions = el("div", "display:flex;gap:6px;");
    const cancel = el("button", "border:1px solid #d1d5db;background:#fff;color:#374151;border-radius:6px;padding:6px 10px;font:500 12px system-ui,sans-serif;cursor:pointer;", "Cancel");
    cancel.type = "button";
    const attach = el("button", "border:0;background:#2563eb;color:#fff;border-radius:6px;padding:6px 10px;font:600 12px system-ui,sans-serif;cursor:pointer;", "Attach to chat");
    attach.type = "button";
    cancel.addEventListener("click", stop);
    attach.addEventListener("click", submit);
    actions.appendChild(cancel);
    actions.appendChild(attach);
    row.appendChild(hint);
    row.appendChild(actions);

    wrap.appendChild(head);
    wrap.appendChild(textarea);
    wrap.appendChild(row);

    const left = Math.min(Math.max(12, rect.left), window.innerWidth - 332);
    const spaceBelow = window.innerHeight - rect.bottom;
    const top = spaceBelow > 190 ? rect.bottom + 8 : Math.max(12, rect.top - 196);
    wrap.style.left = left + "px";
    wrap.style.top = Math.min(top, window.innerHeight - 180) + "px";

    (document.body || document.documentElement).appendChild(wrap);
    state.popover = wrap;
    state.savedTitle = document.title;
    textarea.focus();

    function stop() {
      closePopover();
      stopInspect();
    }

    async function submit() {
      const comment = textarea.value.trim();
      if (!comment) {
        textarea.style.borderColor = "#dc2626";
        textarea.focus();
        toast("Type a comment first", "error");
        return;
      }
      attach.disabled = true;
      const context = buildContext(node, comment);
      const ok = await send(context);
      closePopover();
      stopInspect();
      if (ok) toast(`Comment #${ok.id} sent to agent`);
      else toast("Bridge unreachable: copied JSON to clipboard", "error");
    }

    textarea.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        stop();
      } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        submit();
      }
    });
  }

  async function send(context) {
    try {
      const res = await fetch(BRIDGE + "/comments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(context),
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      return await res.json();
    } catch (_) {
      try {
        await navigator.clipboard.writeText(JSON.stringify(context, null, 2));
      } catch (__) {}
      return null;
    }
  }

  function onMove(e) {
    if (!state.active || state.popover) return;
    const node = e.target;
    if (!node || node.nodeType !== 1 || inShadow(e)) return;
    state.target = node;
    moveHighlight(node);
  }

  function onClick(e) {
    if (!state.active || state.popover) return;
    if (inShadow(e)) return;
    const node = e.target;
    if (!node || node.nodeType !== 1) return;
    e.preventDefault();
    e.stopPropagation();
    state.target = node;
    moveHighlight(node);
    openPopover(node);
  }

  function onKey(e) {
    if (e.key === "Escape" && state.active) {
      if (state.popover) closePopover();
      else stopInspect();
    }
  }

  function startInspect() {
    if (state.active) return;
    state.active = true;
    document.documentElement.style.cursor = "crosshair";
    document.addEventListener("pointermove", onMove, true);
    document.addEventListener("click", onClick, true);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onScroll, true);
  }

  function stopInspect() {
    state.active = false;
    document.documentElement.style.cursor = "";
    document.removeEventListener("pointermove", onMove, true);
    document.removeEventListener("click", onClick, true);
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("scroll", onScroll, true);
    if (state.overlay) {
      state.overlay.__box.style.display = "none";
      state.overlay.__label.style.display = "none";
    }
    updateLauncher();
  }

  function onScroll() {
    if (state.target) moveHighlight(state.target);
  }

  let launcher = null;
  function ensureLauncher() {
    if (launcher) return launcher;
    const btn = el(
      "button",
      "position:fixed;right:16px;bottom:16px;z-index:2147483060;border:1px solid #d1d5db;background:#fff;color:#111827;border-radius:999px;padding:8px 14px;font:600 13px/1 system-ui,sans-serif;box-shadow:0 6px 20px rgba(0,0,0,.18);cursor:pointer;",
      "Comment UI"
    );
    btn.type = "button";
    btn.title = "Click any element on this page to comment on it (Alt+Shift+C)";
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.active) stopInspect();
      else startInspect();
    });
    document.body.appendChild(btn);
    launcher = btn;
    return btn;
  }

  function updateLauncher() {
    if (!launcher) return;
    launcher.style.background = state.active ? "#2563eb" : "#fff";
    launcher.style.color = state.active ? "#fff" : "#111827";
    launcher.textContent = state.active ? "Cancel comment" : "Comment UI";
  }

  function toggle() {
    if (state.active) stopInspect();
    else startInspect();
    updateLauncher();
  }

  document.addEventListener("keydown", (e) => {
    if (e.altKey && e.shiftKey && (e.key === "C" || e.key === "c")) {
      e.preventDefault();
      toggle();
    }
  });

  const api = { __loaded: true, start: () => { startInspect(); updateLauncher(); }, stop: stopInspect, toggle, bridge: BRIDGE };
  window.UIComments = api;

  function mount() {
    if (!NO_LAUNCHER) {
      ensureLauncher();
      updateLauncher();
    }
  }
  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount);
})();
