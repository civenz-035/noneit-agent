/* Settings panes: Plugins, Skills, Vault and Usage. */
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
    const toolsBox = document.getElementById("plugin-tools-list");
    const mcpBox = document.getElementById("mcp-servers-list");
    if (toolsBox) {
      toolsBox.replaceChildren(emptyRow("กำลังโหลด..."));
      try {
        const report = await apiJson("/api/tools/plugins");
        const plugins = report.plugins || [];
        const errors = report.errors || {};
        const rows = [];
        for (const plugin of plugins) {
          const card = node("div", "settings-card");
          const head = node("div", "settings-card-head");
          head.appendChild(node("span", "settings-card-title", plugin.name || "plugin"));
          head.appendChild(chip(plugin.source || plugin.path || "loaded", "settings-chip-ok"));
          card.appendChild(head);
          const tools = plugin.tools || plugin.registered_tools || [];
          if (tools.length) {
            const row = node("div", "settings-chip-row");
            for (const toolName of tools) row.appendChild(chip(toolName));
            card.appendChild(row);
          }
          if (plugin.error) card.appendChild(node("p", "tiny settings-error", plugin.error));
          rows.push(card);
        }
        for (const [name, message] of Object.entries(errors)) {
          const card = node("div", "settings-card");
          card.appendChild(node("span", "settings-card-title", name));
          card.appendChild(node("p", "tiny settings-error", message));
          rows.push(card);
        }
        if (!rows.length) rows.push(emptyRow("ยังไม่มี Python plugin"));
        toolsBox.replaceChildren(...rows);
      } catch (error) {
        toolsBox.replaceChildren(node("p", "tiny settings-error", error.message));
      }
    }
    if (mcpBox) {
      mcpBox.replaceChildren(emptyRow("กำลังโหลด..."));
      try {
        const data = await apiJson("/api/mcp/servers");
        const servers = data.servers || data || [];
        const rows = [];
        for (const server of servers) {
          const card = node("div", "settings-card");
          const head = node("div", "settings-card-head");
          head.appendChild(node("span", "settings-card-title", server.name || "server"));
          head.appendChild(chip(server.transport || "stdio"));
          const remove = node("button", "chip-btn tiny-btn", tr("ลบ", "Remove"));
          remove.type = "button";
          remove.addEventListener("click", async () => {
            remove.disabled = true;
            try {
              await apiJson("/api/mcp/servers/" + encodeURIComponent(server.name), {
                method: "DELETE",
              });
              await loadPlugins();
            } catch (error) {
              remove.disabled = false;
              setMessage(document.getElementById("mcp-form-status"), error.message);
            }
          });
          head.appendChild(remove);
          card.appendChild(head);
          const target = server.url || server.command || "";
          if (target) card.appendChild(node("code", "settings-code", target));
          rows.push(card);
        }
        if (!rows.length) rows.push(emptyRow("ยังไม่มี MCP server"));
        mcpBox.replaceChildren(...rows);
      } catch (error) {
        mcpBox.replaceChildren(node("p", "tiny settings-error", error.message));
      }
    }
  }

  function wirePluginForm() {
    const form = document.getElementById("mcp-form");
    const toggle = document.getElementById("mcp-toggle-form");
    if (!form || !toggle) return;
    toggle.addEventListener("click", () => {
      form.hidden = !form.hidden;
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const status = document.getElementById("mcp-form-status");
      const name = (document.getElementById("mcp-name").value || "").trim();
      const transport = document.getElementById("mcp-transport").value || "stdio";
      const command = (document.getElementById("mcp-command").value || "").trim();
      const argsRaw = (document.getElementById("mcp-args").value || "").trim();
      const url = (document.getElementById("mcp-url").value || "").trim();
      if (!name) return;
      const payload = { name, transport };
      if (command) payload.command = command;
      if (argsRaw) payload.args = argsRaw.split(/\s+/);
      if (url) payload.url = url;
      const save = document.getElementById("mcp-save-btn");
      if (save) save.disabled = true;
      setMessage(status, tr("กำลังบันทึก...", "Saving..."));
      try {
        await apiJson("/api/mcp/servers", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        form.reset();
        form.hidden = true;
        setMessage(status, tr("บันทึกแล้ว", "Saved"), "settings-ok");
        await loadPlugins();
      } catch (error) {
        setMessage(status, error.message, "settings-error");
      } finally {
        if (save) save.disabled = false;
      }
    });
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
  function formatNumber(value) {
    const num = Number(value || 0);
    return Number.isFinite(num) ? num.toLocaleString() : "0";
  }

  function formatUsd(value) {
    const num = Number(value || 0);
    return "$" + (Number.isFinite(num) ? num.toFixed(4) : "0.0000");
  }

  async function loadVault() {
    const box = document.getElementById("vault-list");
    if (!box) return;
    box.replaceChildren(emptyRow("กำลังโหลด..."));
    try {
      const data = await apiJson("/api/settings/overview");
      const secrets = (data.items || []).filter((item) => item.secret);
      const rows = [];
      const inputs = [];
      for (const item of secrets) {
        const card = node("div", "settings-card");
        const head = node("div", "settings-card-head");
        head.appendChild(node("span", "settings-card-title", item.env));
        const secretState = item.secret_state || {};
        const isSet = Boolean(secretState.set);
        head.appendChild(chip(
          isSet ? secretState.preview || tr("ตั้งค่าแล้ว", "Configured") : tr("ยังไม่ได้ตั้งค่า", "Not set"),
          isSet ? "settings-chip-ok" : ""
        ));
        card.appendChild(head);
        if (item.help) card.appendChild(node("p", "settings-card-desc", item.help));
        const input = document.createElement("input");
        input.type = "password";
        input.autocomplete = "off";
        input.className = "settings-secret-input";
        input.placeholder = tr("ใส่ค่าใหม่เพื่อบันทึกทับ", "Enter a new value to replace");
        input.dataset.env = item.env;
        input.addEventListener("input", () => {
          const save = document.getElementById("vault-save-btn");
          if (save) save.disabled = false;
        });
        inputs.push(input);
        card.appendChild(input);
        rows.push(card);
      }
      if (!rows.length) rows.push(emptyRow("ไม่มี Secrets ในเซิร์ฟเวอร์นี้"));
      box.replaceChildren(...rows);
      window.__parVaultInputs = inputs;
    } catch (error) {
      box.replaceChildren(node("p", "tiny settings-error", error.message));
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
    const cards = document.getElementById("usage-cards");
    const list = document.getElementById("usage-list");
    if (list) list.replaceChildren(emptyRow("กำลังโหลด..."));
    try {
      const data = await apiJson("/api/agent/costs?limit=20");
      const today = data.today || {};
      const limits = data.limits || {};
      if (cards) {
        const stats = [
          [tr("โทเค็นวันนี้", "Tokens today"), formatNumber(today.total_tokens)],
          [tr("ค่าใช้จ่ายวันนี้", "Cost today"), formatUsd(today.cost_usd)],
          [tr("Runs วันนี้", "Runs today"), formatNumber(today.runs)],
          [
            tr("เพดานโทเค็น/วัน", "Daily token limit"),
            limits.max_day_tokens ? formatNumber(limits.max_day_tokens) : tr("ไม่จำกัด", "Unlimited"),
          ],
        ];
        cards.replaceChildren(
          ...stats.map(([label, value]) => {
            const card = node("div", "settings-stat");
            card.appendChild(node("span", "settings-stat-value", value));
            card.appendChild(node("span", "settings-stat-label", label));
            return card;
          })
        );
      }
      if (list) {
        const recent = data.recent || [];
        const rows = recent.map((item) => {
          const card = node("div", "settings-card");
          const head = node("div", "settings-card-head");
          head.appendChild(node("span", "settings-card-title", item.model || item.trace_id || "run"));
          head.appendChild(chip(formatUsd(item.cost_usd), "settings-chip-ok"));
          card.appendChild(head);
          card.appendChild(
            node(
              "p",
              "settings-card-desc",
              `${formatNumber(item.total_tokens)} ${tr("โทเค็น", "tokens")} · ${item.created_at || item.day || ""}`
            )
          );
          return card;
        });
        if (!rows.length) rows.push(emptyRow("ยังไม่มีการใช้งาน"));
        list.replaceChildren(...rows);
      }
    } catch (error) {
      if (list) list.replaceChildren(node("p", "tiny settings-error", error.message));
    }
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
      ["plugins-refresh-btn", loadPlugins],
      ["skills-refresh-btn", loadSkills],
      ["vault-refresh-btn", loadVault],
      ["usage-refresh-btn", loadUsage],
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
    wirePluginForm();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }
  window.PARSettingsExtra = { load: loadTab };
})();
