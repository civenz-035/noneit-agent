/* File explorer dialogs/search helpers: search results, reveal, keyboard nav, notices.
 * Classic script loaded immediately BEFORE files_ops.js.
 * Exposes window.PARFilesOpsDialogs.create(deps); files_ops.js re-exports on PARFilesCore.
 */
(() => {
  "use strict";

  function create(deps) {
    const {
      $, t, files, api, el, joinPath, parentPath, fetchDir, toggleDir, renderTree,
      focusPath, makeRow, sessionQuerySuffix,
    } = deps;

    let searchTimer = null;
    let noticeTimer = null;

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

    return {
      renderSearchResults,
      onSearchInput,
      clearSearch,
      revealPath,
      visibleRows,
      moveFocus,
      onTreeKeydown,
      formatBytes,
      countLines,
      byteLength,
      flashNotice,
    };
  }

  window.PARFilesOpsDialogs = { create };
})();
