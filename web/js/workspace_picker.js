/* Session Workspace & Node Picker UI (2-column split-pane modal).
 * Classic script exposing window.PARWorkspacePicker.
 *
 * Layout follows docs/workspace/ssh-server/ui_fix (tablet/desktop 5:7 split,
 * mobile stacked full-screen sheet). Icons are inline SVG so there is no CDN.
 */
(() => {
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

  const state = {
    sessionId: null,
    workspace: null,
    effective: null,
    nodes: [],
    nodeFilter: "",
    selectedTarget: "local",
    selectedNode: null,
    currentPath: "",
    parentPath: null,
    bookmarks: [],
    entries: [],
    loadingNodes: false,
    loadingBrowse: false,
    saving: false,
    browseError: "",
    browseErrorStage: "",
    getSessionId: () => state.sessionId,
    ensureSessionId: null,
    listeners: new Set(),
    abortController: null,
    requestToken: 0,
  };

  let pillEl = null;
  let modalEl = null;
  let bound = false;

  const fetchJson = (path, options) => fetch(path, { credentials: "same-origin", ...options });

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

  function renderPill() {
    if (!pillEl) return;
    const info = formatPillLabel(state.workspace, state.effective);
    pillEl.classList.toggle("is-remote", info.isRemote);
    pillEl.title = `${info.title} — ${t("คลิกเพื่อเปลี่ยนโฟลเดอร์ทำงาน")}`;
    const icon = pillEl.querySelector(".sws-pill-icon");
    const text = pillEl.querySelector(".sws-pill-text");
    if (icon) icon.textContent = info.isRemote ? "🌐" : "💻";
    if (text) text.textContent = info.label;
  }

  function mountPill() {
    if (pillEl) return;
    const topbar = $(".topbar");
    if (!topbar) return;
    const existing = $("#session-ws-pill");
    if (existing) {
      pillEl = existing;
      return;
    }
    const btn = el("button", "sws-pill");
    btn.id = "session-ws-pill";
    btn.type = "button";
    btn.setAttribute("aria-haspopup", "dialog");
    btn.append(el("span", "sws-pill-icon", "💻"), el("span", "sws-pill-text", "Local"));
    btn.addEventListener("click", () => open());
    const topbarLeft = $(".topbar-left");
    if (topbarLeft && topbarLeft.nextSibling) topbar.insertBefore(btn, topbarLeft.nextSibling);
    else topbar.appendChild(btn);
    pillEl = btn;
    renderPill();
  }

  function notifyChange(reason) {
    const detail = {
      sessionId: state.sessionId,
      workspace: state.workspace,
      effective: state.effective,
      reason: reason || "sync",
    };
    document.dispatchEvent(new CustomEvent("par:session-workspace-change", { detail }));
    state.listeners.forEach((cb) => {
      try {
        cb(detail);
      } catch (err) {
        console.error("[workspace_picker] listener failed", err);
      }
    });
  }

  async function refreshSessionWorkspace(sessionId) {
    if (!sessionId) {
      state.effective = null;
      state.workspace = null;
      renderPill();
      return;
    }
    try {
      const res = await fetchJson(`/api/agent/sessions/${encodeURIComponent(sessionId)}/workspace`);
      if (!res.ok) return;
      const data = await res.json();
      if (state.sessionId !== sessionId) return;
      state.workspace = data.workspace || null;
      state.effective = data.effective || null;
      renderPill();
    } catch {
      /* keep current pill label on transient failure */
    }
  }

  function ensureModal() {
    if (modalEl) return modalEl;
    const modal = el("div", "modal sws-modal");
    modal.id = "session-ws-modal";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="modal-card sws-card" role="dialog" aria-modal="true" aria-labelledby="sws-title">
        <header class="modal-head sws-head">
          <div class="sws-head-text">
            <h2 id="sws-title">${t("เลือกเครื่องและโฟลเดอร์ทำงาน")}</h2>
            <p>${t("ผูกโฟลเดอร์นี้กับเซสชันปัจจุบัน (ทั้งไฟล์และเทอร์มินัล)")}</p>
          </div>
          <button type="button" class="sws-close" id="sws-close" aria-label="${t("ปิด")}" title="${t("ปิด")}">${ico("close", "sws-ico-lg")}</button>
        </header>
        <div class="sws-body">
          <aside class="sws-pane-nodes">
            <div class="sws-section-head">
              <div class="sws-head-left">
                <span class="sws-head-icon">${ico("server")}</span>
                <h3 class="sws-label">${t("1. เลือกเครื่อง")}</h3>
              </div>
              <span class="sws-count-pill" id="sws-online-count"></span>
            </div>
            <div class="sws-node-tools">
              <div class="sws-search-wrap">
                <span class="sws-field-icon">${ico("search")}</span>
                <input class="sws-filter-input" id="sws-node-filter" type="search" placeholder="${t("ค้นหาเครื่อง…")}" aria-label="${t("ค้นหาเครื่อง…")}" autocomplete="off" />
              </div>
              <button type="button" class="sws-add-server" id="sws-add-server" title="${t("เพิ่มเซิร์ฟเวอร์ SSH ที่กำหนดเอง")}">
                ${ico("plus", "sws-ico-sm")}<span>${t("เพิ่มเซิร์ฟเวอร์")}</span>
              </button>
            </div>
            <div class="sws-node-list" id="sws-node-grid"></div>
          </aside>
          <section class="sws-pane-browse">
            <div class="sws-bm-block">
              <h3 class="sws-label">${t("2. ทางลัดโฟลเดอร์")}</h3>
              <div class="sws-bookmarks" id="sws-bookmarks"></div>
            </div>
            <div class="sws-browse-section">
              <div class="sws-section-head">
                <h3 class="sws-label">${t("3. เลือกโฟลเดอร์")}</h3>
                <span class="sws-dir-count" id="sws-dir-count"></span>
              </div>
              <div class="sws-path-row">
                <div class="sws-path-wrap">
                  <span class="sws-field-icon">${ico("terminal")}</span>
                  <input class="sws-path-input" id="sws-path-input" type="text" placeholder="${t("เช่น /srv/app หรือ ~")}" aria-label="${t("โฟลเดอร์ทำงาน")}" autocomplete="off" />
                </div>
                <button type="button" class="sws-btn" id="sws-go">${t("ไป")}</button>
                <button type="button" class="sws-btn" id="sws-up">${ico("arrow-up", "sws-ico-sm")}<span>${t("ขึ้น")}</span></button>
              </div>
              <div class="sws-dir-table-wrap">
                <div class="sws-dir-head">
                  <span>${t("ชื่อ")}</span>
                  <span class="sws-col-items">${t("รายการ")}</span>
                  <span class="sws-col-mod">${t("แก้ไข")}</span>
                </div>
                <div class="sws-dir-list" id="sws-dir-list"></div>
              </div>
            </div>
          </section>
        </div>
        <footer class="modal-foot sws-foot">
          <div class="sws-foot-left">
            <div class="sws-binding" title="${t("เชื่อมต่อเป้าหมาย:")}" aria-label="${t("เชื่อมต่อเป้าหมาย:")}">
              <span class="sws-binding-icon">${ico("link", "sws-ico-sm")}</span>
              <code class="sws-binding-code" id="sws-binding-code">local</code>
            </div>
            <span class="sws-error" id="sws-error" role="alert"></span>
          </div>
          <div class="sws-actions">
            <button type="button" class="sws-btn" id="sws-reset">${t("รีเซ็ตเป็นค่าเริ่มต้น")}</button>
            <button type="button" class="sws-btn sws-btn-primary" id="sws-confirm">${t("ใช้โฟลเดอร์นี้")}</button>
          </div>
        </footer>
      </div>`;

    const q = (sel) => modal.querySelector(sel);
    const filterInput = q("#sws-node-filter");
    filterInput.addEventListener("input", () => {
      state.nodeFilter = filterInput.value.trim().toLowerCase();
      renderNodes();
    });
    const pathInput = q("#sws-path-input");
    pathInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        browsePath(pathInput.value.trim());
      }
    });
    pathInput.addEventListener("input", renderBindingPreview);
    q("#sws-close").addEventListener("click", close);
    q("#sws-add-server").addEventListener("click", () => {
      close();
      if (window.PARSettingsNodes) window.PARSettingsNodes.openAdd();
    });
    q("#sws-go").addEventListener("click", () => browsePath(pathInput.value.trim()));
    q("#sws-up").addEventListener("click", () => state.parentPath && browsePath(state.parentPath));
    q("#sws-reset").addEventListener("click", resetWorkspace);
    q("#sws-confirm").addEventListener("click", saveWorkspace);
    modal.addEventListener("click", (event) => {
      if (event.target === modal) close();
    });
    document.body.appendChild(modal);
    modalEl = modal;
    return modal;
  }

  function setError(message) {
    const node = $("#sws-error");
    if (node) node.textContent = message || "";
  }

  function renderBindingPreview() {
    const code = $("#sws-binding-code");
    if (!code) return;
    const node = state.selectedNode;
    const isLocal = state.selectedTarget === "local" || !node || node.id === "local";
    const pathVal = ($("#sws-path-input")?.value || state.currentPath || "").trim() || "~";
    code.textContent = isLocal ? `local:${pathVal}` : `${node.id}:${pathVal}`;
  }

  function renderNodes() {
    const grid = $("#sws-node-grid");
    const onlineBadge = $("#sws-online-count");
    const total = state.nodes.length;
    const onlineCount = state.nodes.filter(isNodeOnline).length;
    if (onlineBadge) {
      onlineBadge.textContent = total ? t("{online}/{total} online", { online: onlineCount, total }) : "";
    }
    renderBindingPreview();
    if (!grid) return;
    grid.replaceChildren();
    if (state.loadingNodes) {
      grid.appendChild(el("span", "sws-empty-note", t("กำลังค้นหาเครื่อง…")));
      return;
    }
    const q = state.nodeFilter;
    const filtered = !q ? state.nodes : state.nodes.filter((n) =>
      [n.id, n.host, n.platform, n.role, ...(n.aliases || [])].filter(Boolean).join(" ").toLowerCase().includes(q)
    );
    if (!filtered.length) return void grid.appendChild(el("span", "sws-empty-note", t("ไม่พบเครื่องที่ใช้งานได้")));
    for (const node of filtered) {
      const isSelected = state.selectedTarget === targetSpecForNode(node);
      const offline = node.reachable === false;
      const statusCls = node.reachable === true ? " is-online" : offline ? " is-offline" : "";
      const card = el("button", `sws-node-card${isSelected ? " is-selected" : ""}${offline ? " is-offline" : ""}`, undefined, { type: "button" });
      if (offline) {
        card.disabled = true;
        card.setAttribute("aria-disabled", "true");
      }
      const top = el("div", "sws-node-top");
      const idWrap = el("div", "sws-node-id");
      idWrap.append(el("span", `sws-dot${statusCls}`), el("span", "sws-node-name", node.id === "local" ? t("เครื่องนี้ (Local)") : node.id));
      top.appendChild(idWrap);
      if (isSelected) top.appendChild(el("span", "sws-active-badge", t("ใช้งานอยู่")));
      const meta = el("div", "sws-node-meta");
      const metaLeft = el("div", "sws-meta-left");
      const proto = node.id === "local" ? "local" : "ssh";
      const sub = node.id === "local" ? "" : String(node.platform || node.role || "").trim();
      metaLeft.appendChild(el("span", "sws-tag", sub ? `${proto} · ${sub}` : proto));
      meta.appendChild(metaLeft);
      if (node.reachable !== undefined) {
        meta.appendChild(el("span", `sws-status-text${statusCls}`, t(node.reachable ? "online" : "offline")));
      }
      card.append(top, meta);
      if (!offline) card.addEventListener("click", () => selectNode(node));
      grid.appendChild(card);
    }
  }

  function renderBookmarks() {
    const row = $("#sws-bookmarks");
    if (!row) return;
    row.replaceChildren();
    if (!state.bookmarks.length) {
      row.appendChild(el("span", "sws-empty-note", t("ไม่มีทางลัด")));
      return;
    }
    for (const bm of state.bookmarks) {
      const isCurrent = state.currentPath && bm.path && state.currentPath === bm.path;
      const isHome = /home|บ้าน/i.test(bm.label || "") || /^(~|\/home\/?$|\/root$|[A-Za-z]:\\?$)/.test(String(bm.path || ""));
      const btn = el("button", `sws-bm-btn${isCurrent ? " is-active" : ""}`, undefined, { type: "button" });
      btn.title = bm.path;
      btn.append(iconEl(isHome ? "home" : "folder", isHome ? "" : "is-folder"), el("span", "", bm.label));
      btn.addEventListener("click", () => browsePath(bm.path));
      row.appendChild(btn);
    }
  }

  function renderDirs() {
    const list = $("#sws-dir-list"), upBtn = $("#sws-up"), input = $("#sws-path-input"), dirCount = $("#sws-dir-count");
    if (input) input.value = state.currentPath || "";
    if (upBtn) upBtn.disabled = !state.parentPath || state.loadingBrowse;
    renderBindingPreview();
    renderBookmarks();
    if (!list) return;
    list.replaceChildren();
    const dirs = state.entries.filter((e) => e.type === "dir");
    if (dirCount) dirCount.textContent = state.loadingBrowse || state.browseError ? "" : t("{count} โฟลเดอร์", { count: dirs.length });
    if (state.loadingBrowse) return void list.appendChild(el("div", "sws-dir-empty is-loading", t("กำลังเชื่อมต่อ…")));
    if (state.browseError) {
      const errBox = el("div", "sws-dir-error-box");
      errBox.append(
        el("div", "sws-error-stage", `[${state.browseErrorStage || "connect"}]`),
        el("div", "sws-error-msg", state.browseError)
      );
      const retryBtn = el("button", "sws-retry-btn", t("ลองใหม่"), { type: "button" });
      retryBtn.addEventListener("click", () => browsePath(state.currentPath || ""));
      errBox.appendChild(retryBtn);
      list.appendChild(errBox);
      return;
    }
    if (!dirs.length) return void list.appendChild(el("div", "sws-dir-empty", t("ไม่มีโฟลเดอร์ย่อย")));
    for (const entry of dirs) {
      const btn = el("button", "sws-dir-row", undefined, { type: "button" });
      const main = el("span", "sws-dir-main");
      main.append(iconEl("folder", "sws-dir-icon"), el("span", "sws-dir-name", entry.name));
      const items = Number(entry.items);
      const itemsText = Number.isFinite(items) && items >= 0 ? t("{count} รายการ", { count: items }) : "—";
      btn.append(main, el("span", "sws-col-items", itemsText), el("span", "sws-col-mod", formatAge(entry.mtime)));
      btn.title = entry.name;
      btn.addEventListener("click", () => {
        let nextPath = entry.name;
        if (!/^[A-Za-z]:\\$/.test(entry.name) && !entry.name.startsWith("/")) {
          const base = String(state.currentPath || "").replace(/[\\/]+$/, "");
          nextPath = base ? `${base}${base.includes("\\") ? "\\" : "/"}${entry.name}` : entry.name;
        }
        browsePath(nextPath);
      });
      list.appendChild(btn);
    }
  }

  function sortNodes(nodes) {
    const rank = (n) => (n && n.id === "local" ? 0 : isNodeOnline(n) ? 1 : 2);
    return [...nodes].sort((a, b) => rank(a) - rank(b) || String(a?.id || "").localeCompare(String(b?.id || "")));
  }

  async function loadNodes() {
    state.loadingNodes = true;
    renderNodes();
    try {
      const res = await fetchJson("/api/agent/workspace/nodes?probe=true");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.nodes = sortNodes(Array.isArray(data.nodes) ? data.nodes : []);
    } catch (err) {
      setError(t("โหลดรายการเครื่องไม่ได้: {message}", { message: err.message }));
      state.nodes = [{ id: "local", is_self: true, reachable: true }];
    } finally {
      state.loadingNodes = false;
      renderNodes();
    }
  }

  async function loadBookmarks(targetSpec) {
    state.bookmarks = [];
    renderBookmarks();
    try {
      const res = await fetchJson(`/api/agent/workspace/bookmarks?target=${encodeURIComponent(targetSpec)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.bookmarks = Array.isArray(data.bookmarks) ? data.bookmarks : [];
      renderBookmarks();
      return data.home_dir || data.root || "";
    } catch (err) {
      renderBookmarks();
      setError(err.message);
      return "";
    }
  }

  function parseBrowseError(msg) {
    const m = String(msg || "").match(/\[(\w+)\]/);
    return { stage: m ? m[1] : "connect", message: msg || "Unknown error" };
  }

  async function browsePath(path) {
    if (state.abortController) { state.abortController.abort(); state.abortController = null; }
    const token = ++state.requestToken;
    state.entries = []; state.browseError = ""; state.browseErrorStage = ""; state.loadingBrowse = true;
    renderDirs();
    const ac = new AbortController(); state.abortController = ac;
    const qs = new URLSearchParams({ target: state.selectedTarget });
    if (path) qs.set("path", path);
    try {
      const res = await fetchJson(`/api/agent/workspace/browse?${qs.toString()}`, { signal: ac.signal });
      const data = await res.json();
      if (!res.ok) { const p = parseBrowseError(data.detail || `HTTP ${res.status}`); throw Object.assign(new Error(p.message), { stage: p.stage }); }
      if (token !== state.requestToken) return;
      state.currentPath = data.path || path || ""; state.parentPath = data.parent || null;
      state.entries = Array.isArray(data.entries) ? data.entries : [];
    } catch (err) {
      if (err.name === "AbortError" || token !== state.requestToken) return;
      state.entries = []; const p = parseBrowseError(err.message);
      state.browseError = t("เข้าถึงโฟลเดอร์ไม่ได้: {message}", { message: p.message });
      state.browseErrorStage = p.stage;
    } finally { if (token === state.requestToken) { state.loadingBrowse = false; state.abortController = null; renderDirs(); } }
  }

  async function selectNode(node, initialPath = "") {
    state.selectedNode = node; state.selectedTarget = targetSpecForNode(node);
    state.entries = []; state.browseError = ""; state.browseErrorStage = ""; state.currentPath = ""; state.parentPath = null;
    renderNodes(); renderDirs(); setError("");
    const home = await loadBookmarks(state.selectedTarget);
    const nextPath = initialPath || home || (node.id === "local" ? "" : "~");
    await browsePath(nextPath);
  }

  function resolveSessionIdForSave() {
    if (state.sessionId) return state.sessionId;
    if (typeof state.getSessionId === "function") {
      const current = state.getSessionId();
      if (current) return (state.sessionId = current);
    }
    if (typeof state.ensureSessionId === "function") {
      const created = state.ensureSessionId();
      if (created) return (state.sessionId = created);
    }
    return null;
  }

  async function saveWorkspace() {
    const root = ($("#sws-path-input")?.value || state.currentPath || "").trim();
    if (!root) return setError(t("กรุณาเลือกโฟลเดอร์ก่อน"));
    const sid = resolveSessionIdForSave();
    if (!sid) return setError(t("ไม่สามารถสร้างเซสชันได้"));
    const isLocal = state.selectedTarget === "local";
    const body = {
      kind: isLocal ? "local" : "ssh",
      node: isLocal ? null : state.selectedNode?.id || state.selectedTarget.replace(/^ssh:/, ""),
      root,
      verify: true,
    };
    const btn = $("#sws-confirm");
    if (btn) btn.disabled = true;
    state.saving = true;
    setError("");
    try {
      const res = await fetchJson(`/api/agent/sessions/${encodeURIComponent(sid)}/workspace`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.workspace = data.workspace || body;
      state.effective = data.effective || null;
      renderPill();
      close();
      notifyChange("saved");
    } catch (err) {
      setError(t("บันทึกไม่ได้: {message}", { message: err.message }));
    } finally {
      state.saving = false;
      if (btn) btn.disabled = false;
    }
  }

  async function resetWorkspace() {
    const sid = state.sessionId || (typeof state.getSessionId === "function" ? state.getSessionId() : null);
    if (!sid) return close();
    setError("");
    try {
      const res = await fetchJson(`/api/agent/sessions/${encodeURIComponent(sid)}/workspace`, { method: "DELETE" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.workspace = null;
      state.effective = data.effective || null;
      renderPill();
      close();
      notifyChange("reset");
    } catch (err) {
      setError(t("รีเซ็ตไม่ได้: {message}", { message: err.message }));
    }
  }

  async function open() {
    ensureModal();
    modalEl.hidden = false;
    setError("");
    state.nodeFilter = "";
    const fi = $("#sws-node-filter");
    if (fi) fi.value = "";
    if (state.sessionId) await refreshSessionWorkspace(state.sessionId);
    await loadNodes();
    const active = state.workspace || state.effective;
    const preferredId = active && active.kind === "ssh" && active.node ? active.node : "local";
    const match = state.nodes.find((n) => n.id === preferredId) || state.nodes[0];
    const initialPath = active && active.root ? active.root : "";
    if (match) await selectNode(match, initialPath);
  }

  function close() {
    if (modalEl) modalEl.hidden = true;
  }

  function syncSession(sessionId, workspaceObj = undefined) {
    const changed = state.sessionId !== (sessionId || null);
    state.sessionId = sessionId || null;
    if (workspaceObj !== undefined) {
      state.workspace = workspaceObj || null;
      if (!workspaceObj) state.effective = null;
    }
    renderPill();
    if (state.sessionId) refreshSessionWorkspace(state.sessionId);
    if (changed) notifyChange("session-switch");
  }

  window.PARWorkspacePicker = {
    init(options = {}) {
      if (typeof options.getSessionId === "function") state.getSessionId = options.getSessionId;
      if (typeof options.ensureSessionId === "function") state.ensureSessionId = options.ensureSessionId;
      mountPill();
      if (!bound) {
        bound = true;
        document.addEventListener("keydown", (event) => {
          if (event.key === "Escape" && modalEl && !modalEl.hidden) close();
        });
      }
      renderPill();
    },
    open,
    close,
    syncSession,
    getSessionId: () => state.sessionId,
    getWorkspace: () => state.workspace,
    getEffective: () => state.effective,
    onWorkspaceChange(cb) {
      if (typeof cb !== "function") return () => {};
      state.listeners.add(cb);
      return () => state.listeners.delete(cb);
    },
  };
})();
