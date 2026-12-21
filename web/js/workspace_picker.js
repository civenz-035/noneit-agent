/* Session Workspace & Node Picker UI (2-column split-pane modal).
 * Classic script exposing window.PARWorkspacePicker.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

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

  function makeBtn(id, className, text, onClick, title) {
    const b = el("button", className, text, { id, type: "button" });
    if (title) b.title = title;
    if (onClick) b.addEventListener("click", onClick);
    return b;
  }

  function formatPillLabel(ws, effective) {
    const active = ws || effective;
    if (!active || !active.root) return { label: "Local · default", title: "Default workspace", isRemote: false };
    const folder = basename(active.root) || active.root;
    if (active.kind === "ssh" && active.node) {
      return {
        label: `${active.node} · ${folder}`,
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

    const card = el("div", "modal-card sws-card");
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "true");
    card.setAttribute("aria-labelledby", "sws-title");

    // Header
    const head = el("div", "modal-head sws-head");
    const headText = el("div");
    headText.append(
      el("h2", "", t("เลือกเครื่องและโฟลเดอร์ทำงาน"), { id: "sws-title" }),
      el("p", "muted tiny", t("ผูกโฟลเดอร์นี้กับเซสชันปัจจุบัน (ทั้งไฟล์และเทอร์มินัล)"))
    );
    head.append(headText, makeBtn("sws-close", "icon-btn ghost", "✕", close, t("ปิด")));

    // Split body
    const body = el("div", "sws-body");

    // Left pane: machine list + search
    const leftPane = el("aside", "sws-pane-nodes");
    const leftHead = el("div", "sws-section-head");
    leftHead.append(
      el("span", "sws-label", t("1. เลือกเครื่อง")),
      el("span", "sws-count-pill", "", { id: "sws-online-count" })
    );
    const filterInput = el("input", "sws-filter-input", undefined, {
      id: "sws-node-filter",
      type: "search",
      placeholder: t("ค้นหาเครื่อง…"),
      autocomplete: "off",
    });
    filterInput.addEventListener("input", () => {
      state.nodeFilter = filterInput.value.trim().toLowerCase();
      renderNodes();
    });
    const addServerBtn = makeBtn("sws-add-server", "chip-btn sws-add-server", `+ ${t("เพิ่มเซิร์ฟเวอร์")}`, () => {
      close();
      if (window.PARSettingsNodes) window.PARSettingsNodes.openAdd();
    }, t("เพิ่มเซิร์ฟเวอร์ SSH ที่กำหนดเอง"));
    leftPane.append(leftHead, filterInput, addServerBtn, el("div", "sws-node-list", undefined, { id: "sws-node-grid" }));

    // Right pane: shortcuts + path + folder table
    const rightPane = el("section", "sws-pane-browse");
    const topRow = el("div", "sws-top-row");
    const bmBlock = el("div", "sws-bm-block");
    bmBlock.append(
      el("div", "sws-label", t("2. ทางลัดโฟลเดอร์")),
      el("div", "sws-bookmarks", undefined, { id: "sws-bookmarks" })
    );
    topRow.append(bmBlock, el("div", "sws-active-chip", undefined, { id: "sws-active-chip" }));

    const browseSection = el("div", "sws-section sws-browse-section");
    const browseHead = el("div", "sws-section-head");
    browseHead.append(
      el("span", "sws-label", t("3. เลือกโฟลเดอร์")),
      el("span", "sws-dir-count", "", { id: "sws-dir-count" })
    );
    const pathRow = el("div", "sws-path-row");
    const pathInput = el("input", "sws-path-input", undefined, {
      id: "sws-path-input",
      type: "text",
      placeholder: t("เช่น /srv/app หรือ ~"),
      autocomplete: "off",
    });
    pathInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        browsePath(pathInput.value.trim());
      }
    });
    pathInput.addEventListener("input", renderBindingPreview);
    pathRow.append(
      pathInput,
      makeBtn("sws-go", "chip-btn", t("ไป"), () => browsePath(pathInput.value.trim())),
      makeBtn("sws-up", "chip-btn", "↑ Up", () => state.parentPath && browsePath(state.parentPath))
    );

    const dirWrap = el("div", "sws-dir-table-wrap");
    const dirHead = el("div", "sws-dir-head");
    dirHead.append(el("span", "", t("ชื่อ")), el("span", "sws-col-type", t("ชนิด")));
    dirWrap.append(dirHead, el("div", "sws-dir-list", undefined, { id: "sws-dir-list" }));

    browseSection.append(browseHead, pathRow, dirWrap);
    rightPane.append(topRow, browseSection);
    body.append(leftPane, rightPane);

    // Footer
    const foot = el("div", "modal-foot sws-foot");
    const footLeft = el("div", "sws-foot-left");
    const binding = el("div", "sws-binding");
    binding.append(
      el("span", "muted tiny", `🔗 ${t("เชื่อมต่อเป้าหมาย:")}`),
      el("code", "sws-binding-code", "local", { id: "sws-binding-code" })
    );
    const status = el("span", "muted tiny sws-error", "", { id: "sws-error" });
    status.setAttribute("role", "alert");
    footLeft.append(binding, status);

    const actions = el("div", "modal-actions");
    actions.append(
      makeBtn("sws-reset", "chip-btn", t("รีเซ็ตเป็นค่าเริ่มต้น"), resetWorkspace),
      makeBtn("sws-confirm", "chip-btn btn-primary", t("ใช้โฟลเดอร์นี้"), saveWorkspace)
    );
    foot.append(footLeft, actions);

    card.append(head, body, foot);
    modal.appendChild(card);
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
    const chip = $("#sws-active-chip");
    const node = state.selectedNode;
    const isLocal = state.selectedTarget === "local" || !node || node.id === "local";
    if (chip) {
      chip.replaceChildren();
      const dot = el("span", "sws-dot");
      if (node?.reachable === true) dot.classList.add("is-online");
      else if (node?.reachable === false) dot.classList.add("is-offline");
      const label = isLocal ? "local" : node.id;
      const mode = isLocal ? "host" : "ssh";
      chip.append(dot, el("span", "sws-chip-name", label), el("span", "sws-chip-sep", "·"), el("span", "sws-chip-mode", mode));
    }
    const code = $("#sws-binding-code");
    if (code) {
      const pathVal = ($("#sws-path-input")?.value || state.currentPath || "").trim() || "~";
      code.textContent = isLocal ? `local:${pathVal}` : `${node.id}:${pathVal}`;
    }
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
      grid.appendChild(el("span", "muted tiny sws-empty-note", t("กำลังค้นหาเครื่อง…")));
      return;
    }
    const q = state.nodeFilter;
    const filtered = !q ? state.nodes : state.nodes.filter((n) =>
      [n.id, n.host, n.platform, n.role, ...(n.aliases || [])].filter(Boolean).join(" ").toLowerCase().includes(q)
    );
    if (!filtered.length) return void grid.appendChild(el("span", "muted tiny sws-empty-note", t("ไม่พบเครื่องที่ใช้งานได้")));
    for (const node of filtered) {
      const isSelected = state.selectedTarget === targetSpecForNode(node);
      const card = el("button", `sws-node-card${isSelected ? " is-selected" : ""}`, undefined, { type: "button" });
      const top = el("div", "sws-node-top");
      const dotCls = node.reachable === true ? " is-online" : node.reachable === false ? " is-offline" : "";
      top.append(el("span", `sws-dot${dotCls}`), el("span", "sws-node-name", node.id === "local" ? t("เครื่องนี้ (Local)") : node.id));
      if (isSelected) top.appendChild(el("span", "sws-active-badge", t("ใช้งานอยู่")));
      const meta = el("div", "sws-node-meta");
      const metaLeft = el("div", "sws-meta-left");
      metaLeft.appendChild(el("span", "sws-tag", node.id === "local" ? "local" : "ssh"));
      const sub = node.id === "local" ? "host" : node.platform || node.role || "";
      if (sub) metaLeft.appendChild(el("span", "sws-node-sub", sub));
      meta.appendChild(metaLeft);
      if (node.reachable !== undefined) meta.appendChild(el("span", `sws-status-text${dotCls}`, t(node.reachable ? "online" : "offline")));
      card.append(top, meta);
      card.addEventListener("click", () => selectNode(node));
      grid.appendChild(card);
    }
  }

  function renderBookmarks() {
    const row = $("#sws-bookmarks");
    if (!row) return;
    row.replaceChildren();
    if (!state.bookmarks.length) {
      row.appendChild(el("span", "muted tiny", t("ไม่มีทางลัด")));
      return;
    }
    for (const bm of state.bookmarks) {
      const btn = el("button", "sws-bm-btn", bm.label);
      btn.type = "button";
      btn.title = bm.path;
      const isCurrent = state.currentPath && bm.path && state.currentPath === bm.path;
      btn.classList.toggle("is-active", Boolean(isCurrent));
      btn.addEventListener("click", () => browsePath(bm.path));
      row.appendChild(btn);
    }
  }

  function renderDirs() {
    const list = $("#sws-dir-list"), upBtn = $("#sws-up"), input = $("#sws-path-input"), dirCount = $("#sws-dir-count");
    if (input) input.value = state.currentPath || "";
    if (upBtn) upBtn.disabled = !state.parentPath || state.loadingBrowse;
    renderBindingPreview(); renderBookmarks();
    if (!list) return;
    list.replaceChildren();
    const dirs = state.entries.filter((e) => e.type === "dir");
    if (dirCount) dirCount.textContent = state.loadingBrowse || state.browseError ? "" : t("{count} โฟลเดอร์", { count: dirs.length });
    if (state.loadingBrowse) return void list.appendChild(el("div", "sws-dir-empty is-loading", t("กำลังเชื่อมต่อ…")));
    if (state.browseError) {
      const errBox = el("div", "sws-dir-error-box");
      errBox.innerHTML = `<div class="sws-error-stage">[${state.browseErrorStage || "connect"}]</div><div class="sws-error-msg">${state.browseError}</div>`;
      const retryBtn = el("button", "sws-retry-btn", t("ลองใหม่"));
      retryBtn.type = "button"; retryBtn.addEventListener("click", () => browsePath(state.currentPath || ""));
      errBox.appendChild(retryBtn); list.appendChild(errBox); return;
    }
    if (state.parentPath) {
      const up = el("button", "sws-dir-row is-up", undefined, { type: "button" });
      const left = el("span", "sws-dir-main"); left.append(el("span", "sws-dir-icon", "↩"), el("span", "sws-dir-name", ".."));
      up.append(left, el("span", "sws-col-type", "")); up.addEventListener("click", () => browsePath(state.parentPath));
      list.appendChild(up);
    }
    if (!dirs.length) return void list.appendChild(el("div", "sws-dir-empty", t("ไม่มีโฟลเดอร์ย่อย")));
    for (const entry of dirs) {
      const btn = el("button", "sws-dir-row"); btn.type = "button";
      const left = el("span", "sws-dir-main"); left.append(el("span", "sws-dir-icon", "📁"), el("span", "sws-dir-name", entry.name));
      btn.append(left, el("span", "sws-col-type", t("โฟลเดอร์")));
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
