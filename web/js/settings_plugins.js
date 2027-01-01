/* Settings pane: Python Tool Plugins installer + MCP Server manager.
 * Classic script exposing window.PARSettingsPlugins.
 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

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

  function setStatus(id, text, kind) {
    const target = $(id);
    if (!target) return;
    target.textContent = text || "";
    target.className = "muted tiny" + (kind ? " " + kind : "");
  }

  function emptyRow(text) {
    return node("p", "empty", tr(text, text));
  }

  const MCP_PRESETS = {
    filesystem: {
      name: "filesystem",
      transport: "stdio",
      command: "npx",
      args: "-y @modelcontextprotocol/server-filesystem .",
      url: "",
      risk_level: "write",
    },
    fetch: {
      name: "fetch",
      transport: "stdio",
      command: "uvx",
      args: "mcp-server-fetch",
      url: "",
      risk_level: "read_only",
    },
    http: {
      name: "custom-http",
      transport: "http",
      command: "",
      args: "",
      url: "http://127.0.0.1:3001/mcp",
      risk_level: "write",
    },
  };

  // ------------------------------------------------------- Python Plugins

  function renderPluginCard(plugin) {
    const card = node("div", "settings-card plugin-card");
    const head = node("div", "settings-card-head");
    head.appendChild(node("span", "settings-card-title", plugin.name || "plugin"));
    if (plugin.kind) head.appendChild(chip(plugin.kind));
    head.appendChild(
      chip(
        plugin.error ? tr("error", "error") : tr("loaded", "loaded"),
        plugin.error ? "plugin-chip-err" : "settings-chip-ok"
      )
    );
    const delBtn = node("button", "chip-btn ghost tiny-btn is-danger", tr("ลบ", "Remove"));
    delBtn.type = "button";
    delBtn.addEventListener("click", async () => {
      if (!window.confirm(`${tr("ลบ plugin นี้?", "Remove plugin")} '${plugin.name}'?`)) return;
      delBtn.disabled = true;
      setStatus("plugin-install-status", tr("กำลังลบ...", "Removing..."));
      try {
        await apiJson("/api/tools/plugins/" + encodeURIComponent(plugin.name), {
          method: "DELETE",
        });
        setStatus("plugin-install-status", `${tr("ลบแล้ว:", "Removed:")} ${plugin.name}`, "settings-ok");
        await load();
      } catch (err) {
        delBtn.disabled = false;
        setStatus("plugin-install-status", err.message, "settings-error");
      }
    });
    head.appendChild(delBtn);
    card.appendChild(head);

    if (plugin.path) {
      const size = plugin.size_bytes ? ` · ${plugin.size_bytes} B` : "";
      card.appendChild(node("code", "settings-code", `${plugin.path}${size}`));
    }
    const tools = plugin.tools || plugin.registered_tools || [];
    if (tools.length) {
      const row = node("div", "settings-chip-row");
      for (const toolName of tools) row.appendChild(chip(toolName, "plugin-chip-tool"));
      card.appendChild(row);
    }
    if (plugin.error) {
      card.appendChild(node("p", "tiny settings-error", plugin.error));
    }
    return card;
  }

  async function loadPythonPlugins() {
    const toolsBox = $("plugin-tools-list");
    const dirNote = $("plugin-dir-label");
    if (!toolsBox) return;
    toolsBox.replaceChildren(emptyRow("กำลังโหลด..."));
    try {
      const report = await apiJson("/api/tools/plugins");
      if (dirNote && report.plugins_dir) {
        dirNote.textContent = `${tr("โฟลเดอร์:", "Directory:")} ${report.plugins_dir}`;
      }
      let plugins = Array.isArray(report.plugins) ? report.plugins : [];
      if (!plugins.length && Array.isArray(report.loaded_plugins)) {
        plugins = report.loaded_plugins.map((name) => ({
          name,
          kind: "file",
          path: `${name}.py`,
          tools: [],
          error: (report.errors || {})[name] || null,
        }));
      }
      const rows = plugins.map(renderPluginCard);
      const listedNames = new Set(plugins.map((p) => p.name));
      for (const [name, message] of Object.entries(report.errors || {})) {
        if (listedNames.has(name)) continue;
        rows.push(renderPluginCard({ name, error: message, tools: [] }));
      }
      if (!rows.length) {
        rows.push(emptyRow("ยังไม่มี Python plugin — กด + ติดตั้ง Plugin เพื่อสร้างหรืออัปโหลดได้เลย"));
      }
      toolsBox.replaceChildren(...rows);
    } catch (error) {
      toolsBox.replaceChildren(node("p", "tiny settings-error", error.message));
    }
  }

  // ----------------------------------------------------------- MCP Servers

  function renderMcpCard(server) {
    const card = node("div", "settings-card plugin-card");
    const head = node("div", "settings-card-head");
    head.appendChild(node("span", "settings-card-title", server.name || "server"));
    head.appendChild(chip(server.transport || "stdio"));
    const enabled = server.enabled !== false;
    head.appendChild(
      chip(enabled ? tr("เปิดใช้งาน", "enabled") : tr("ปิด", "disabled"), enabled ? "settings-chip-ok" : "")
    );
    if (server.risk_level) head.appendChild(chip(server.risk_level));

    const toolsBox = node("div", "plugin-discovered-tools");
    toolsBox.hidden = true;

    const discoverBtn = node("button", "chip-btn tiny-btn", tr("ค้นหา Tools", "Discover"));
    discoverBtn.type = "button";
    discoverBtn.addEventListener("click", async () => {
      discoverBtn.disabled = true;
      toolsBox.hidden = false;
      toolsBox.replaceChildren(node("span", "tiny muted", tr("กำลังเชื่อมต่อ...", "Discovering...")));
      try {
        const res = await apiJson(
          "/api/mcp/servers/" + encodeURIComponent(server.name) + "/discover",
          { method: "POST" }
        );
        const tools = res.tools || [];
        if (!tools.length) {
          toolsBox.replaceChildren(node("span", "tiny muted", tr("ไม่พบ tool บนเซิร์ฟเวอร์นี้", "No tools exposed.")));
        } else {
          const row = node("div", "settings-chip-row");
          for (const item of tools) {
            const c = chip(item.name || "tool", "plugin-chip-tool");
            if (item.description) c.title = item.description;
            row.appendChild(c);
          }
          toolsBox.replaceChildren(
            node("span", "tiny settings-ok", `${tr("พบ", "Found")} ${tools.length} tools:`),
            row
          );
        }
      } catch (err) {
        toolsBox.replaceChildren(node("p", "tiny settings-error", err.message));
      } finally {
        discoverBtn.disabled = false;
      }
    });

    const toggleBtn = node(
      "button",
      "chip-btn tiny-btn",
      enabled ? tr("ปิดชั่วคราว", "Disable") : tr("เปิดใช้งาน", "Enable")
    );
    toggleBtn.type = "button";
    toggleBtn.addEventListener("click", async () => {
      toggleBtn.disabled = true;
      try {
        const updated = Object.assign({}, server, { enabled: !enabled });
        await apiJson("/api/mcp/servers", {
          method: "POST",
          body: JSON.stringify(updated),
        });
        await loadMcpServers();
      } catch (err) {
        toggleBtn.disabled = false;
        setStatus("mcp-form-status", err.message, "settings-error");
      }
    });

    const removeBtn = node("button", "chip-btn ghost tiny-btn is-danger", tr("ลบ", "Remove"));
    removeBtn.type = "button";
    removeBtn.addEventListener("click", async () => {
      if (!window.confirm(`${tr("ลบ MCP server นี้?", "Remove MCP server")} '${server.name}'?`)) return;
      removeBtn.disabled = true;
      try {
        await apiJson("/api/mcp/servers/" + encodeURIComponent(server.name), {
          method: "DELETE",
        });
        await loadMcpServers();
      } catch (err) {
        removeBtn.disabled = false;
        setStatus("mcp-form-status", err.message, "settings-error");
      }
    });

    head.append(discoverBtn, toggleBtn, removeBtn);
    card.appendChild(head);

    const target = server.url || [server.command, ...(server.args || [])].filter(Boolean).join(" ");
    if (target) card.appendChild(node("code", "settings-code", target));
    card.appendChild(toolsBox);
    return card;
  }

  async function loadMcpServers() {
    const mcpBox = $("mcp-servers-list");
    if (!mcpBox) return;
    mcpBox.replaceChildren(emptyRow("กำลังโหลด..."));
    try {
      const data = await apiJson("/api/mcp/servers");
      const servers = data.servers || data || [];
      if (!servers.length) {
        mcpBox.replaceChildren(emptyRow("ยังไม่มี MCP server"));
        return;
      }
      mcpBox.replaceChildren(...servers.map(renderMcpCard));
    } catch (error) {
      mcpBox.replaceChildren(node("p", "tiny settings-error", error.message));
    }
  }

  async function load() {
    await Promise.all([loadPythonPlugins(), loadMcpServers()]);
  }

  // --------------------------------------------------------------- Wiring

  function wirePluginInstaller() {
    const toggle = $("plugin-toggle-form");
    const form = $("plugin-install-form");
    const cancel = $("plugin-cancel-btn");
    const loadTplBtn = $("plugin-load-tpl-btn");
    const fileInput = $("plugin-file-input");
    const codeArea = $("plugin-code");
    const nameInput = $("plugin-name");
    const tplSelect = $("plugin-template");
    const descInput = $("plugin-desc");
    const overwriteChk = $("plugin-overwrite");
    if (!toggle || !form) return;

    toggle.addEventListener("click", () => {
      form.hidden = !form.hidden;
      if (!form.hidden && nameInput) nameInput.focus();
    });
    cancel?.addEventListener("click", () => {
      form.hidden = true;
      setStatus("plugin-install-status", "");
    });

    loadTplBtn?.addEventListener("click", async () => {
      const name = (nameInput?.value || "my-tool").trim();
      const template = tplSelect?.value || "echo";
      const desc = (descInput?.value || "").trim();
      setStatus("plugin-install-status", tr("กำลังโหลดตัวอย่างโค้ด...", "Loading template..."));
      try {
        const params = new URLSearchParams({ name, template, description: desc });
        const data = await apiJson("/api/tools/plugins/template?" + params.toString());
        if (codeArea) codeArea.value = data.code || "";
        setStatus("plugin-install-status", tr("โหลดตัวอย่างโค้ดแล้ว — แก้ไขได้ก่อนกดติดตั้ง", "Template loaded."));
      } catch (err) {
        setStatus("plugin-install-status", err.message, "settings-error");
      }
    });

    fileInput?.addEventListener("change", async (event) => {
      const file = event.target.files && event.target.files[0];
      if (!file) return;
      try {
        const text = await file.text();
        if (codeArea) codeArea.value = text;
        if (nameInput && !nameInput.value.trim()) {
          nameInput.value = file.name.replace(/\.py$/i, "").toLowerCase().replace(/[^a-z0-9_-]/g, "-");
        }
        setStatus("plugin-install-status", `${tr("อ่านไฟล์แล้ว:", "Loaded file:")} ${file.name}`);
      } catch (err) {
        setStatus("plugin-install-status", err.message, "settings-error");
      } finally {
        event.target.value = "";
      }
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = (nameInput?.value || "").trim();
      if (!name) {
        setStatus("plugin-install-status", tr("กรุณากรอกชื่อ Plugin", "Plugin name is required"), "settings-error");
        return;
      }
      const payload = {
        name,
        template: tplSelect?.value || "echo",
        description: (descInput?.value || "").trim(),
        overwrite: Boolean(overwriteChk && overwriteChk.checked),
        validate_load: true,
      };
      const code = codeArea ? codeArea.value : "";
      if (code.trim()) payload.code = code;

      const btn = $("plugin-save-btn");
      if (btn) btn.disabled = true;
      setStatus("plugin-install-status", tr("กำลังตรวจสอบและติดตั้ง...", "Validating & installing..."));
      try {
        const res = await apiJson("/api/tools/plugins/install", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        const tools = (res.registered_tools || []).join(", ");
        setStatus(
          "plugin-install-status",
          `${tr("ติดตั้งสำเร็จ:", "Installed:")} ${res.name}${tools ? ` (${tools})` : ""}`,
          "settings-ok"
        );
        form.reset();
        form.hidden = true;
        await loadPythonPlugins();
      } catch (err) {
        setStatus("plugin-install-status", err.message, "settings-error");
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }

  function wireMcpForm() {
    const form = $("mcp-form");
    const toggle = $("mcp-toggle-form");
    if (!form || !toggle) return;

    function syncTransportFields() {
      const transport = $("mcp-transport")?.value || "stdio";
      const isStdio = transport === "stdio";
      const cmdWrap = $("mcp-command")?.closest(".settings-field");
      const argsWrap = $("mcp-args")?.closest(".settings-field");
      const urlWrap = $("mcp-url")?.closest(".settings-field");
      if (cmdWrap) cmdWrap.hidden = !isStdio;
      if (argsWrap) argsWrap.hidden = !isStdio;
      if (urlWrap) urlWrap.hidden = isStdio;
    }

    toggle.addEventListener("click", () => {
      form.hidden = !form.hidden;
      syncTransportFields();
    });
    $("mcp-transport")?.addEventListener("change", syncTransportFields);

    document.querySelectorAll("[data-mcp-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const preset = MCP_PRESETS[btn.dataset.mcpPreset];
        if (!preset) return;
        $("mcp-name").value = preset.name;
        $("mcp-transport").value = preset.transport;
        $("mcp-command").value = preset.command;
        $("mcp-args").value = preset.args;
        $("mcp-url").value = preset.url;
        if ($("mcp-risk")) $("mcp-risk").value = preset.risk_level;
        syncTransportFields();
      });
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = ($("mcp-name").value || "").trim();
      const transport = $("mcp-transport").value || "stdio";
      const command = ($("mcp-command").value || "").trim();
      const argsRaw = ($("mcp-args").value || "").trim();
      const url = ($("mcp-url").value || "").trim();
      const riskLevel = $("mcp-risk")?.value || "write";
      if (!name) return;
      const payload = { name, transport, enabled: true, risk_level: riskLevel };
      if (transport === "stdio") {
        if (command) payload.command = command;
        if (argsRaw) payload.args = argsRaw.split(/\s+/);
      } else if (url) {
        payload.url = url;
      }
      const save = $("mcp-save-btn");
      if (save) save.disabled = true;
      setStatus("mcp-form-status", tr("กำลังบันทึก...", "Saving..."));
      try {
        await apiJson("/api/mcp/servers", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        form.reset();
        form.hidden = true;
        setStatus("mcp-form-status", tr("บันทึก MCP Server แล้ว", "Saved"), "settings-ok");
        await loadMcpServers();
      } catch (err) {
        setStatus("mcp-form-status", err.message, "settings-error");
      } finally {
        if (save) save.disabled = false;
      }
    });
    syncTransportFields();
  }

  let wired = false;
  function wire() {
    if (wired) return;
    wired = true;
    wirePluginInstaller();
    wireMcpForm();
    $("plugins-refresh-btn")?.addEventListener("click", load);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }

  window.PARSettingsPlugins = { load, loadPythonPlugins, loadMcpServers };
})();
