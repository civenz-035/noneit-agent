/* Settings panes coordinator: delegates Plugins, Usage, Skills, and Vault. */
(function () {
  "use strict";

  function tr(text, fallback) {
    if (window.PARI18n && typeof window.PARI18n.t === "function") {
      const out = window.PARI18n.t(text);
      if (out && out !== text) return out;
    }
    return fallback || text;
  }

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function chip(text, cls) {
    return node("span", "settings-chip" + (cls ? " " + cls : ""), text);
  }

  async function apiJson(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    const headers = Object.assign(
      opts.body ? { "Content-Type": "application/json" } : {},
      opts.headers || {}
    );
    const response = await fetch(path, Object.assign({}, opts, { headers }));
    if (!response.ok) {
      let detail = `${response.status} ${response.statusText}`;
      try {
        const body = await response.json();
        if (body && body.detail) {
          detail =
            typeof body.detail === "string"
              ? body.detail
              : JSON.stringify(body.detail);
        }
      } catch (_err) {
        /* keep status text */
      }
      throw new Error(detail);
    }
    return response.json();
  }

  function setMessage(target, text, kind) {
    if (!target) return;
    target.textContent = text || "";
    target.className = "muted tiny" + (kind ? " " + kind : "");
  }

  function emptyRow(text) {
    return node("p", "empty", tr(text, text));
  }

  // ------------------------------------------------------------- Plugins
  async function loadPlugins() {
    if (window.PARSettingsPlugins && typeof window.PARSettingsPlugins.load === "function") {
      return window.PARSettingsPlugins.load();
    }
    return null;
  }

  // -------------------------------------------------------------- Skills
  async function loadSkills() {
    const box = document.getElementById("skills-list");
    if (!box) return;
    box.replaceChildren(emptyRow("กำลังโหลด..."));
    try {
      const data = await apiJson("/api/skills");
      const skills = Array.isArray(data) ? data : data.skills || [];
      const rows = [];
      for (const skill of skills) {
        const card = node("div", "settings-card");
        const head = node("div", "settings-card-head");
        head.appendChild(node("span", "settings-card-title", skill.name || "skill"));
        if (skill.category) head.appendChild(chip(skill.category));
        card.appendChild(head);
        if (skill.description) card.appendChild(node("p", "settings-card-desc", skill.description));
        const triggers = skill.triggers || skill.keywords || [];
        if (triggers.length) {
          const row = node("div", "settings-chip-row");
          for (const item of triggers) row.appendChild(chip(item));
          card.appendChild(row);
        }
        rows.push(card);
      }
      if (!rows.length) rows.push(emptyRow("ยังไม่มี Skills"));
      box.replaceChildren(...rows);
    } catch (error) {
      box.replaceChildren(node("p", "tiny settings-error", error.message));
    }
  }

  // --------------------------------------------------------------- Vault
  let vaultUiPromise = null;

  function ensureVaultUi() {
    if (window.PARVaultUI) return Promise.resolve(window.PARVaultUI);
    if (!vaultUiPromise) {
      vaultUiPromise = new Promise((resolve, reject) => {
        if (!document.getElementById("vault-ux-css")) {
          const link = document.createElement("link");
          link.id = "vault-ux-css";
          link.rel = "stylesheet";
          link.href = "/ui/css/vault_ux.css";
          document.head.appendChild(link);
        }
        const script = document.createElement("script");
        script.id = "vault-ui-script";
        script.src = "/ui/js/vault_ui.js";
        script.onload = () => {
          if (window.PARVaultUI) resolve(window.PARVaultUI);
          else reject(new Error("Vault UI failed to initialise"));
        };
        script.onerror = () => reject(new Error("Vault UI script failed to load"));
        document.head.appendChild(script);
      });
    }
    return vaultUiPromise;
  }

  async function loadVault() {
    try {
      const ui = await ensureVaultUi();
      await ui.load();
    } catch (error) {
      const box = document.getElementById("vault-list");
      if (box) box.replaceChildren(node("p", "tiny settings-error", error.message));
    }
  }

  async function saveVault() {
    const status = document.getElementById("vault-status");
    const inputs = window.__parVaultInputs || [];
    const values = {};
    for (const input of inputs) {
      const value = (input.value || "").trim();
      if (value) values[input.dataset.env] = value;
    }
    if (!Object.keys(values).length) {
      setMessage(status, tr("ไม่มีค่าที่เปลี่ยน", "Nothing changed"));
      return;
    }
    const save = document.getElementById("vault-save-btn");
    if (save) save.disabled = true;
    setMessage(status, tr("กำลังบันทึก...", "Saving..."));
    try {
      await apiJson("/api/settings/overview", {
        method: "POST",
        body: JSON.stringify({ values }),
      });
      setMessage(status, tr("บันทึก Secrets แล้ว", "Secrets saved"), "settings-ok");
      await loadVault();
    } catch (error) {
      setMessage(status, error.message, "settings-error");
    } finally {
      if (save) save.disabled = false;
    }
  }

  // --------------------------------------------------------------- Usage
  async function loadUsage() {
    if (window.PARSettingsUsage && typeof window.PARSettingsUsage.load === "function") {
      return window.PARSettingsUsage.load();
    }
    return null;
  }

  const loaders = {
    plugins: loadPlugins,
    skills: loadSkills,
    vault: loadVault,
    usage: loadUsage,
  };
  const inFlight = new Map();

  function loadTab(tab) {
    const fn = loaders[tab];
    if (!fn) return null;
    if (inFlight.has(tab)) return inFlight.get(tab);
    const promise = Promise.resolve(fn()).finally(() => inFlight.delete(tab));
    inFlight.set(tab, promise);
    return promise;
  }

  let wired = false;
  function wire() {
    if (wired) return;
    wired = true;
    document.addEventListener("par:settingstab", (event) => {
      const tab = event.detail && (event.detail.tabId || event.detail.tab);
      if (tab) loadTab(tab);
    });
    const bindings = [
      ["skills-refresh-btn", loadSkills],
      ["vault-refresh-btn", loadVault],
      ["vault-save-btn", saveVault],
    ];
    for (const [id, fn] of bindings) {
      const el = document.getElementById(id);
      if (el) el.addEventListener("click", fn);
    }
    const backBtn = document.getElementById("settings-back");
    if (backBtn) {
      backBtn.addEventListener("click", () => {
        document.querySelector(".settings-modal-card")?.classList.remove("is-detail");
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }
  window.PARSettingsExtra = { load: loadTab };
})();
