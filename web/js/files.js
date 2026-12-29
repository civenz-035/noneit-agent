/* Open file explorer — viewer, editor, picker and DOM wiring (after files_ops.js). */
(() => {
  "use strict";
  const {
    $, t, files, api, el, joinPath, activeSessionId, sessionQuerySuffix, loadRoot, loadTree,
    closeAttachMenu, attachMenuContains, openAttachMenu, renderTree, onSearchInput, revealPath, goUpDir,
    onTreeKeydown, formatBytes, countLines, byteLength, flashNotice
  } = window.PARFilesCore;
  let editor = null, editorPath = null, noticeTimer = null;
  const editorDefault = window.matchMedia("(max-width: 899px), (pointer: coarse)");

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
        mode: lower.endsWith(".md") && !editorDefault.matches ? "rendered" : "raw",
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
        mode: isMd && !editorDefault.matches ? "rendered" : "raw",
      };
      renderViewer();
    } catch (error) {
      files.view = { error: error.message };
      renderViewer();
    }
  }

  function disposeEditor() {
    if (window.PAREditorSelectionContext) window.PAREditorSelectionContext.detach(editor);
    if (editor) editor.dispose();
    editor = null;
    editorPath = null;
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
        window.PAREditorSelectionContext?.attach?.(editor);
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
    $("#files-up")?.addEventListener("click", () => goUpDir());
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
      if (window.PARFilesLayout) window.PARFilesLayout.onWideToggle();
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
      if (window.PAREditorSelectionContext?.attachCurrent?.()) return;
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
      if (
        typeof attachMenuContains === "function" &&
        !attachMenuContains(event.target)
      ) {
        closeAttachMenu();
      }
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
    _openFile: openFile,
    _layoutEditor: () => { if (editor) editor.layout(); },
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
