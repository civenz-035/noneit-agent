/* Preview project selector: shows which folder inside the active workspace the
 * Preview tab renders and lets the user explicitly switch between projects
 * (workspace root or a detected app subfolder such as frontend/).
 * Classic script loaded before preview_app.js; exposes window.PARPreviewProjects.
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const state = {
    projects: [],
    selected: ".",
    workspaceRoot: "",
    appRoot: "",
    busy: false,
    bound: false,
  };

  function sessionId() {
    try {
      return (
        (window.PARWorkspacePicker && window.PARWorkspacePicker.getSessionId
          ? window.PARWorkspacePicker.getSessionId()
          : "") || ""
      );
    } catch (error) {
      return "";
    }
  }

  function query(extra) {
    const params = new URLSearchParams();
    const sid = sessionId();
    if (sid) params.set("session_id", sid);
    if (extra) {
      Object.entries(extra).forEach(([key, value]) => {
        if (value !== undefined && value !== null && value !== "") {
          params.set(key, String(value));
        }
      });
    }
    const text = params.toString();
    return text ? `?${text}` : "";
  }

  function api(path, options = {}) {
    const token = localStorage.getItem("par_api_token") || "";
    const headers = { ...(options.headers || {}) };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (options.body) headers["Content-Type"] = "application/json";
    return fetch(path, { credentials: "same-origin", ...options, headers });
  }

  function toast(message, type) {
    if (window.PARPreview && typeof window.PARPreview.toast === "function") {
      window.PARPreview.toast(message, type);
    }
  }

  function baseName(path) {
    const parts = String(path || "").split(/[\\/]/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : "workspace";
  }

  function optionLabel(entry) {
    if (entry.path === ".") {
      return `${t("โปรเจกต์หลัก (root)")} — ${entry.name || baseName(state.workspaceRoot)}`;
    }
    const kind = entry.framework || entry.kind;
    return kind && kind !== "static" ? `${entry.path} · ${kind}` : entry.path;
  }

  function render() {
    const select = $("#preview-project-select");
    if (select) {
      select.innerHTML = "";
      const entries = state.projects.length
        ? state.projects
        : [
            {
              path: state.selected || ".",
              name: baseName(state.workspaceRoot),
              has_app: false,
            },
          ];
      entries.forEach((entry) => {
        const option = document.createElement("option");
        option.value = entry.path;
        option.textContent = optionLabel(entry);
        option.title = entry.path;
        select.appendChild(option);
      });
      if (!entries.some((entry) => entry.path === state.selected)) {
        const option = document.createElement("option");
        option.value = state.selected;
        option.textContent = state.selected;
        select.appendChild(option);
      }
      select.value = state.selected || ".";
      select.disabled = state.busy || entries.length <= 1;
    }
    const pathEl = $("#preview-project-path");
    if (pathEl) {
      const shown = state.appRoot || state.workspaceRoot || "";
      pathEl.textContent = shown;
      pathEl.title = shown;
    }
  }

  function sync(data = {}) {
    if (Array.isArray(data.projects)) state.projects = data.projects;
    if (data.project !== undefined || data.selected !== undefined) {
      state.selected = data.project !== undefined ? data.project : data.selected;
    }
    if (data.workspace_root !== undefined) state.workspaceRoot = data.workspace_root || "";
    if (data.app_root !== undefined) state.appRoot = data.app_root || "";
    render();
  }

  async function choose(project) {
    if (state.busy || !project || project === state.selected) {
      render();
      return;
    }
    state.busy = true;
    render();
    try {
      const res = await api(`/api/agent/workspace/preview/projects/select${query()}`, {
        method: "POST",
        body: JSON.stringify({ project }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.busy = false;
      sync(data);
      if (window.PARPreviewApp && typeof window.PARPreviewApp.refresh === "function") {
        await window.PARPreviewApp.refresh();
      }
    } catch (error) {
      const msg = error.message || String(error);
      toast(t("สลับโปรเจกต์ไม่สำเร็จ: {message}", { message: msg }), "error");
    } finally {
      state.busy = false;
      render();
    }
  }

  function init() {
    if (state.bound) return;
    state.bound = true;
    const select = $("#preview-project-select");
    if (select) {
      select.addEventListener("change", (event) => {
        choose(event.target.value);
      });
    }
    document.addEventListener("par:session-workspace-change", () => {
      if (window.PARPreviewApp && typeof window.PARPreviewApp.refresh === "function") {
        window.PARPreviewApp.refresh();
      }
    });
  }

  window.PARPreviewProjects = {
    init,
    sync,
    query,
    choose,
    sessionId,
  };
})();
