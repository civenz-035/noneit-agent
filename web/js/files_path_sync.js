/* File path sync & legacy workspace picker helper (loaded before files.js).
 * Exposes window.PARFilesPathSync for rename/delete migration and session resets.
 */
(() => {
  "use strict";

  let lastWorkspaceKey = "";
  const matchesPath = (c, target) => c === target || String(c || "").startsWith(`${target}/`);
  const remapKey = (k, oldP, newP) =>
    k === oldP ? newP : String(k).startsWith(`${oldP}/`) ? `${newP}${k.slice(oldP.length)}` : null;

  function migrateMap(map, oldPath, newPath) {
    if (!map) return;
    const moves = [];
    for (const [k, v] of map.entries()) {
      const next = remapKey(k, oldPath, newPath);
      if (next !== null) moves.push([k, next, v]);
    }
    for (const [k] of moves) map.delete(k);
    for (const [, nk, v] of moves) map.set(nk, v);
  }

  function deleteFromMap(map, targetPath) {
    if (!map) return;
    for (const k of Array.from(map.keys())) {
      if (matchesPath(k, targetPath)) map.delete(k);
    }
  }

  function applyRename(oldPath, newPath, ctx) {
    if (!oldPath || !newPath || oldPath === newPath || !ctx) return false;
    const { files, renderBreadcrumb, updateLangBadge, updateHeader, getEditor, renderTree } = ctx;
    migrateMap(files.dirty, oldPath, newPath);
    migrateMap(files.mtimes, oldPath, newPath);
    const view = files.view;
    if (view && !view.error && matchesPath(view.path, oldPath)) {
      const nextPath = remapKey(view.path, oldPath, newPath);
      if (nextPath) {
        view.path = nextPath;
        view.name = nextPath.split("/").pop() || nextPath;
        view.isMd = nextPath.toLowerCase().endsWith(".md") && !view.isBinary;
        renderBreadcrumb?.(nextPath);
        updateLangBadge?.(nextPath, view.isBinary);
        const editor = getEditor?.();
        if (editor?.setPath) editor.setPath(nextPath);
        updateHeader?.();
      }
    }
    renderTree?.();
    return true;
  }

  function applyDelete(targetPath, ctx) {
    if (!targetPath || !ctx) return false;
    const { files, disposeEditor, renderViewer, renderTree } = ctx;
    deleteFromMap(files.dirty, targetPath);
    deleteFromMap(files.mtimes, targetPath);
    if (files.view && !files.view.error && matchesPath(files.view.path, targetPath)) {
      files.view = null;
      disposeEditor?.();
      renderViewer?.();
      return true;
    }
    renderTree?.();
    return false;
  }

  function handleSessionChange(detail, ctx) {
    const key = window.PARWorkspaceHttp?.workspaceKey?.(detail) || "";
    if (key && key === lastWorkspaceKey) return false;
    lastWorkspaceKey = key;
    const { files, disposeEditor, renderViewer, loadRoot, loadTree } = ctx;
    files.view = null;
    files.dirty.clear(); files.mtimes.clear(); files.expanded.clear();
    disposeEditor?.();
    renderViewer?.();
    if (loadRoot && loadTree) loadRoot().then(() => loadTree({ force: true }));
    return true;
  }

  async function openPicker(mode, ctx) {
    if (mode === "folder" && window.PARWorkspacePicker?.open) return window.PARWorkspacePicker.open();
    const { $, t, files } = ctx;
    files.picker.mode = mode;
    $("#ws-picker-hint").textContent = t(
      mode === "folder" ? "เลือกโฟลเดอร์เพื่อตั้งเป็น workspace ของเอเจนต์" : "เลือกไฟล์เพื่อแนบเป็น context ของข้อความถัดไป"
    );
    $("#ws-picker-confirm").textContent = t(mode === "folder" ? "เปิดโฟลเดอร์นี้" : "แนบไฟล์นี้");
    $("#ws-picker-confirm").hidden = mode !== "folder";
    $("#ws-picker-error").textContent = "";
    $("#ws-picker-modal").hidden = false;
    await browsePicker(files.picker.path || "", ctx);
  }

  async function browsePicker(path, ctx) {
    const { $, t, files, api, el, joinPath } = ctx;
    const list = $("#ws-picker-list"), error = $("#ws-picker-error");
    error.textContent = "";
    list.replaceChildren(el(t("กำลังโหลด…"), "files-empty"));
    try {
      const res = await api(`/api/agent/workspace/browse?path=${encodeURIComponent(path)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      files.picker.path = data.path; files.picker.parent = data.parent;
      $("#ws-picker-path").value = data.path;
      list.replaceChildren();
      if (data.parent != null) {
        const up = document.createElement("button");
        up.type = "button"; up.className = "tree-row tree-up"; up.textContent = "↩ ..";
        up.addEventListener("click", () => browsePicker(data.parent, ctx));
        list.appendChild(up);
      }
      const entries = data.entries.filter((e) => e.type === "dir").concat(data.entries.filter((e) => e.type !== "dir"));
      for (const entry of entries) {
        const row = document.createElement("button");
        row.type = "button"; row.className = `tree-row${entry.type === "dir" ? " is-dir" : ""}`;
        row.textContent = `${entry.type === "dir" ? "📁" : "📄"} ${entry.name}`;
        const child = joinPath(data.path, entry.name);
        if (entry.type === "dir") row.addEventListener("click", () => browsePicker(child, ctx));
        else if (files.picker.mode === "file") row.addEventListener("click", () => attachAndClose(child, ctx));
        else row.classList.add("is-disabled");
        list.appendChild(row);
      }
      if (!list.children.length) list.appendChild(el(t("โฟลเดอร์ว่าง"), "files-empty"));
    } catch (err) {
      list.replaceChildren();
      error.textContent = t("เข้าไม่ได้: {message}", { message: err.message });
    }
  }

  async function attachAndClose(path, ctx) {
    ctx.$("#ws-picker-modal").hidden = true;
    if (window.PARComposer?.attachPath) await window.PARComposer.attachPath(path);
  }

  async function confirmFolder(ctx) {
    const { $, t, files, api, loadRoot, loadTree, disposeEditor } = ctx;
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
      files.expanded.clear(); files.dirty.clear(); files.mtimes.clear();
      files.view = null; disposeEditor?.();
      await loadRoot(); await loadTree({ force: true });
      document.dispatchEvent(new CustomEvent("par:workspaceroot"));
    } catch (err) {
      error.textContent = t("เปิดไม่ได้: {message}", { message: err.message });
    }
  }

  window.PARFilesPathSync = {
    matchesPath, remapKey, applyRename, applyDelete, handleSessionChange,
    openPicker, browsePicker, attachAndClose, confirmFolder,
    _resetKey() { lastWorkspaceKey = ""; },
  };
})();
