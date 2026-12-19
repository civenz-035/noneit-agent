/* Composer tools: model picker + workspace file attachments.
 * Classic script (no build step) loaded before app.js. app.js owns auth and
 * calls PARComposer.setModels() once /api/agent/models answers.
 */
(() => {
  "use strict";

  const MODEL_KEY = "par_selected_model";
  const MAX_FILES = 5;
  const MAX_TOTAL_CHARS = 60000;
  const WORKSPACE_DRAG_MIME = "application/x-par-workspace-path";
  const MAX_DROP_FILES = 30;
  const MAX_DROP_BYTES = 2 * 1024 * 1024;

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

    for (const item of state.attachments) {
      const isFolder = item.kind === "folder";
      const count = isFolder ? (item.files || []).length : 1;
      const chip = document.createElement("span");
      chip.className = "attach-chip" + (isFolder ? " attach-folder-chip" : "");
      chip.title = isFolder
        ? t(item.truncated ? "แนบโฟลเดอร์แล้ว ({count} ไฟล์, มีบางส่วนถูกตัดหรือข้าม)" : "แนบโฟลเดอร์แล้ว ({count} ไฟล์)", { count })
        : t(item.truncated ? "แนบแล้ว (ตัดที่ 64KB)" : "แนบเป็น context");

      if (isFolder) {
        const kind = document.createElement("span");
        kind.className = "attach-kind";
        kind.textContent = "DIR";
        chip.appendChild(kind);
      }

      const name = document.createElement("span");
      name.className = "attach-name";
      name.textContent = isFolder ? item.path + "/" : item.path;
      chip.appendChild(name);

      if (isFolder) {
        const badge = document.createElement("span");
        badge.className = "attach-count";
        badge.textContent = t("{count} ไฟล์", { count });
        chip.appendChild(badge);
      }

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "attach-remove";
      remove.textContent = "×";
      remove.title = t(isFolder ? "เอาโฟลเดอร์ออก" : "เอาไฟล์ออก");
      remove.setAttribute("aria-label", remove.title);
      remove.addEventListener("click", () => {
        state.attachments = state.attachments.filter((entry) => entry !== item);
        const meta = $("#attach-meta");
        if (meta) meta.textContent = "";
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
      for (const item of state.attachments) {
        if (item.kind === "folder") {
          const skip = item.skipped_count
            ? t(" (ข้าม {count} รายการที่ไม่ใช่ข้อความหรือเกินเพดาน)", {
                count: item.skipped_count,
              })
            : "";
          parts.push("### " + item.path + "/" + skip);
          for (const file of item.files || []) {
            const fence = fenceFor(file.content || "");
            const note = file.truncated ? t(" (ตัดเนื้อหาที่เกินขีดจำกัด)") : "";
            parts.push(
              "#### " + file.path + note + "\n" + fence + "\n" + (file.content || "") + "\n" + fence
            );
          }
          continue;
        }
        const fence = fenceFor(item.content || "");
        const note = item.truncated ? t(" (ตัดเนื้อหาที่เกิน 64KB)") : "";
        parts.push(
          "### " + item.path + note + "\n" + fence + "\n" + (item.content || "") + "\n" + fence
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

  function setAttachMeta(message, reveal = false) {
    const meta = $("#attach-meta");
    const row = $("#attach-row");
    if (meta) meta.textContent = message || "";
    if (row && reveal) row.hidden = false;
  }

  function attachmentChars(item) {
    if (item.kind === "folder") {
      return (item.files || []).reduce(
        (sum, file) => sum + 40 + String(file.path || "").length + String(file.content || "").length,
        40
      );
    }
    return 40 + String(item.path || "").length + String(item.content || "").length;
  }

  function totalAttachmentChars() {
    return state.attachments.reduce((sum, item) => sum + attachmentChars(item), 0);
  }

  function addAttachment(data) {
    if (!data || typeof data !== "object") {
      return { ok: false, message: t("แนบไม่ได้: ข้อมูลว่าง") };
    }
    const item =
      data.kind === "folder"
        ? { ...data, kind: "folder", files: Array.isArray(data.files) ? data.files : [] }
        : { ...data, kind: "file", content: String(data.content || "") };

    if (state.attachments.some((entry) => entry.kind === item.kind && entry.path === item.path)) {
      return {
        ok: false,
        duplicate: true,
        message: t(item.kind === "folder" ? "แนบโฟลเดอร์นี้แล้ว" : "แนบไฟล์นี้แล้ว"),
      };
    }
    if (state.attachments.length >= MAX_FILES) {
      return {
        ok: false,
        message: t("แนบได้สูงสุด {max} ไฟล์/โฟลเดอร์", { max: MAX_FILES }),
      };
    }
    if (totalAttachmentChars() + attachmentChars(item) > MAX_TOTAL_CHARS) {
      return {
        ok: false,
        message: t("เนื้อหารวมเกิน {kb}KB — เอารายการที่แนบไว้ออกก่อน", {
          kb: MAX_TOTAL_CHARS / 1000,
        }),
      };
    }

    state.attachments.push(item);
    renderAttachments();
    if (item.kind === "folder") {
      return {
        ok: true,
        item,
        message: t("แนบโฟลเดอร์แล้ว · {path} ({count} ไฟล์)", {
          path: item.path,
          count: (item.files || []).length,
        }),
      };
    }
    return {
      ok: true,
      item,
      message: item.truncated
        ? t("แนบแล้ว · {path} (ตัดที่ 64KB)", { path: item.path })
        : t("แนบแล้ว · {path}", { path: item.path }),
    };
  }

  const SECRET_FILE_NAMES = ["id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"];
  const SECRET_SUFFIXES = [".pem", ".key", ".p12", ".pfx", ".keystore", ".jks"];

  function isSecretName(name) {
    const lower = String(name || "").toLowerCase();
    return (
      lower === ".env" ||
      lower.startsWith(".env.") ||
      SECRET_FILE_NAMES.indexOf(lower) !== -1 ||
      SECRET_SUFFIXES.some((suffix) => lower.endsWith(suffix))
    );
  }

  function isSecretPath(path) {
    return String(path || "")
      .split(/[\\/]/)
      .filter(Boolean)
      .some(isSecretName);
  }

  async function fetchAttachment(path, kind) {
    if (kind !== "folder" && isSecretPath(path)) {
      throw new Error(t("ไฟล์ลับ เช่น .env หรือ private key"));
    }
    const endpoint =
      kind === "file"
        ? `/api/agent/workspace/file?path=${encodeURIComponent(path)}`
        : `/api/agent/workspace/attach?path=${encodeURIComponent(path)}`;
    const response = await state.fetchJson(endpoint);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    return kind === "file" ? { ...data, kind: "file" } : data;
  }

  async function attachPaths(rawPaths, options = {}) {
    const paths = [
      ...new Set((rawPaths || []).map((path) => String(path || "").trim()).filter(Boolean)),
    ];
    if (!paths.length) return { added: 0, errors: [], message: "" };

    if (!options.quiet) setAttachMeta(t("กำลังโหลด..."));
    let added = 0;
    const errors = [];
    const notices = [];
    for (const path of paths) {
      try {
        const data = await fetchAttachment(path, options.kind);
        const result = addAttachment(data);
        if (result.ok) {
          added += 1;
          notices.push(result.message);
        } else {
          errors.push(result.message);
        }
      } catch (error) {
        errors.push(t("แนบไม่ได้: {message}", { message: error.message }));
      }
    }

    let message;
    if (errors.length) {
      message = added
        ? t("แนบแล้ว {added} รายการ · {message}", { added, message: errors[0] })
        : errors[0];
    } else {
      message = added === 1 ? notices[0] : t("แนบแล้ว {added} รายการ", { added });
    }
    setAttachMeta(message, errors.length > 0);
    return { added, errors, message };
  }

  async function attachPath(rawPath) {
    const path = (rawPath || "").trim();
    if (!path) return { added: 0, errors: [], message: "" };
    const result = await attachPaths([path]);
    if (result.added > 0) {
      const input = $("#attach-path");
      if (input) input.value = "";
      const row = $("#attach-row");
      if (row) row.hidden = true;
    }
    return result;
  }

  function ensureDropOverlay() {
    let overlay = $("#attach-drop-overlay");
    if (overlay) return overlay;
    const main = document.querySelector(".main");
    if (!main) return null;
    overlay = document.createElement("div");
    overlay.id = "attach-drop-overlay";
    overlay.className = "attach-drop-overlay";
    overlay.hidden = true;
    overlay.setAttribute("aria-hidden", "true");
    const title = document.createElement("strong");
    title.textContent = t("วางเพื่อแนบกับแชท");
    const hint = document.createElement("span");
    hint.textContent = t("รองรับไฟล์และโฟลเดอร์ (สูงสุด 30 ไฟล์ ไฟล์ละไม่เกิน 64KB)");
    overlay.appendChild(title);
    overlay.appendChild(hint);
    main.appendChild(overlay);
    return overlay;
  }

  function dragPayload(event) {
    const types = event.dataTransfer && event.dataTransfer.types;
    if (!types) return false;
    const list = Array.from(types);
    return list.includes(WORKSPACE_DRAG_MIME) || list.includes("Files");
  }

  function entryFile(entry) {
    return new Promise((resolve, reject) => entry.file(resolve, reject));
  }

  function readEntryBatch(reader) {
    return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
  }

  async function collectEntry(entry, prefix) {
    if (entry.isFile) {
      const file = await entryFile(entry);
      return [{ path: prefix + entry.name, file }];
    }
    if (!entry.isDirectory) return [];
    const reader = entry.createReader();
    const children = [];
    for (;;) {
      const batch = await readEntryBatch(reader);
      if (!batch.length) break;
      children.push(...batch);
    }
    children.sort((a, b) => a.name.localeCompare(b.name));
    const out = [];
    for (const child of children) {
      out.push(...(await collectEntry(child, prefix + entry.name + "/")));
    }
    return out;
  }

  async function attachDropped(dataTransfer) {
    if (!dataTransfer) return { added: 0, errors: [], message: "" };
    const tops = [];
    for (const item of Array.from(dataTransfer.items || [])) {
      if (item.kind !== "file") continue;
      const entry = item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
      if (entry) tops.push(entry);
    }

    let entries = [];
    let isFolder = false;
    let root = "";
    try {
      if (tops.length) {
        isFolder = tops.length > 1 || tops[0].isDirectory;
        root = tops.length === 1 && tops[0].isDirectory ? tops[0].name : "";
        for (const top of tops) entries.push(...(await collectEntry(top, "")));
      } else {
        const files = Array.from(dataTransfer.files || []);
        isFolder = files.length > 1;
        entries = files.map((file) => ({ path: file.name, file }));
      }
    } catch (error) {
      const message = t("แนบไม่ได้: {message}", { message: error.message });
      setAttachMeta(message, true);
      return { added: 0, errors: [message], message };
    }

    const before = entries.length;
    entries = entries.filter((entry) => entry.file.size <= MAX_DROP_BYTES);
    const tooLarge = before - entries.length;
    const tooMany = Math.max(0, entries.length - MAX_DROP_FILES);
    entries = entries.slice(0, MAX_DROP_FILES);
    if (!entries.length) {
      const message = t("ไม่มีไฟล์ที่แนบได้ (ไฟล์ใหญ่เกิน 2MB {count} ไฟล์)", { count: tooLarge });
      setAttachMeta(message, true);
      return { added: 0, errors: [message], message };
    }

    setAttachMeta(t("กำลังโหลด..."));
    try {
      const form = new FormData();
      for (const entry of entries) {
        form.append("paths", entry.path);
        form.append("files", entry.file, entry.file.name);
      }
      form.append("is_folder", String(isFolder || entries.length > 1));
      form.append("root", root);
      const response = await state.fetchJson("/api/agent/workspace/upload", {
        method: "POST",
        body: form,
      });
      const data = await response.json();
      const result = addAttachment(data);
      const skipped = tooLarge + tooMany;
      let message = result.message;
      if (skipped > 0) {
        message += " · " + t("ข้าม {count} ไฟล์ (ใหญ่เกิน 2MB หรือเกิน 30 ไฟล์)", { count: skipped });
      }
      setAttachMeta(message, !result.ok || skipped > 0);
      return { added: result.ok ? 1 : 0, errors: result.ok ? [] : [message], message };
    } catch (error) {
      const message = t("แนบไม่ได้: {message}", { message: error.message });
      setAttachMeta(message, true);
      return { added: 0, errors: [message], message };
    }
  }

  function bindDragDrop() {
    const main = document.querySelector(".main");
    const overlay = ensureDropOverlay();
    if (!main || !overlay) return;
    let depth = 0;
    const show = () => {
      overlay.hidden = false;
      main.classList.add("is-attach-dragover");
    };
    const hide = () => {
      depth = 0;
      overlay.hidden = true;
      main.classList.remove("is-attach-dragover");
    };

    main.addEventListener("dragenter", (event) => {
      if (!dragPayload(event)) return;
      event.preventDefault();
      depth += 1;
      show();
    });
    main.addEventListener("dragover", (event) => {
      if (!dragPayload(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
      show();
    });
    main.addEventListener("dragleave", (event) => {
      if (!dragPayload(event)) return;
      depth = Math.max(0, depth - 1);
      if (!depth) hide();
    });
    main.addEventListener("drop", (event) => {
      if (!dragPayload(event)) return;
      event.preventDefault();
      hide();
      const workspacePath = event.dataTransfer
        ? event.dataTransfer.getData(WORKSPACE_DRAG_MIME)
        : "";
      if (workspacePath) {
        attachPaths([workspacePath]);
        return;
      }
      attachDropped(event.dataTransfer);
    });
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
    bindDragDrop();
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
    attachPaths,
    attachDropped,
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
      setAttachMeta("");
      renderAttachments();
    },
    syncPromptState,
  };
})();
