/* Composer mode + worker pickers. Classic script loaded before composer.js.
 * Options come from /api/shared/options; selection persists per shared session
 * through PATCH /api/shared/sessions/{id} and is sent with the next message.
 */
(function () {
  const DEFAULT_MODE = "guided";
  const DEFAULT_WORKER = "auto";

  const picker = {
    modes: [],
    workers: [],
    mode: DEFAULT_MODE,
    worker: DEFAULT_WORKER,
  };

  function apiBase() {
    return "/api";
  }

  function authHeaders() {
    const headers = { "Content-Type": "application/json" };
    try {
      const token = window.localStorage.getItem("par_api_token");
      if (token) headers.Authorization = `Bearer ${token}`;
    } catch (_error) {
      // localStorage unavailable: rely on the session cookie.
    }
    return headers;
  }

  function findOption(list, id) {
    return list.find((item) => item.id === id) || null;
  }

  function modeLabel(id) {
    const found = findOption(picker.modes, id);
    return found ? found.label : id;
  }

  function workerLabel(id) {
    const found = findOption(picker.workers, id);
    return found ? found.label : id;
  }

  function syncLabels() {
    const modeEl = document.getElementById("mode-label");
    const workerEl = document.getElementById("worker-label");
    if (modeEl) modeEl.textContent = modeLabel(picker.mode);
    if (workerEl) workerEl.textContent = workerLabel(picker.worker);
  }

  function renderMenu(menuEl, items, current, kind, onPick) {
    menuEl.replaceChildren();
    for (const item of items) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `dropdown-item model-option ${kind}-option${item.id === current ? " is-active" : ""}`;
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", String(item.id === current));
      button.dataset.value = item.id;

      const name = document.createElement("span");
      name.className = "model-name";
      name.textContent = item.label;
      button.appendChild(name);

      if (item.description) {
        const desc = document.createElement("span");
        desc.className = "option-desc";
        desc.textContent = item.description;
        button.appendChild(desc);
      }
      button.addEventListener("click", () => {
        onPick(item.id);
        if (window.PARComposerCore) window.PARComposerCore.closeMenus();
      });
      menuEl.appendChild(button);
    }
  }

  function renderAll() {
    const modeMenu = document.getElementById("mode-menu");
    const workerMenu = document.getElementById("worker-menu");
    if (modeMenu) renderMenu(modeMenu, picker.modes, picker.mode, "mode", setMode);
    if (workerMenu) {
      renderMenu(workerMenu, picker.workers, picker.worker, "worker", setWorker);
    }
    syncLabels();
  }

  function notifyChange() {
    document.dispatchEvent(
      new CustomEvent("par:mode-worker-change", {
        detail: { mode: picker.mode, worker: picker.worker },
      })
    );
  }

  function setMode(id) {
    if (!id || id === picker.mode) return;
    picker.mode = id;
    picker.touched = true;
    renderAll();
    notifyChange();
  }

  function setWorker(id) {
    if (!id || id === picker.worker) return;
    picker.worker = id;
    picker.touched = true;
    renderAll();
    notifyChange();
  }

  function setSession(mode, worker) {
    picker.mode = mode || picker.mode || DEFAULT_MODE;
    picker.worker = worker || DEFAULT_WORKER;
    renderAll();
  }

  function reset() {
    picker.mode = picker.defaultMode || DEFAULT_MODE;
    picker.worker = DEFAULT_WORKER;
    renderAll();
  }

  async function loadOptions() {
    try {
      const response = await fetch(`${apiBase()}/shared/options`, {
        headers: authHeaders(),
        credentials: "same-origin",
      });
      if (!response.ok) return;
      const data = await response.json();
      if (Array.isArray(data.modes) && data.modes.length) {
        picker.modes = data.modes;
      }
      if (Array.isArray(data.workers) && data.workers.length) {
        picker.workers = data.workers;
      }
      picker.defaultMode = data.default_mode || DEFAULT_MODE;
      if (!picker.touched) picker.mode = picker.defaultMode;
      renderAll();
    } catch (_error) {
      // Keep the pickers usable with default labels if options fail to load.
    }
  }

  function bind() {
    const modeBtn = document.getElementById("mode-picker");
    const workerBtn = document.getElementById("worker-picker");
    if (modeBtn) {
      modeBtn.addEventListener("click", () =>
        window.PARComposerCore.toggleMenu("#mode-picker", "#mode-menu")
      );
    }
    if (workerBtn) {
      workerBtn.addEventListener("click", () =>
        window.PARComposerCore.toggleMenu("#worker-picker", "#worker-menu")
      );
    }
    renderAll();
    loadOptions();
  }

  window.PARComposerMode = {
    bind,
    getMode: () => picker.mode,
    getWorker: () => picker.worker,
    setMode,
    setWorker,
    setSession,
    reset,
    reload: loadOptions,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();
