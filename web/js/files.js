/* Open file explorer — nested lazy file tree + split file viewer (IDE-style).
 * Classic script (no build step) loaded after composer.js and before app.js.
 * Talks to /api/agent/workspace/{tree,file,root,browse,search}. app.js calls
 * PARFiles.init() once auth is settled.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const WORKSPACE_DRAG_MIME = "application/x-par-workspace-path";

  const HEAVY_DIRS = new Set([
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".ruff_cache", "dist", "build", ".next",
  ]);
  const CODE_EXT = /\.(py|js|mjs|cjs|ts|tsx|jsx|json|css|scss|html|htm|vue|svelte|go|rs|java|c|h|cpp|hpp|rb|php|sql|xml|txt)$/i;

  const svg = (body, size = 14) =>
    `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const ICONS = {
    chevronRight: svg('<path d="m9 6 6 6-6 6"/>', 13),
    chevronDown: svg('<path d="m6 9 6 6 6-6"/>', 13),
    folder: svg('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
    folderOpen: svg('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v2H5.5a2 2 0 0 0-1.9 1.4L3 15z"/><path d="M3.6 15.2 5.4 10h14.2l-1.8 5.8a2 2 0 0 1-1.9 1.4H5.5a2 2 0 0 1-1.9-1.4z"/>'),
    file: svg('<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>'),
  };

  const files = {
    root: "",
    rootSource: "env",
    dirs: new Map(),      // dir path ("" = root) -> entries[] (sorted, dirs first)
    errors: new Map(),    // dir path -> error message
    loading: new Set(),
    expanded: new Set(),
    query: "",
    search: { results: null, loading: false, error: "", token: 0 },
    view: null,           // { path, content, size, lines, truncated, isBinary, isMd, mode }
    dirty: new Map(),     // file path -> unsaved editor content
    mtimes: new Map(),    // file path -> last-known server mtime
    picker: { mode: "folder", path: "", parent: null },
  };
  let searchTimer = null;
  let editor = null;
  let editorPath = null;
  let noticeTimer = null;

  function api(path, options) {
    return fetch(path, { credentials: "same-origin", ...options });
  }

  function el(text, className) {
    const node = document.createElement("div");
    if (className) node.className = className;
    node.textContent = text;
    return node;
  }

  function joinPath(base, name) {
    if (!base || base === ".") return name;
    return `${base}/${name}`;
  }

  function parentPath(path) {
    const idx = path.lastIndexOf("/");
    return idx === -1 ? "." : path.slice(0, idx);
  }

  function dirKey(path) {
    return !path || path === "." ? "" : path;
  }

  function activeSessionId() {
    return window.PARWorkspacePicker?.getSessionId?.() || null;
  }

  function sessionQuerySuffix() {
    const sid = activeSessionId();
    return sid ? `&session_id=${encodeURIComponent(sid)}` : "";
  }

  // ------------------------------------------------------------ root

  async function loadRoot() {
    try {
      const ws = window.PARWorkspacePicker?.getWorkspace?.();
      const eff = window.PARWorkspacePicker?.getEffective?.();
      if (ws && ws.root) {
        files.root = ws.root;
        files.rootSource = ws.kind === "ssh" ? "ssh" : "session";
        const name = ws.root.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || ws.root;
        const label = $("#files-root-name");
        if (label) {
          label.textContent = ws.kind === "ssh" && ws.node ? `${ws.node}: ${name}` : name;
          label.title = ws.kind === "ssh" && ws.node ? `ssh://${ws.node}:${ws.root}` : ws.root;
        }
        return;
      }
      if (eff && eff.root && !eff.is_default) {
        files.root = eff.root;
      }
      const res = await api("/api/agent/workspace/root");
      const data = await res.json();
      files.root = data.root || "";
      files.rootSource = data.source || "env";
      const name = files.root.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || files.root;
      const label = $("#files-root-name");
      if (label) {
        label.textContent = name;
        label.title = t("{root} (มาจาก {source})", {
          root: files.root,
          source: files.rootSource === "override" ? "UI" : ".env",
        });
      }
      if (window.PARComposer && window.PARComposer.setWorkspaceRoot) {
        window.PARComposer.setWorkspaceRoot(files.root);
      }
    } catch {
      /* panel still works after login refresh */
    }
  }

  // ------------------------------------------------------------ tree data

  async function fetchDir(path) {
    const key = dirKey(path);
    if (files.dirs.has(key)) return files.dirs.get(key);
    const res = await api(
      `/api/agent/workspace/tree?path=${encodeURIComponent(key || ".")}${sessionQuerySuffix()}`
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    const entries = data.entries || [];
    files.dirs.set(key, entries);
    files.errors.delete(key);
    return entries;
  }

  async function loadTree({ force = false } = {}) {
    if (force) {
      files.dirs.clear();
      files.errors.clear();
      files.expanded.clear();
    }
    files.loading.add("");
    renderTree();
    try {
      await fetchDir(".");
    } catch (error) {
      files.errors.set("", error.message);
    } finally {
      files.loading.delete("");
      renderTree();
    }
  }

  async function toggleDir(path) {
    if (files.expanded.has(path)) {
      files.expanded.delete(path);
      renderTree();
      return;
    }
    files.expanded.add(path);
    if (!files.dirs.has(path)) {
      files.loading.add(path);
      renderTree();
      try {
        await fetchDir(path);
      } catch (error) {
        files.expanded.delete(path);
        files.errors.set(path, error.message);
      } finally {
        files.loading.delete(path);
      }
    }
    renderTree();
  }

  // ------------------------------------------------------------ tree render

  function fileBadge(name) {
    const lower = name.toLowerCase();
    if (/\.(sh|bash|zsh|ps1)$/.test(lower)) return '<span class="tree-file-badge is-shell">$_</span>';
    if (lower.endsWith(".md")) return '<span class="tree-file-badge is-md">M&darr;</span>';
    if (/\.(json|ya?ml|toml|ini|cfg)$/.test(lower)) return '<span class="tree-file-badge is-code">{}</span>';
    if (CODE_EXT.test(lower)) return '<span class="tree-file-badge is-code">&lt;/&gt;</span>';
    return `<span class="tree-file-badge is-generic">${ICONS.file}</span>`;
  }

  function makeRow({ path, name, type, depth, expanded, onOpen }) {
    const row = document.createElement("div");
    row.className = "tree-row";
    row.dataset.path = path;
    row.dataset.type = type;
    row.tabIndex = -1;
    row.title = path;
    row.style.setProperty("--depth", String(depth));
    if (type === "dir") {
      row.classList.add("is-dir");
      row.setAttribute("role", "treeitem");
      row.setAttribute("aria-expanded", expanded ? "true" : "false");
    } else {
      row.classList.add("is-file");
      row.setAttribute("role", "treeitem");
    }
    if (files.view && files.view.path === path) row.classList.add("is-selected");

    const twisty = document.createElement("span");
    twisty.className = "tree-twisty";
    twisty.innerHTML = type === "dir" ? (expanded ? ICONS.chevronDown : ICONS.chevronRight) : "";
    const icon = document.createElement("span");
    icon.className = "tree-icon";
    icon.innerHTML = type === "dir" ? (expanded ? ICONS.folderOpen : ICONS.folder) : fileBadge(name);
    const label = document.createElement("span");
    label.className = "tree-name";
    label.textContent = name;
    row.append(twisty, icon, label);
    if (type !== "dir" && files.dirty.has(path)) {
      const dot = document.createElement("span");
      dot.className = "tree-dirty-dot";
      dot.title = t("ยังไม่บันทึก");
      dot.setAttribute("aria-label", t("ยังไม่บันทึก"));
      row.appendChild(dot);
    }

    row.addEventListener("click", () => {
      if (onOpen) onOpen();
      else if (type === "dir") toggleDir(path);
      else openFile(path);
    });
    row.addEventListener("focus", () => setActiveRow(path));
    row.draggable = true;
    row.addEventListener("dragstart", (event) => {
      if (!event.dataTransfer) return;
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData(WORKSPACE_DRAG_MIME, path);
      event.dataTransfer.setData("text/plain", path);
      row.classList.add("is-dragging");
    });
    row.addEventListener("dragend", () => row.classList.remove("is-dragging"));
    row.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      closeAttachMenu();
      row.focus();
      // Delegate to PARFilesMenu if available, fallback to simple attach menu
      if (window.PARFilesMenu && typeof window.PARFilesMenu.open === "function") {
        window.PARFilesMenu.open(event.clientX, event.clientY, path, type, row);
      } else {
        openAttachMenu(event.clientX, event.clientY, path, type);
      }
    });
    return row;
  }

  let attachMenu = null;

  function closeAttachMenu() {
    if (!attachMenu) return;
    attachMenu.remove();
    attachMenu = null;
  }

  async function attachToComposer(path, type) {
    const composer = window.PARComposer;
    if (!composer || typeof composer.attachPaths !== "function") {
      flashNotice(t("แนบไม่ได้: ไม่พบตัวรับแนบไฟล์"), true);
      return;
    }
    const kind = type === "dir" ? "folder" : type === "file" ? "file" : undefined;
    await composer.attachPaths([path], { kind });
  }

  function openAttachMenu(x, y, path, type) {
    closeAttachMenu();
    const menu = document.createElement("div");
    menu.className = "files-context-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", t("แนบกับแชท"));

    const title = document.createElement("div");
    title.className = "files-context-title";
    title.textContent = path;
    title.title = path;
    menu.appendChild(title);

    const item = document.createElement("button");
    item.type = "button";
    item.className = "files-context-item";
    item.setAttribute("role", "menuitem");
    item.textContent = t(type === "dir" ? "แนบโฟลเดอร์นี้กับแชท" : "แนบไฟล์นี้กับแชท");
    item.addEventListener("click", () => {
      closeAttachMenu();
      attachToComposer(path, type);
    });
    menu.appendChild(item);

    document.body.appendChild(menu);
    const rect = menu.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(x, window.innerWidth - rect.width - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(y, window.innerHeight - rect.height - 8)) + "px";
    attachMenu = menu;
    item.focus({ preventScroll: true });
  }

  function renderDirChildren(container, path, depth) {
    const entries = files.dirs.get(path) || [];
    for (const entry of entries) {
      const childPath = joinPath(path, entry.name);
      const isDir = entry.type === "dir";
      const expanded = isDir && files.expanded.has(childPath);
      container.appendChild(
        makeRow({ path: childPath, name: entry.name, type: entry.type, depth, expanded })
      );
      if (isDir && expanded) {
        const group = document.createElement("div");
        group.className = "tree-children";
        group.setAttribute("role", "group");
        if (files.dirs.has(childPath)) {
          if (!files.dirs.get(childPath).length) {
            group.appendChild(el(t("โฟลเดอร์ว่าง"), "files-empty tree-empty"));
          } else {
            renderDirChildren(group, childPath, depth + 1);
          }
        } else if (files.errors.has(childPath)) {
          group.appendChild(
            el(t("เข้าไม่ได้: {message}", { message: files.errors.get(childPath) }), "files-empty tree-empty")
          );
        } else {
          group.appendChild(el(t("กำลังโหลด…"), "files-empty tree-empty"));
        }
        container.appendChild(group);
      }
    }
  }

  function renderSearchResults(tree) {
    if (files.search.loading) {
      tree.appendChild(el(t("กำลังโหลด…"), "files-empty"));
      return;
    }
    if (files.search.error) {
      tree.appendChild(el(t("โหลดไม่ได้: {message}", { message: files.search.error }), "files-empty"));
      return;
    }
    if (!files.search.results || !files.search.results.length) {
      tree.appendChild(el(t("ไม่พบไฟล์"), "files-empty"));
      return;
    }
    for (const match of files.search.results) {
      const row = makeRow({
        path: match.path,
        name: match.name,
        type: match.type,
        depth: 0,
        expanded: false,
        onOpen: () => revealPath(match.path, match.type !== "dir"),
      });
      row.querySelector(".tree-twisty").innerHTML = "";
      const nameEl = row.querySelector(".tree-name");
      if (match.path.includes("/")) {
        nameEl.textContent = match.path;
        row.classList.add("has-prefix");
      }
      tree.appendChild(row);
    }
  }

  function renderTree() {
    const tree = $("#files-tree");
    if (!tree) return;
    tree.replaceChildren();
    if (files.query) {
      renderSearchResults(tree);
      syncTabIndex(tree);
      return;
    }
    if (!files.dirs.has("")) {
      tree.appendChild(
        el(files.errors.has("") ? t("โหลดไม่ได้: {message}", { message: files.errors.get("") }) : t("กำลังโหลด…"), "files-empty")
      );
      return;
    }
    if (!files.dirs.get("").length) {
      tree.appendChild(el(t("โฟลเดอร์ว่าง"), "files-empty"));
      return;
    }
    renderDirChildren(tree, "", 0);
    syncTabIndex(tree);
  }

  function syncTabIndex(tree) {
    const rows = tree.querySelectorAll(".tree-row");
    let focused = false;
    for (const row of rows) {
      row.tabIndex = -1;
    }
    for (const row of rows) {
      if (row.classList.contains("is-selected") || row.dataset.path === activeRow) {
        row.tabIndex = 0;
        focused = true;
        break;
      }
    }
    if (!focused && rows.length) rows[0].tabIndex = 0;
  }

  let activeRow = null;
  function setActiveRow(path) {
    activeRow = path;
    syncTabIndex($("#files-tree"));
  }

  function focusPath(path) {
    const row = document.querySelector(
      `#files-tree .tree-row[data-path="${CSS.escape(path)}"]`
    );
    if (!row) return false;
    row.tabIndex = 0;
    row.focus();
    row.scrollIntoView({ block: "nearest" });
    return true;
  }

  // ------------------------------------------------------------ search

  function onSearchInput(value) {
    files.query = value.trim();
    files.search.results = null;
    files.search.error = "";
    files.search.token += 1;
    window.clearTimeout(searchTimer);
    if (!files.query) {
      files.search.loading = false;
      renderTree();
      return;
    }
    files.search.loading = true;
    renderTree();
    const token = files.search.token;
    searchTimer = window.setTimeout(async () => {
      try {
        const res = await api(
          `/api/agent/workspace/search?query=${encodeURIComponent(files.query)}${sessionQuerySuffix()}`
        );
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        if (token !== files.search.token) return;
        files.search.results = data.matches || [];
      } catch (error) {
        if (token !== files.search.token) return;
        files.search.results = [];
        files.search.error = error.message;
      } finally {
        if (token === files.search.token) {
          files.search.loading = false;
          renderTree();
        }
      }
    }, 180);
  }

  function clearSearch() {
    files.query = "";
    files.search.results = null;
    files.search.error = "";
    files.search.loading = false;
    const input = $("#files-search");
    if (input) input.value = "";
  }

  async function revealPath(target, isFile) {
    const dirPath = isFile ? parentPath(target) : target;
    const parts = !dirPath || dirPath === "." ? [] : dirPath.split("/");
    let acc = "";
    for (const part of parts) {
      acc = joinPath(acc, part);
      files.expanded.add(acc);
      try {
        await fetchDir(acc);
      } catch {
        break;
      }
    }
    clearSearch();
    renderTree();
    focusPath(target);
    if (isFile) openFile(target);
  }

  // ------------------------------------------------------------ keyboard nav

  function visibleRows() {
    return [...document.querySelectorAll("#files-tree .tree-row")];
  }

  function moveFocus(row) {
    if (!row) return;
    row.tabIndex = 0;
    row.focus();
    row.scrollIntoView({ block: "nearest" });
  }

  function onTreeKeydown(event) {
    if (event.target && event.target.id === "files-search") return;
    const rows = visibleRows();
    if (!rows.length) return;
    const current = event.target.closest?.(".tree-row");
    const index = current ? rows.indexOf(current) : -1;
    const key = event.key;

    if (key === "ArrowDown" || key === "ArrowUp") {
      event.preventDefault();
      if (index === -1) {
        moveFocus(rows[0]);
        return;
      }
      const next = key === "ArrowDown" ? rows[index + 1] : rows[index - 1];
      if (next) moveFocus(next);
    } else if (key === "ArrowRight" && current) {
      event.preventDefault();
      if (current.dataset.type !== "dir") return;
      const path = current.dataset.path;
      if (current.getAttribute("aria-expanded") === "true") {
        const child = rows[index + 1];
        if (child && child.dataset.path.startsWith(`${path}/`)) moveFocus(child);
      } else {
        toggleDir(path).then(() => focusPath(path));
      }
    } else if (key === "ArrowLeft" && current) {
      event.preventDefault();
      const path = current.dataset.path;
      if (current.dataset.type === "dir" && current.getAttribute("aria-expanded") === "true") {
        toggleDir(path).then(() => focusPath(path));
        return;
      }
      const parent = parentPath(path);
      if (parent && parent !== ".") focusPath(parent);
    } else if ((key === "Enter" || key === " ") && current) {
      event.preventDefault();
      current.click();
    }
  }

  // ------------------------------------------------------------ viewer

  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return `${value} B`;
    return `${(value / 1024).toFixed(1)} KB`;
  }

  function countLines(content) {
    if (!content) return 0;
    return content.split(/\r?\n/).length - (content.endsWith("\n") ? 1 : 0);
  }

  function byteLength(text) {
    return new TextEncoder().encode(text || "").length;
  }

  async function openFile(relPath) {
    if (files.dirty.has(relPath)) {
      const content = files.dirty.get(relPath);
      const lower = relPath.toLowerCase();
      files.view = {
        path: relPath,
        content,
        size: byteLength(content),
        lines: countLines(content),
        truncated: false,
        isBinary: false,
        isMd: lower.endsWith(".md"),
        mode: lower.endsWith(".md") ? "rendered" : "raw",
      };
      renderViewer();
      return;
    }
    try {
      const res = await api(
        `/api/agent/workspace/file?path=${encodeURIComponent(relPath)}${sessionQuerySuffix()}`
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const content = data.content || "";
      if (data.mtime != null) files.mtimes.set(data.path, data.mtime);
      const isMd = data.path.toLowerCase().endsWith(".md") && !data.is_binary;
      files.view = {
        path: data.path,
        content,
        size: data.size ?? byteLength(content),
        lines: countLines(content),
        truncated: Boolean(data.truncated),
        isBinary: Boolean(data.is_binary),
        isMd,
        mode: isMd ? "rendered" : "raw",
      };
      renderViewer();
    } catch (error) {
      files.view = { error: error.message };
      renderViewer();
    }
  }

  function disposeEditor() {
    if (editor) editor.dispose();
    editor = null;
    editorPath = null;
  }

  function flashNotice(message, isError = false) {
    const notice = $("#files-viewer-notice");
    if (!notice) return;
    window.clearTimeout(noticeTimer);
    notice.textContent = message;
    notice.classList.toggle("is-error", isError);
    notice.hidden = false;
    noticeTimer = window.setTimeout(() => {
      if (files.view && !files.view.error && !files.view.isBinary && !files.view.truncated) {
        notice.hidden = true;
      }
      notice.classList.remove("is-error");
    }, isError ? 4000 : 1800);
  }

  function renderBreadcrumb(path) {
    const box = $("#files-viewer-name");
    if (!box) return;
    box.replaceChildren();
    const parts = String(path || "").split("/");
    parts.forEach((part, index) => {
      if (index) {
        const sep = document.createElement("span");
        sep.className = "files-crumb-sep";
        sep.textContent = "/";
        box.appendChild(sep);
      }
      const seg = document.createElement("span");
      seg.className = `files-crumb${index === parts.length - 1 ? " is-leaf" : ""}`;
      seg.textContent = part;
      box.appendChild(seg);
    });
    box.title = path;
  }

  function updateHeader() {
    const view = files.view;
    if (!view || view.error) return;
    const dirty = files.dirty.has(view.path);
    const readOnly = Boolean(view.truncated);
    const dot = $("#files-dirty-dot");
    if (dot) dot.hidden = !dirty;
    const save = $("#files-save");
    if (save) save.disabled = !dirty || readOnly;
    const meta = $("#files-viewer-meta");
    if (meta) {
      meta.textContent = [
        t("{lines} บรรทัด", { lines: view.lines }),
        formatBytes(view.size),
        view.truncated ? t("ตัดที่ 64KB") : "",
        dirty ? t("ยังไม่บันทึก") : "",
      ]
        .filter(Boolean)
        .join(" · ");
    }
  }

  function onEditorChange(value) {
    const view = files.view;
    if (!view || view.error) return;
    const wasDirty = files.dirty.has(view.path);
    view.content = value;
    view.size = byteLength(value);
    view.lines = countLines(value);
    files.dirty.set(view.path, value);
    if (!wasDirty) renderTree();
    updateHeader();
  }

  async function saveFile() {
    const view = files.view;
    if (!view || view.error || view.isBinary || view.truncated) return;
    if (!files.dirty.has(view.path)) return;
    const path = view.path;
    const content = view.content;
    const save = $("#files-save");
    if (save) {
      save.disabled = true;
      save.classList.add("is-saving");
    }
    try {
      const expectedMtime = files.mtimes.get(path);
      const body = { path, content };
      const sid = activeSessionId();
      if (sid) body.session_id = sid;
      if (expectedMtime != null) body.expected_mtime = expectedMtime;
      const res = await api("/api/agent/workspace/file", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (data.mtime != null) files.mtimes.set(path, data.mtime);
      if (files.dirty.get(path) === content) files.dirty.delete(path);
      if (files.view && files.view.path === path) {
        if (data.size != null) files.view.size = data.size;
        if (data.lines != null) files.view.lines = data.lines;
        if (!files.dirty.has(path)) renderTree();
        updateHeader();
      }
      flashNotice(t("บันทึกแล้ว"));
    } catch (error) {
      flashNotice(t("บันทึกไม่ได้: {message}", { message: error.message }), true);
    } finally {
      if (save) save.classList.remove("is-saving");
      updateHeader();
    }
  }

  async function reloadFile() {
    const view = files.view;
    if (!view || view.error) return;
    files.dirty.delete(view.path);
    disposeEditor();
    await openFile(view.path);
    renderTree();
  }

  function renderCodeView(container, content) {
    container.replaceChildren();
    const lines = content ? content.split(/\r?\n/) : [""];
    if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
    const gutter = document.createElement("span");
    gutter.className = "files-code-gutter";
    gutter.setAttribute("aria-hidden", "true");
    gutter.textContent = lines.map((_, i) => i + 1).join("\n");
    const code = document.createElement("pre");
    code.className = "files-code-text";
    code.textContent = content || " ";
    container.append(gutter, code);
  }

  function setEditorChromeVisible(visible) {
    for (const id of ["#files-dirty-dot", "#files-lang-badge", "#files-save", "#files-reload"]) {
      const node = $(id);
      if (node) node.hidden = !visible;
    }
  }

  function renderViewer() {
    const view = files.view;
    const empty = $("#files-viewer-empty");
    const content = $("#files-viewer-content");
    const notice = $("#files-viewer-notice");
    const mdBox = $("#files-viewer-md");
    const rawBox = $("#files-viewer-raw");
    const editorBox = $("#files-editor");
    const modeBox = $("#files-viewer-mode");
    if (!empty || !content) return;
    window.clearTimeout(noticeTimer);

    $("#files-split")?.classList.toggle("is-viewing", Boolean(view));
    renderTree();
    if (!view) {
      disposeEditor();
      empty.hidden = false;
      content.hidden = true;
      notice.hidden = true;
      setEditorChromeVisible(false);
      return;
    }
    empty.hidden = true;
    content.hidden = false;

    if (view.error) {
      disposeEditor();
      $("#files-viewer-name").textContent = "";
      $("#files-viewer-meta").textContent = "";
      modeBox.hidden = true;
      mdBox.hidden = true;
      rawBox.hidden = true;
      if (editorBox) editorBox.hidden = true;
      setEditorChromeVisible(false);
      notice.hidden = false;
      notice.classList.remove("is-error");
      notice.textContent = t("เปิดไฟล์ไม่ได้: {message}", { message: view.error });
      return;
    }

    renderBreadcrumb(view.path);
    setEditorChromeVisible(true);
    const badge = $("#files-lang-badge");
    if (badge) {
      const langId = window.PAREditor ? window.PAREditor.languageFor(view.path) : "";
      badge.textContent = langId ? window.PAREditor.languageLabel(langId) : "";
      badge.hidden = view.isBinary || !langId;
    }
    updateHeader();

    if (view.isBinary) {
      disposeEditor();
      modeBox.hidden = true;
      mdBox.hidden = true;
      rawBox.hidden = true;
      if (editorBox) editorBox.hidden = true;
      notice.hidden = false;
      notice.classList.remove("is-error");
      notice.textContent = t("ไฟล์ไบนารี — ไม่แสดงเนื้อหา ({size})", { size: formatBytes(view.size) });
      return;
    }

    const showRendered = view.isMd && view.mode !== "raw" && window.renderMarkdownSimple;
    modeBox.hidden = !view.isMd;
    if (view.isMd) {
      $("#files-mode-rendered")?.classList.toggle("is-active", view.mode !== "raw");
      $("#files-mode-raw")?.classList.toggle("is-active", view.mode === "raw");
    }
    if (view.truncated) {
      notice.hidden = false;
      notice.classList.remove("is-error");
      notice.textContent = t("ไฟล์ใหญ่กว่า 64KB — เปิดอ่านได้อย่างเดียว แก้ไขไม่ได้");
    } else {
      notice.hidden = true;
    }

    if (showRendered) {
      disposeEditor();
      mdBox.innerHTML = window.renderMarkdownSimple(view.content);
      mdBox.hidden = false;
      rawBox.hidden = true;
      if (editorBox) editorBox.hidden = true;
      return;
    }
    mdBox.hidden = true;
    rawBox.hidden = true;
    if (window.PAREditor && editorBox) {
      editorBox.hidden = false;
      const readOnly = Boolean(view.truncated);
      if (editor && editorPath === view.path) {
        editor.setReadOnly(readOnly);
        if (editor.getValue() !== view.content) editor.setValue(view.content, { silent: true });
        editor.layout();
      } else {
        disposeEditor();
        editor = window.PAREditor.create({
          container: editorBox,
          path: view.path,
          value: view.content,
          readOnly,
          onChange: onEditorChange,
          onSave: () => saveFile(),
        });
        editorPath = view.path;
      }
    } else {
      renderCodeView(rawBox, view.content);
      rawBox.hidden = false;
      if (editorBox) editorBox.hidden = true;
    }
  }

  function closeViewer() {
    files.view = null;
    renderViewer();
  }

  // ------------------------------------------------------------ panel

  function syncActiveTab(activeId) {
    document.querySelectorAll(".view-tab").forEach((tab) => {
      tab.classList.toggle("is-active", tab.id === activeId);
    });
  }

  function openPanel() {
    document.body.classList.remove("preview-open");
    document.body.classList.add("files-open");
    syncActiveTab("view-tab-files");
    syncBackdrop();
    if (!files.dirs.has("")) loadTree();
  }

  function closePanel() {
    document.body.classList.remove("files-open");
    syncActiveTab("view-tab-chat");
    syncBackdrop();
  }

  function syncBackdrop() {
    const backdrop = $("#backdrop");
    if (!backdrop) return;
    const shelfOpen =
      document.body.classList.contains("sidebar-open") && window.innerWidth < 900;
    const drawerOpen =
      document.body.classList.contains("approvals-open") ||
      document.body.classList.contains("traces-open") ||
      document.body.classList.contains("scheduler-open") ||
      document.body.classList.contains("files-open") ||
      document.body.classList.contains("preview-open");
    backdrop.hidden = !(shelfOpen || drawerOpen);
  }

  // ------------------------------------------------------------ picker

  async function openPicker(mode) {
    if (mode === "folder" && window.PARWorkspacePicker?.open) {
      return window.PARWorkspacePicker.open();
    }

    files.picker.mode = mode;
    $("#ws-picker-hint").textContent = t(
      mode === "folder"
        ? "เลือกโฟลเดอร์เพื่อตั้งเป็น workspace ของเอเจนต์"
        : "เลือกไฟล์เพื่อแนบเป็น context ของข้อความถัดไป"
    );
    $("#ws-picker-confirm").textContent = t(
      mode === "folder" ? "เปิดโฟลเดอร์นี้" : "แนบไฟล์นี้"
    );
    $("#ws-picker-confirm").hidden = mode !== "folder";
    $("#ws-picker-error").textContent = "";
    $("#ws-picker-modal").hidden = false;
    await browsePicker(files.picker.path || "");
  }

  async function browsePicker(path) {
    const list = $("#ws-picker-list");
    const error = $("#ws-picker-error");
    error.textContent = "";
    list.replaceChildren(el(t("กำลังโหลด…"), "files-empty"));
    try {
      const res = await api(`/api/agent/workspace/browse?path=${encodeURIComponent(path)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      files.picker.path = data.path;
      files.picker.parent = data.parent;
      $("#ws-picker-path").value = data.path;
      list.replaceChildren();
      if (data.parent !== null && data.parent !== undefined) {
        const up = document.createElement("button");
        up.type = "button";
        up.className = "tree-row tree-up";
        up.textContent = "↩ ..";
        up.addEventListener("click", () => browsePicker(data.parent));
        list.appendChild(up);
      }
      const dirs = data.entries.filter((e) => e.type === "dir");
      const plain = data.entries.filter((e) => e.type !== "dir");
      for (const entry of dirs.concat(plain)) {
        const row = document.createElement("button");
        row.type = "button";
        row.className = `tree-row${entry.type === "dir" ? " is-dir" : ""}`;
        row.textContent = `${entry.type === "dir" ? "📁" : "📄"} ${entry.name}`;
        const child = joinPath(data.path, entry.name);
        if (entry.type === "dir") {
          row.addEventListener("click", () => browsePicker(child));
        } else if (files.picker.mode === "file") {
          row.addEventListener("click", () => {
            attachAndClose(child);
          });
        } else {
          row.classList.add("is-disabled");
        }
        list.appendChild(row);
      }
      if (list.children.length === 0)
        list.appendChild(el(t("โฟลเดอร์ว่าง"), "files-empty"));
    } catch (err) {
      list.replaceChildren();
      error.textContent = t("เข้าไม่ได้: {message}", { message: err.message });
    }
  }

  async function attachAndClose(path) {
    $("#ws-picker-modal").hidden = true;
    if (window.PARComposer && window.PARComposer.attachPath) {
      await window.PARComposer.attachPath(path);
    }
  }

  async function confirmFolder() {
    const error = $("#ws-picker-error");
    try {
      const res = await api("/api/agent/workspace/root", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: files.picker.path }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      $("#ws-picker-modal").hidden = true;
      files.expanded.clear();
      files.dirty.clear();
      files.mtimes.clear();
      files.view = null;
      disposeEditor();
      await loadRoot();
      await loadTree({ force: true });
      document.dispatchEvent(new CustomEvent("par:workspaceroot"));
    } catch (err) {
      error.textContent = t("เปิดไม่ได้: {message}", { message: err.message });
    }
  }

  // ------------------------------------------------------------ bind

  function bind() {
    const tab = $("#view-tab-files");
    if (tab) {
      tab.addEventListener("click", () => {
        if (document.body.classList.contains("files-open")) closePanel();
        else openPanel();
      });
    }
    $("#files-close")?.addEventListener("click", closePanel);
    $("#files-refresh")?.addEventListener("click", () => {
      loadRoot().then(() => loadTree({ force: true }));
    });
    $("#files-open-folder")?.addEventListener("click", () => {
      if (window.PARWorkspacePicker && typeof window.PARWorkspacePicker.open === "function") {
        window.PARWorkspacePicker.open();
      } else {
        openPicker("folder");
      }
    });
    $("#files-expand")?.addEventListener("click", (event) => {
      const split = $("#files-split");
      const wide = split?.classList.toggle("is-wide") || false;
      event.currentTarget.setAttribute("aria-pressed", wide ? "true" : "false");
    });
    $("#files-mode-rendered")?.addEventListener("click", () => {
      if (!files.view || files.view.isBinary) return;
      files.view.mode = "rendered";
      renderViewer();
    });
    $("#files-mode-raw")?.addEventListener("click", () => {
      if (!files.view || files.view.isBinary) return;
      files.view.mode = "raw";
      renderViewer();
    });
    $("#files-back")?.addEventListener("click", closeViewer);
    $("#files-save")?.addEventListener("click", saveFile);
    $("#files-reload")?.addEventListener("click", reloadFile);
    $("#files-search")?.addEventListener("input", (event) => {
      onSearchInput(event.target.value);
    });
    $("#files-tree")?.addEventListener("keydown", onTreeKeydown);
    $("#files-attach")?.addEventListener("click", () => {
      if (files.view && !files.view.error && !files.view.isBinary) {
        attachAndClose(files.view.path);
      }
    });
    $("#files-copy")?.addEventListener("click", async () => {
      if (!files.view || files.view.error || files.view.isBinary) return;
      try {
        await navigator.clipboard.writeText(files.view.content);
        $("#files-copy").textContent = "✓";
        window.setTimeout(() => {
          $("#files-copy").textContent = "⧉";
        }, 1200);
      } catch {
        /* clipboard blocked; ignore */
      }
    });

    $("#ws-picker-close")?.addEventListener("click", () => {
      $("#ws-picker-modal").hidden = true;
    });
    $("#ws-picker-go")?.addEventListener("click", () => {
      browsePicker($("#ws-picker-path").value.trim());
    });
    $("#ws-picker-up")?.addEventListener("click", () => {
      if (files.picker.parent !== null && files.picker.parent !== undefined) {
        browsePicker(files.picker.parent);
      }
    });
    $("#ws-picker-home")?.addEventListener("click", () => browsePicker(""));
    $("#ws-picker-confirm")?.addEventListener("click", confirmFolder);
    $("#ws-picker-path")?.addEventListener("keydown", (event) => {
      if (event.key === "Enter") browsePicker(event.target.value.trim());
    });
    document.addEventListener("pointerdown", (event) => {
      if (attachMenu && !attachMenu.contains(event.target)) closeAttachMenu();
    });
    $("#files-tree")?.addEventListener("scroll", closeAttachMenu, true);
    window.addEventListener("resize", closeAttachMenu);
    window.addEventListener("blur", closeAttachMenu);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closeAttachMenu();
        if (!$("#ws-picker-modal").hidden) {
          $("#ws-picker-modal").hidden = true;
        }
      }
    });
  }

  if (window.PARWorkspace && typeof window.PARWorkspace.registerLifecycle === "function") {
    window.PARWorkspace.registerLifecycle("files", {
      onDestroy() {
        disposeEditor();
      },
    });
  }

  window.PARFiles = {
    init() {
      bind();
      loadRoot();
    },
    openPicker,
    open: openPanel,
    close: closePanel,
    refresh: () => loadRoot().then(() => loadTree({ force: true })),
    openPath: (path) => revealPath(path, true),
    // Internal helpers for context menu integration
    _getView: () => files.view,
    _setViewPath: (p) => { if (files.view) files.view.path = p; },
    _getDirty: () => files.dirty,
    _closeViewer: closeViewer,
  };

  // Reload tree/root when the active session or its bound workspace changes.
  document.addEventListener("par:session-workspace-change", () => {
    loadRoot().then(() => loadTree({ force: true }));
  });

  // Retranslate the tree/viewer/picker chrome after a language switch.
  document.addEventListener("par:langchange", () => {
    loadRoot();
    if (files.view) renderViewer();
    else renderTree();
    if (!$("#ws-picker-modal").hidden) {
      const mode = files.picker.mode;
      $("#ws-picker-hint").textContent = t(
        mode === "folder"
          ? "เลือกโฟลเดอร์เพื่อตั้งเป็น workspace ของเอเจนต์"
          : "เลือกไฟล์เพื่อแนบเป็น context ของข้อความถัดไป"
      );
      $("#ws-picker-confirm").textContent = t(
        mode === "folder" ? "เปิดโฟลเดอร์นี้" : "แนบไฟล์นี้"
      );
    }
  });
})();
