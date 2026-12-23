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
      else window.PARFiles?._openFile?.(path);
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

  function attachMenuContains(target) {
    return Boolean(attachMenu && attachMenu.contains(target));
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

  function deepestExpandedDir() {
    let best = "";
    let bestDepth = 0;
    for (const path of files.expanded) {
      if (!path) continue;
      const depth = path.split("/").length;
      if (depth > bestDepth || (depth === bestDepth && path > best)) {
        best = path;
        bestDepth = depth;
      }
    }
    return best;
  }

  function syncUpButton() {
    const btn = document.querySelector("#files-up");
    if (!btn) return;
    const canGoUp = !files.query && Boolean(deepestExpandedDir());
    btn.disabled = !canGoUp;
    btn.setAttribute("aria-disabled", canGoUp ? "false" : "true");
  }

  function goUpDir() {
    if (files.query) return false;
    const deepest = deepestExpandedDir();
    if (!deepest) return false;
    files.expanded.delete(deepest);
    renderTree();
    focusPath(deepest) || focusPath(dirKey(parentPath(deepest)));
    return true;
  }

  function renderTree() {
    syncUpButton();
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
    if (isFile && window.PARFiles && window.PARFiles._openFile) window.PARFiles._openFile(target);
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

  window.PARFilesCore = {
    $, t, WORKSPACE_DRAG_MIME, HEAVY_DIRS, CODE_EXT, svg, ICONS, files, api,
    el, joinPath, parentPath, dirKey, activeSessionId, sessionQuerySuffix, loadRoot, fetchDir,
    loadTree, toggleDir, fileBadge, makeRow, closeAttachMenu, attachMenuContains, attachToComposer, openAttachMenu, renderDirChildren,
    renderSearchResults, renderTree, syncTabIndex, setActiveRow, focusPath, deepestExpandedDir, syncUpButton, goUpDir, onSearchInput, clearSearch, revealPath,
    visibleRows, moveFocus, onTreeKeydown, formatBytes, countLines, byteLength, flashNotice
  };
})();
