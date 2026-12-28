/* Interactive Vault secret manager UI.
 * Classic script exposing window.PARVaultUI; mounted into the Vault settings pane.
 */
(function () {
  "use strict";

  const KEY_RE = /^[A-Z][A-Z0-9_]{0,63}$/;
  const state = {
    items: [],
    query: "",
    loading: false,
    editor: null,
    confirmDelete: null,
    busy: false,
    mounted: false,
    loadToken: 0,
  };
  const refs = {};

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function button(label, cls, onClick) {
    const btn = el("button", "chip-btn" + (cls ? " " + cls : ""), label);
    btn.type = "button";
    btn.addEventListener("click", onClick);
    return btn;
  }

  async function api(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    const headers = Object.assign(
      opts.body ? { "Content-Type": "application/json" } : {},
      opts.headers || {}
    );
    const response = await fetch(path, Object.assign({}, opts, { headers }));
    let data = null;
    try {
      data = await response.json();
    } catch (_error) {
      data = null;
    }
    if (!response.ok) {
      const detail = data && (data.detail || data.error);
      const msg = typeof detail === "string" ? detail : `HTTP ${response.status}`;
      throw new Error(msg);
    }
    return data || {};
  }

  function setStatus(message, kind) {
    if (!refs.status) return;
    refs.status.textContent = message || "";
    refs.status.className = "vault-status" + (kind ? " " + kind : "");
  }

  function formatUpdated(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    const diffSec = Math.round((date.getTime() - Date.now()) / 1000);
    const abs = Math.abs(diffSec);
    const lang = document.documentElement.lang || "en";
    try {
      const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
      if (abs < 60) return rtf.format(diffSec, "second");
      if (abs < 3600) return rtf.format(Math.round(diffSec / 60), "minute");
      if (abs < 86400) return rtf.format(Math.round(diffSec / 3600), "hour");
      if (abs < 2592000) return rtf.format(Math.round(diffSec / 86400), "day");
    } catch (_error) {
      // fall through to absolute date
    }
    return date.toLocaleString();
  }

  function normalizeKeyInput(raw) {
    return String(raw || "").trim().toUpperCase();
  }

  function filteredItems() {
    const q = state.query.trim().toLowerCase();
    if (!q) return state.items;
    return state.items.filter((item) => {
      const hay = [item.key, item.description, item.placeholder]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }

  function updateCount() {
    if (!refs.count) return;
    const shown = filteredItems().length;
    const total = state.items.length;
    refs.count.textContent = state.query.trim()
      ? `${shown} of ${total} keys`
      : `${total} ${total === 1 ? "key" : "keys"}`;
  }

  async function copyPlaceholder(placeholder) {
    try {
      if (!navigator.clipboard || !navigator.clipboard.writeText) {
        throw new Error("Clipboard unavailable");
      }
      await navigator.clipboard.writeText(placeholder);
      setStatus(`Copied ${placeholder}`, "is-ok");
    } catch (_error) {
      setStatus("Could not access clipboard. Select and copy the placeholder manually.", "is-error");
    }
  }

  function insertPlaceholder(placeholder) {
    const prompt = document.getElementById("prompt");
    if (!prompt) {
      setStatus("Chat input was not found.", "is-error");
      return;
    }
    const current = prompt.value || "";
    const needsSpace = current.length > 0 && !/\s$/.test(current);
    prompt.value = current + (needsSpace ? " " : "") + placeholder;
    prompt.dispatchEvent(new Event("input", { bubbles: true }));
    const close = document.getElementById("settings-close");
    if (close) close.click();
    prompt.focus();
    try {
      prompt.setSelectionRange(prompt.value.length, prompt.value.length);
    } catch (_error) {
      // ignore unsupported selection
    }
  }

  function openEditor(key, mode) {
    state.editor = { key, mode, error: "" };
    state.confirmDelete = null;
    renderList();
    const selector = `.vault-inline-input[data-key="${CSS.escape(key)}"]`;
    const input = refs.list.querySelector(selector);
    if (input) input.focus();
  }

  function closeEditor() {
    state.editor = null;
    state.confirmDelete = null;
    renderList();
  }

  function editorBlock(item) {
    const editor = state.editor;
    const wrap = el("div", "vault-inline-form");
    wrap.dataset.role = "editor";
    if (editor.mode === "rotate") {
      const valueInput = el("input", "vault-input vault-inline-input");
      valueInput.type = "password";
      valueInput.autocomplete = "new-password";
      valueInput.placeholder = "New secret value (required)";
      valueInput.dataset.key = item.key;
      valueInput.dataset.field = "value";
      wrap.appendChild(valueInput);
    }
    if (editor.mode === "edit") {
      const descInput = el("input", "vault-input vault-inline-input");
      descInput.type = "text";
      descInput.maxLength = 200;
      descInput.placeholder = "Description (optional, max 200 chars)";
      descInput.value = item.description || "";
      descInput.dataset.key = item.key;
      descInput.dataset.field = "description";
      wrap.appendChild(descInput);
    }
    if (editor.error) wrap.appendChild(el("p", "vault-inline-error", editor.error));
    const actions = el("div", "vault-inline-actions");
    const save = button(
      editor.mode === "rotate" ? "Save new value" : "Save description",
      "btn-primary",
      () => submitEditor(item)
    );
    save.disabled = state.busy;
    actions.appendChild(save);
    actions.appendChild(button("Cancel", "", closeEditor));
    wrap.appendChild(actions);
    return wrap;
  }

  async function submitEditor(item) {
    if (!state.editor || !refs.list) return;
    const editor = state.editor;
    const inputs = Array.from(
      refs.list.querySelectorAll(".vault-inline-input")
    );
    const payload = {};
    for (const input of inputs) {
      if (input.dataset.field === "value") {
        const value = input.value;
        if (!value || !value.trim()) {
          editor.error = "Enter a new secret value before saving.";
          renderList();
          return;
        }
        payload.value = value;
      } else if (input.dataset.field === "description") {
        payload.description = input.value;
      }
    }
    state.busy = true;
    renderList();
    setStatus(editor.mode === "rotate" ? "Rotating secret..." : "Saving metadata...");
    try {
      await api(`/api/vault/${encodeURIComponent(item.key)}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      state.editor = null;
      state.busy = false;
      setStatus(
        editor.mode === "rotate"
          ? `Rotated ${item.key}. Old value is no longer stored.`
          : `Updated description for ${item.key}.`,
        "is-ok"
      );
      await load(true);
    } catch (error) {
      editor.error = error.message;
      state.busy = false;
      renderList();
    }
  }

  function deleteBlock(item) {
    const wrap = el("div", "vault-confirm");
    wrap.appendChild(
      el("span", "vault-confirm-text", `Delete ${item.key}? This cannot be undone.`)
    );
    const actions = el("div", "vault-inline-actions");
    const confirm = button("Confirm delete", "vault-danger-btn", () => deleteKey(item.key));
    confirm.disabled = state.busy;
    actions.appendChild(confirm);
    actions.appendChild(button("Cancel", "", closeEditor));
    wrap.appendChild(actions);
    return wrap;
  }

  async function deleteKey(key) {
    state.busy = true;
    renderList();
    setStatus(`Deleting ${key}...`);
    try {
      await api(`/api/vault/${encodeURIComponent(key)}`, { method: "DELETE" });
      state.confirmDelete = null;
      state.editor = null;
      state.busy = false;
      setStatus(`Deleted ${key}.`, "is-ok");
      await load(true);
    } catch (error) {
      state.busy = false;
      state.confirmDelete = null;
      setStatus(error.message, "is-error");
      renderList();
    }
  }

  function renderCard(item) {
    const card = el("article", "vault-card");
    card.dataset.key = item.key;

    const head = el("div", "vault-card-head");
    head.appendChild(el("code", "vault-key", item.key));
    head.appendChild(el("span", "vault-hint", item.hint || `•••••••• (${item.length || 0} chars)`));
    card.appendChild(head);

    const placeholderRow = el("div", "vault-placeholder-row");
    placeholderRow.appendChild(el("code", "vault-placeholder", item.placeholder));
    placeholderRow.appendChild(button("Copy", "", () => copyPlaceholder(item.placeholder)));
    placeholderRow.appendChild(
      button("Insert placeholder", "btn-primary", () => insertPlaceholder(item.placeholder))
    );
    card.appendChild(placeholderRow);

    card.appendChild(
      el(
        "p",
        item.description ? "vault-desc" : "vault-desc is-empty",
        item.description || "No description"
      )
    );
    card.appendChild(
      el("p", "vault-meta", `Updated ${formatUpdated(item.updated_at) || "unknown"}`)
    );

    if (state.editor && state.editor.key === item.key) {
      card.appendChild(editorBlock(item));
    } else if (state.confirmDelete === item.key) {
      card.appendChild(deleteBlock(item));
    } else {
      const actions = el("div", "vault-actions");
      actions.appendChild(button("Insert placeholder", "vault-mobile-insert", () => insertPlaceholder(item.placeholder)));
      actions.appendChild(button("Rotate", "", () => openEditor(item.key, "rotate")));
      actions.appendChild(button("Edit description", "", () => openEditor(item.key, "edit")));
      actions.appendChild(
        button("Delete", "vault-danger-btn", () => {
          state.confirmDelete = item.key;
          state.editor = null;
          renderList();
        })
      );
      card.appendChild(actions);
    }
    return card;
  }

  function renderList() {
    if (!refs.list) return;
    updateCount();
    const items = filteredItems();
    const nodes = [];
    if (state.loading && !state.items.length) {
      nodes.push(el("p", "vault-empty", "Loading vault..."));
    } else if (!items.length) {
      nodes.push(
        el(
          "p",
          "vault-empty",
          state.items.length
            ? "No secrets match your search."
            : "No secrets yet. Add your first key above."
        )
      );
    } else {
      for (const item of items) nodes.push(renderCard(item));
    }
    refs.list.replaceChildren(...nodes);
  }

  async function load(silent) {
    const token = ++state.loadToken;
    state.loading = true;
    if (!silent) renderList();
    try {
      const data = await api("/api/vault");
      if (token !== state.loadToken) return;
      state.items = Array.isArray(data.items) ? data.items : [];
      state.loading = false;
      if (data.unlocked === false) {
        setStatus("Vault encryption key is missing for an existing vault store.", "is-error");
      } else if (!silent) {
        setStatus("");
      }
      renderList();
    } catch (error) {
      if (token !== state.loadToken) return;
      state.loading = false;
      state.items = [];
      renderList();
      setStatus(error.message, "is-error");
    }
  }

  async function submitAdd(event) {
    if (event && event.preventDefault) event.preventDefault();
    if (!refs.addForm || state.busy) return;
    const key = normalizeKeyInput(refs.keyInput.value);
    const value = refs.valueInput.value;
    const description = refs.descInput.value.trim();
    if (!KEY_RE.test(key)) {
      setStatus("Key must start with a letter and use only A-Z, 0-9, underscores (max 64).", "is-error");
      refs.keyInput.focus();
      return;
    }
    if (!value || !value.trim()) {
      setStatus("Secret value is required.", "is-error");
      refs.valueInput.focus();
      return;
    }
    state.busy = true;
    refs.addBtn.disabled = true;
    setStatus(`Saving ${key}...`);
    try {
      await api(`/api/vault/${encodeURIComponent(key)}`, {
        method: "PUT",
        body: JSON.stringify({ value, description }),
      });
      refs.keyInput.value = "";
      refs.valueInput.value = "";
      refs.descInput.value = "";
      setStatus(`Saved ${key}.`, "is-ok");
      state.busy = false;
      refs.addBtn.disabled = false;
      await load(true);
    } catch (error) {
      state.busy = false;
      refs.addBtn.disabled = false;
      setStatus(error.message, "is-error");
    }
  }

  function mount() {
    if (state.mounted) return;
    const pane = document.querySelector('[data-settings-pane="vault"]');
    const list = document.getElementById("vault-list");
    if (!pane || !list) return;
    state.mounted = true;
    refs.list = list;
    list.classList.add("vault-list");

    const legacySave = document.getElementById("vault-save-btn");
    if (legacySave) {
      legacySave.hidden = true;
      legacySave.style.display = "none";
    }
    refs.status = document.getElementById("vault-status");

    const toolbar = el("div", "vault-toolbar");
    const searchWrap = el("div", "vault-search-wrap");
    const search = el("input", "vault-input vault-search");
    search.type = "search";
    search.placeholder = "Search keys or descriptions...";
    search.setAttribute("aria-label", "Search vault keys");
    search.autocomplete = "off";
    search.addEventListener("input", () => {
      state.query = search.value;
      renderList();
    });
    searchWrap.appendChild(search);
    toolbar.appendChild(searchWrap);
    refs.count = el("span", "vault-count", "0 keys");
    toolbar.appendChild(refs.count);

    const addForm = el("div", "vault-add-form");
    addForm.setAttribute("role", "group");
    addForm.setAttribute("aria-label", "Add a vault secret");
    refs.addForm = addForm;
    refs.keyInput = el("input", "vault-input vault-key-input");
    refs.keyInput.type = "text";
    refs.keyInput.placeholder = "KEY_NAME";
    refs.keyInput.setAttribute("aria-label", "Secret key");
    refs.keyInput.autocomplete = "off";
    refs.keyInput.spellcheck = false;
    refs.keyInput.addEventListener("input", () => {
      const pos = refs.keyInput.selectionStart;
      refs.keyInput.value = refs.keyInput.value.toUpperCase().replace(/\s+/g, "_");
      if (typeof pos === "number") refs.keyInput.setSelectionRange(pos, pos);
    });
    refs.valueInput = el("input", "vault-input vault-value-input");
    refs.valueInput.type = "password";
    refs.valueInput.placeholder = "Secret value";
    refs.valueInput.setAttribute("aria-label", "Secret value");
    refs.valueInput.autocomplete = "new-password";
    refs.descInput = el("input", "vault-input vault-desc-input");
    refs.descInput.type = "text";
    refs.descInput.maxLength = 200;
    refs.descInput.placeholder = "Description (optional)";
    refs.descInput.setAttribute("aria-label", "Description");
    for (const input of [refs.keyInput, refs.valueInput, refs.descInput]) {
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") submitAdd(event);
      });
    }
    refs.addBtn = el("button", "chip-btn btn-primary vault-add-btn", "Add secret");
    refs.addBtn.type = "button";
    refs.addBtn.addEventListener("click", submitAdd);
    addForm.appendChild(refs.keyInput);
    addForm.appendChild(refs.valueInput);
    addForm.appendChild(refs.descInput);
    addForm.appendChild(refs.addBtn);

    list.parentNode.insertBefore(toolbar, list);
    list.parentNode.insertBefore(addForm, list);
    renderList();
  }

  window.PARVaultUI = {
    init() {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", mount, { once: true });
      } else {
        mount();
      }
    },
    load() {
      mount();
      return load(false);
    },
    refresh() {
      mount();
      return load(true);
    },
    _state: state,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount, { once: true });
  } else {
    mount();
  }
})();
