/* Workspace picker helpers: icons, DOM builders, labels, path utilities.
 * Classic script loaded before workspace_picker.js.
 */
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const ICONS = {
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>',
    server: '<rect x="4" y="4" width="16" height="7" rx="2"/><rect x="4" y="13" width="16" height="7" rx="2"/><path d="M8 7.5h.01M8 16.5h.01"/>',
    terminal: '<path d="m5 7 5 5-5 5M12 17h7"/>',
    "arrow-up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    home: '<path d="M4 11.5 12 5l8 6.5V19a1 1 0 0 1-1 1h-4.5v-5.5h-5V20H5a1 1 0 0 1-1-1z"/>',
    folder: '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5h3.6l2 2.2h7.4A2.5 2.5 0 0 1 21 9.7v7.8a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z" fill="currentColor" stroke="none"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.1 0l2-2A5 5 0 0 0 12 4l-1 1"/><path d="M14 11a5 5 0 0 0-7.1 0l-2 2A5 5 0 0 0 12 20l1-1"/>',
  };

  const ico = (name, cls = "") =>
    `<svg class="sws-ico${cls ? ` ${cls}` : ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;

  function iconEl(name, cls = "") {
    const span = document.createElement("span");
    span.className = `sws-icon${cls ? ` ${cls}` : ""}`;
    span.innerHTML = ico(name);
    return span;
  }


  function basename(rawPath) {
    const cleaned = String(rawPath || "").replace(/[\\/]+$/, "");
    if (!cleaned) return "";
    const parts = cleaned.split(/[\\/]/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : cleaned;
  }

  const targetSpecForNode = (node) => (!node || node.id === "local" ? "local" : `ssh:${node.id}`);
  const isNodeOnline = (n) => Boolean(n && (n.online === true || n.reachable === true));

  function el(tag, className, text, attrs) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    if (attrs) Object.assign(node, attrs);
    return node;
  }

  function formatAge(mtime) {
    const ts = Number(mtime);
    if (!Number.isFinite(ts) || ts <= 0) return "—";
    const sec = Math.max(0, Date.now() / 1000 - ts);
    if (sec < 60) return t("ตอนนี้");
    if (sec < 3600) return `${Math.floor(sec / 60)}m`;
    if (sec < 86400) return `${Math.floor(sec / 3600)}h`;
    if (sec < 86400 * 7) return `${Math.floor(sec / 86400)}d`;
    if (sec < 86400 * 30) return `${Math.floor(sec / (86400 * 7))}w`;
    if (sec < 86400 * 365) return `${Math.floor(sec / (86400 * 30))}mo`;
    return `${Math.floor(sec / (86400 * 365))}y`;
  }

  function formatPillLabel(ws, effective) {
    const active = ws || effective;
    if (!active || !active.root) return { label: "Local · default", title: "Default workspace", isRemote: false };
    const folder = basename(active.root) || active.root;
    if (active.kind === "ssh" && active.node) {
      return {
        label: active.node,
        title: active.display_uri || `ssh://${active.node}:${active.root}`,
        isRemote: true,
      };
    }
    return { label: `Local · ${folder}`, title: active.display_uri || active.root, isRemote: false };
  }

  window.PARWorkspacePickerCore = {
    $,
    t,
    ICONS,
    ico,
    iconEl,
    basename,
    targetSpecForNode,
    isNodeOnline,
    el,
    formatAge,
    formatPillLabel,
  };
})();
