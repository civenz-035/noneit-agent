/* Composer tools: model picker + workspace file attachments.
 * Classic script (no build step) loaded before app.js. app.js owns auth and
 * calls PARComposer.setModels() once /api/agent/models answers.
 */
(() => {
  "use strict";

  const MODEL_KEY = "par_selected_model";
  const MAX_FILES = 5;

  const state = {
    models: [],
    defaultModel: "",
    model: localStorage.getItem(MODEL_KEY) || "",
    attachments: [],
    uiAttachments: [],
    fetchJson: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  // ------------------------------------------------------------- menus

  function closeMenus() {
    for (const menu of document.querySelectorAll(".composer .dropdown")) {
      menu.hidden = true;
    }
    for (const id of ["#attach-btn", "#model-picker"]) {
      const button = $(id);
      if (button) button.setAttribute("aria-expanded", "false");
    }
  }

  function toggleMenu(buttonSel, menuSel) {
    const button = $(buttonSel);
    const menu = $(menuSel);
    if (!button || !menu) return;
    const willOpen = menu.hidden;
    closeMenus();
    menu.hidden = !willOpen;
    button.setAttribute("aria-expanded", String(willOpen));
  }

  // --------------------------------------------------------- model picker

  function badgeFor(id) {
    return /free/i.test(id) ? "Free" : "";
  }

  function syncModelLabel() {
    const label = $("#model-label");
    if (label) label.textContent = state.model || "default";
    const badge = $("#model-badge");
    if (badge) badge.hidden = !badgeFor(state.model);
  }

  function renderModelMenu() {
    const menu = $("#model-menu");
    if (!menu) return;
    menu.replaceChildren();

    const models = state.models.length
      ? state.models
      : [{ id: state.defaultModel || "default" }];

    for (const item of models) {
      const option = document.createElement("button");
      option.type = "button";
      option.className = "model-option";
      option.setAttribute("role", "option");
      option.dataset.model = item.id;
      if (item.id === state.model) {
        option.classList.add("is-active");
        option.setAttribute("aria-selected", "true");
      }

      const name = document.createElement("span");
      name.className = "model-name";
      name.textContent = item.id;
      option.appendChild(name);

      const badgeText = badgeFor(item.id);
      if (badgeText) {
        const badge = document.createElement("span");
        badge.className = "model-badge";
        badge.textContent = badgeText;
        option.appendChild(badge);
      }

      option.addEventListener("click", () => selectModel(item.id));
      menu.appendChild(option);
    }
  }

  function selectModel(id) {
    if (!id) return;
    state.model = id;
    localStorage.setItem(MODEL_KEY, id);
    syncModelLabel();
    renderModelMenu();
    closeMenus();
  }

  function setModels(payload) {
    const models = (payload && payload.models) || [];
    state.models = models;
    state.defaultModel = (payload && payload.default_model) || "";
    const ids = models.map((item) => item.id);

    if (!state.model || (ids.length && ids.indexOf(state.model) === -1)) {
      state.model =
        state.defaultModel && ids.indexOf(state.defaultModel) !== -1
          ? state.defaultModel
          : ids[0] || state.defaultModel || "";
      if (state.model) localStorage.setItem(MODEL_KEY, state.model);
    }

    syncModelLabel();
    renderModelMenu();
  }

  // ---------------------------------------------------------- attachments

  function renderAttachments() {
    const box = $("#attachments");
    if (!box) return;
    box.replaceChildren();
    box.hidden = state.attachments.length === 0 && state.uiAttachments.length === 0;

    for (const file of state.attachments) {
      const chip = document.createElement("span");
      chip.className = "attach-chip";
      chip.title = t(file.truncated ? "แนบแล้ว (ตัดที่ 64KB)" : "แนบเป็น context");

      const name = document.createElement("span");
      name.textContent = file.path;
      chip.appendChild(name);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "attach-remove";
      remove.textContent = "×";
      remove.title = t("เอาไฟล์ออก");
      remove.addEventListener("click", () => {
        state.attachments = state.attachments.filter((item) => item !== file);
        renderAttachments();
      });
      chip.appendChild(remove);
      box.appendChild(chip);
    }

    for (const item of state.uiAttachments) {
      const chip = document.createElement("span");
      chip.className = "attach-chip attach-element-chip";
      chip.dataset.selector = item.selector || "";
      chip.title = item.comment || "";

      const icon = document.createElement("span");
      icon.className = "attach-element-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "◎";
      chip.appendChild(icon);

      const name = document.createElement("span");
      name.className = "attach-element-selector";
      name.textContent = item.selector || "element";
      chip.appendChild(name);

      if (item.device) {
        const device = document.createElement("span");
        device.className = "attach-element-device";
        device.textContent = item.device;
        chip.appendChild(device);
      }

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "attach-remove";
      remove.textContent = "×";
      remove.title = t("เอาองค์ประกอบออก");
      remove.setAttribute("aria-label", t("เอาองค์ประกอบออก"));
      remove.addEventListener("click", () => {
        state.uiAttachments = state.uiAttachments.filter((entry) => entry !== item);
        renderAttachments();
      });
      chip.appendChild(remove);
      box.appendChild(chip);
    }
  }

  function fenceFor(text) {
    return text.indexOf("```") === -1 ? "```" : "````";
  }

  function getWorkspaceContext() {
    if (state.attachments.length === 0 && state.uiAttachments.length === 0) return "";
    const parts = [];
    if (state.attachments.length) {
      parts.push(t("ไฟล์ที่แนบจาก workspace:"));
      for (const file of state.attachments) {
        const fence = fenceFor(file.content);
        const note = file.truncated ? t(" (ตัดเนื้อหาที่เกิน 64KB)") : "";
        parts.push(
          "### " + file.path + note + "\n" + fence + "\n" + file.content + "\n" + fence
        );
      }
    }
    if (state.uiAttachments.length) {
      parts.push(t("องค์ประกอบ UI ที่แนบจาก Inspector:"));
      for (const item of state.uiAttachments) {
        const heading = "### " + item.selector + (item.device ? " — " + item.device : "");
        const json = JSON.stringify(item, null, 2);
        const fence = fenceFor(json);
        parts.push(
          heading + "\n" + t("คอมเมนต์:") + " " + item.comment + "\n" + fence + "json\n" + json + "\n" + fence
        );
      }
    }
    return parts.join("\n\n");
  }

  function attachUiElement(context) {
    if (!context || typeof context !== "object") return;
    state.uiAttachments.push({
      source: context.source || "ui-inspector",
      tab: context.tab || "",
      url: context.url || "",
      device: context.device || "",
      selector: context.selector || "",
      path: context.path || "",
      tag: context.tag || "",
      id: context.id || "",
      classes: Array.isArray(context.classes) ? context.classes : [],
      text: context.text || "",
      rect: context.rect || null,
      styles: context.styles || null,
      accessibility: context.accessibility || null,
      comment: String(context.comment || "").trim(),
      capturedAt: context.capturedAt || new Date().toISOString(),
    });
    renderAttachments();
    const row = $("#attach-row");
    if (row) row.hidden = true;
  }

  async function attachPath(rawPath) {
    const path = (rawPath || "").trim();
    if (!path) return;
    const meta = $("#attach-meta");

    if (state.attachments.length >= MAX_FILES) {
      if (meta)
        meta.textContent = t("แนบได้สูงสุด {max} ไฟล์", { max: MAX_FILES });
      return;
    }
    if (state.attachments.some((file) => file.path === path)) {
      if (meta) meta.textContent = t("แนบไฟล์นี้แล้ว");
      return;
    }

    if (meta) meta.textContent = t("กำลังโหลด...");
    try {
      const response = await state.fetchJson(
        `/api/agent/workspace/file?path=${encodeURIComponent(path)}`
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);

      state.attachments.push(data);
      renderAttachments();
      const input = $("#attach-path");
      if (input) input.value = "";
      const row = $("#attach-row");
      if (row) row.hidden = true;
      if (meta) {
        meta.textContent = data.truncated
          ? t("แนบแล้ว · {path} (ตัดที่ 64KB)", { path: data.path })
          : t("แนบแล้ว · {path}", { path: data.path });
      }
    } catch (error) {
      if (meta)
        meta.textContent = t("แนบไม่ได้: {message}", {
          message: error.message,
        });
    }
  }

  function showAttachRow() {
    closeMenus();
    const row = $("#attach-row");
    if (!row) return;
    row.hidden = false;
    const input = $("#attach-path");
    if (input) input.focus();
  }

  // ---------------------------------------------------------- slash menu

  const slash = { items: [], index: 0, loaded: false };

  async function loadCommands() {
    if (slash.loaded) return;
    slash.loaded = true;
    try {
      const response = await state.fetchJson("/api/commands");
      const data = await response.json();
      const merged = [].concat(data.builtin || [], data.workflows || []);
      slash.items = merged.filter((item) => item && item.name);
    } catch (error) {
      slash.items = [];
    }
  }

  function slashQuery() {
    const prompt = $("#prompt");
    if (!prompt) return null;
    const caret = prompt.selectionStart || 0;
    const match = /^\/([A-Za-z0-9_-]*)$/.exec(prompt.value.slice(0, caret));
    return match ? match[1].toLowerCase() : null;
  }

  function slashMatches(query) {
    const scored = [];
    for (const item of slash.items) {
      const name = String(item.name).toLowerCase();
      if (name.startsWith(query)) scored.push({ item, rank: 0 });
      else if (name.indexOf(query) !== -1) scored.push({ item, rank: 1 });
      else if (String(item.description || "").toLowerCase().indexOf(query) !== -1)
        scored.push({ item, rank: 2 });
    }
    scored.sort((a, b) => a.rank - b.rank || a.item.name.localeCompare(b.item.name));
    return scored.slice(0, 8).map((entry) => entry.item);
  }

  function closeSlash() {
    const menu = $("#slash-menu");
    if (menu) menu.hidden = true;
    slash.index = 0;
    const prompt = $("#prompt");
    if (prompt) prompt.setAttribute("aria-expanded", "false");
  }

  function renderSlashMenu(matches) {
    const menu = $("#slash-menu");
    if (!menu) return;
    menu.replaceChildren();
    if (!matches.length) {
      closeSlash();
      return;
    }
    slash.index = Math.min(slash.index, matches.length - 1);

    matches.forEach((item, i) => {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "slash-item" + (i === slash.index ? " is-active" : "");
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", String(i === slash.index));
      row.dataset.command = item.name;

      const name = document.createElement("span");
      name.className = "slash-name";
      name.textContent = "/" + item.name;
      row.appendChild(name);

      const desc = document.createElement("span");
      desc.className = "slash-desc";
      desc.textContent = item.description || "";
      row.appendChild(desc);

      row.addEventListener("mousedown", (event) => {
        event.preventDefault();
        acceptSlash(item);
      });
      menu.appendChild(row);
    });
    menu.hidden = false;
    const prompt = $("#prompt");
    if (prompt) prompt.setAttribute("aria-expanded", "true");
  }

  function updateSlash() {
    if (!slash.loaded) {
      loadCommands().then(updateSlash);
      return;
    }
    const query = slashQuery();
    if (query === null) {
      closeSlash();
      return;
    }
    renderSlashMenu(slashMatches(query));
  }

  function acceptSlash(item) {
    const prompt = $("#prompt");
    if (!prompt || !item) return;
    prompt.value = "/" + item.name + " ";
    const caret = prompt.value.length;
    prompt.setSelectionRange(caret, caret);
    prompt.focus();
    closeSlash();
    prompt.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function moveSlash(step) {
    const menu = $("#slash-menu");
    if (!menu || menu.hidden) return;
    const count = menu.children.length;
    if (!count) return;
    slash.index = (slash.index + step + count) % count;
    renderSlashMenu(slashMatches(slashQuery() || ""));
  }

  function onPromptKeydown(event) {
    const menu = $("#slash-menu");
    if (!menu || menu.hidden) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      moveSlash(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      moveSlash(-1);
    } else if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.stopImmediatePropagation();
      const active = menu.querySelector(".slash-item.is-active");
      if (active) {
        const item = slash.items.find((c) => c.name === active.dataset.command);
        acceptSlash(item);
      }
    } else if (event.key === "Tab" || event.key === "Escape") {
      event.preventDefault();
      if (event.key === "Escape") closeSlash();
      else {
        const active = menu.querySelector(".slash-item.is-active");
        if (active) {
          const item = slash.items.find((c) => c.name === active.dataset.command);
          acceptSlash(item);
        }
      }
    }
  }

  // -------------------------------------------------------------- wiring

  function bind() {
    const attachBtn = $("#attach-btn");
    if (attachBtn) {
      attachBtn.addEventListener("click", () =>
        toggleMenu("#attach-btn", "#attach-menu")
      );
    }
    const modelPicker = $("#model-picker");
    if (modelPicker) {
      modelPicker.addEventListener("click", () =>
        toggleMenu("#model-picker", "#model-menu")
      );
    }
    const attachFile = $("#attach-file");
    if (attachFile) attachFile.addEventListener("click", showAttachRow);

    const openFolder = $("#attach-open-folder");
    if (openFolder) {
      openFolder.addEventListener("click", () => {
        closeMenus();
        if (window.PARFiles) window.PARFiles.openPicker("folder");
      });
    }
    const openFile = $("#attach-open-file");
    if (openFile) {
      openFile.addEventListener("click", () => {
        closeMenus();
        if (window.PARFiles) window.PARFiles.openPicker("file");
      });
    }

    const submit = $("#attach-submit");
    if (submit) {
      submit.addEventListener("click", () => {
        const input = $("#attach-path");
        attachPath(input ? input.value : "");
      });
    }
    const cancel = $("#attach-cancel");
    if (cancel) {
      cancel.addEventListener("click", () => {
        const row = $("#attach-row");
        if (row) row.hidden = true;
        const meta = $("#attach-meta");
        if (meta) meta.textContent = "";
      });
    }
    const input = $("#attach-path");
    if (input) {
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          attachPath(input.value);
        }
        if (event.key === "Escape") {
          const row = $("#attach-row");
          if (row) row.hidden = true;
        }
      });
    }

    document.addEventListener("click", (event) => {
      if (!event.target.closest(".composer .menu-wrap")) closeMenus();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closeMenus();
        closeSlash();
      }
    });

    const prompt = $("#prompt");
    if (prompt) {
      prompt.addEventListener("keydown", onPromptKeydown);
      prompt.addEventListener("input", updateSlash);
      prompt.addEventListener("click", updateSlash);
      prompt.addEventListener("blur", () => {
        window.setTimeout(closeSlash, 120);
      });
      bindPromptState(prompt);
    }
  }

  function syncPromptState() {
    const form = $("#composer");
    const prompt = $("#prompt");
    if (!form || !prompt) return;
    const hasText = prompt.value.trim().length > 0;
    form.classList.toggle("has-text", hasText);
    form.classList.toggle("is-busy", Boolean(prompt.disabled));
  }

  function bindPromptState(prompt) {
    const descriptor = Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value"
    );
    if (descriptor && descriptor.set && !prompt.dataset.composerStateBound) {
      prompt.dataset.composerStateBound = "1";
      Object.defineProperty(prompt, "value", {
        configurable: true,
        enumerable: true,
        get() {
          return descriptor.get.call(this);
        },
        set(next) {
          descriptor.set.call(this, next);
          syncPromptState();
        },
      });
    }
    prompt.addEventListener("input", syncPromptState);
    const observer = new MutationObserver(syncPromptState);
    observer.observe(prompt, { attributes: true, attributeFilter: ["disabled"] });
    syncPromptState();
  }

  window.PARComposer = {
    init(options = {}) {
      state.fetchJson =
        options.fetchJson || ((path) => fetch(path, { credentials: "same-origin" }));
      bind();
      loadCommands();
      syncModelLabel();
      renderModelMenu();
    },
    setModels,
    attachPath,
    setWorkspaceRoot(root) {
      state.workspaceRoot = root || "";
    },
    getModel() {
      return state.model;
    },
    getWorkspaceContext,
    attachUiElement,
    clearAttachments() {
      state.attachments = [];
      state.uiAttachments = [];
      renderAttachments();
    },
    syncPromptState,
  };
})();
