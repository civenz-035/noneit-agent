/* Files panel + workspace picker (open folder / open file like an IDE).
 * Classic script (no build step) loaded after composer.js and before app.js.
 * Talks to /api/agent/workspace/{tree,file,root,browse}. app.js calls
 * PARFiles.init() once auth is settled.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const files = {
    root: "",
    rootSource: "env",
    path: ".",            // relative dir shown in the tree
    entries: [],
    query: "",
    expanded: new Set(),  // expanded dir paths
    view: null,           // { path, content, truncated, isMd, rendered }
    picker: { mode: "folder", path: "", parent: null },
  };

  function api(path, options) {
    return fetch(path, { credentials: "same-origin", ...options });
  }

  // ------------------------------------------------------------ tree

  async function loadRoot() {
    try {
      const res = await api("/api/agent/workspace/root");
      const data = await res.json();
      files.root = data.root || "";
      files.rootSource = data.source || "env";
      const label = $("#files-root-label");
      if (label) {
        label.textContent = files.root;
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

  async function loadTree(path) {
    const tree = $("#files-tree");
    if (!tree) return;
    try {
      const res = await api(`/api/agent/workspace/tree?path=${encodeURIComponent(path)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      files.path = data.path;
      files.entries = data.entries || [];
      renderTree();
    } catch (error) {
      tree.replaceChildren(
        el(t("โหลดไม่ได้: {message}", { message: error.message }), "files-empty")
      );
    }
  }

  function el(text, className) {
    const node = document.createElement("div");
    if (className) node.className = className;
    node.textContent = text;
    return node;
  }

  function entryIcon(entry) {
    if (entry.type === "dir") return "📁";
    return "📄";
  }

  function matches(entry) {
    if (!files.query) return true;
    return entry.name.toLowerCase().includes(files.query.toLowerCase());
  }

  function renderTree() {
    const tree = $("#files-tree");
    if (!tree) return;
    tree.replaceChildren();

    if (files.path !== ".") {
      const up = document.createElement("button");
      up.type = "button";
      up.className = "tree-row tree-up";
      up.textContent = "↩ ..";
      up.addEventListener("click", () => loadTree(parentPath(files.path)));
      tree.appendChild(up);
    }

    const shown = files.entries.filter(matches);
    if (shown.length === 0) {
      tree.appendChild(
        el(t(files.query ? "ไม่พบไฟล์" : "โฟลเดอร์ว่าง"), "files-empty")
      );
      return;
    }

    for (const entry of shown) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "tree-row";
      row.textContent = `${entryIcon(entry)} ${entry.name}`;
      if (entry.type === "dir") {
        row.classList.add("is-dir");
        row.addEventListener("click", () => {
          const next = joinPath(files.path, entry.name);
          if (files.expanded.has(next)) {
            files.expanded.delete(next);
            loadTree(files.path);
          } else {
            files.expanded.add(next);
            loadTree(next);
          }
        });
      } else {
        const rel = joinPath(files.path, entry.name);
        row.addEventListener("click", () => openFile(rel));
      }
      tree.appendChild(row);
    }
  }

  function joinPath(base, name) {
    if (!base || base === ".") return name;
    return `${base}/${name}`;
  }

  function parentPath(path) {
    const idx = path.lastIndexOf("/");
    return idx === -1 ? "." : path.slice(0, idx);
  }

  // ------------------------------------------------------------ viewer

  async function openFile(relPath) {
    const viewer = $("#files-viewer");
    const tree = $("#files-tree");
    if (!viewer || !tree) return;
    try {
      const res = await api(`/api/agent/workspace/file?path=${encodeURIComponent(relPath)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const content = data.content || "";
      const lineCount = content
        ? content.split(/\r?\n/).length - (content.endsWith("\n") ? 1 : 0)
        : 0;
      files.view = {
        path: data.path,
        content,
        size: data.size ?? content.length,
        lines: lineCount,
        truncated: data.truncated,
        isMd: data.path.toLowerCase().endsWith(".md"),
        mode: "rendered",
      };
      renderViewer();
      viewer.hidden = false;
      tree.hidden = true;
    } catch (error) {
      window.alert(t("เปิดไฟล์ไม่ได้: {message}", { message: error.message }));
    }
  }

  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return `${value} B`;
    return `${(value / 1024).toFixed(1)} KB`;
  }

  function renderViewer() {
    const view = files.view;
    if (!view) return;
    const mdBox = $("#files-viewer-md");
    const rawBox = $("#files-viewer-raw");
    const modeBox = $("#files-viewer-mode");
    $("#files-viewer-name").textContent = view.path;
    $("#files-viewer-meta").textContent = [
      t("{lines} บรรทัด", { lines: view.lines }),
      formatBytes(view.size),
      view.truncated ? t("ตัดที่ 64KB") : "",
    ]
      .filter(Boolean)
      .join(" · ");

    if (modeBox) {
      modeBox.hidden = !view.isMd;
      $("#files-mode-rendered")?.classList.toggle(
        "is-active",
        view.mode !== "raw"
      );
      $("#files-mode-raw")?.classList.toggle("is-active", view.mode === "raw");
    }

    if (view.isMd && view.mode !== "raw" && window.renderMarkdownSimple) {
      mdBox.innerHTML = window.renderMarkdownSimple(view.content);
      mdBox.hidden = false;
      rawBox.hidden = true;
    } else {
      rawBox.textContent = view.content;
      rawBox.hidden = false;
      mdBox.hidden = true;
    }
  }

  function closeViewer() {
    files.view = null;
    $("#files-viewer").hidden = true;
    $("#files-tree").hidden = false;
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
    if (!files.entries.length) loadTree(files.path);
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
        row.textContent = `${entryIcon(entry)} ${entry.name}`;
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
      files.path = ".";
      await loadRoot();
      await loadTree(".");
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
      files.path = ".";
      loadRoot().then(() => loadTree("."));
    });
    $("#files-open-folder")?.addEventListener("click", () => openPicker("folder"));
    $("#files-expand")?.addEventListener("click", () => {
      const wide = document.body.classList.toggle("files-wide");
      const btn = $("#files-expand");
      if (btn) {
        btn.textContent = wide ? "⤡" : "⤢";
        btn.title = t(wide ? "ย่อแผงไฟล์" : "ขยายแผงไฟล์");
        btn.setAttribute("aria-pressed", wide ? "true" : "false");
      }
    });
    $("#files-mode-rendered")?.addEventListener("click", () => {
      if (!files.view) return;
      files.view.mode = "rendered";
      renderViewer();
    });
    $("#files-mode-raw")?.addEventListener("click", () => {
      if (!files.view) return;
      files.view.mode = "raw";
      renderViewer();
    });
    $("#files-back")?.addEventListener("click", closeViewer);
    $("#files-search")?.addEventListener("input", (event) => {
      files.query = event.target.value.trim();
      renderTree();
    });
    $("#files-attach")?.addEventListener("click", () => {
      if (files.view) attachAndClose(files.view.path);
    });
    $("#files-copy")?.addEventListener("click", async () => {
      if (!files.view) return;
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
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !$("#ws-picker-modal").hidden) {
        $("#ws-picker-modal").hidden = true;
      }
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
    refresh: () => loadRoot().then(() => loadTree(files.path)),
  };

  // Retranslate the tree/viewer/picker chrome after a language switch.
  document.addEventListener("par:langchange", () => {
    loadRoot();
    if (files.view) renderViewer();
    else if (files.entries.length) renderTree();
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
