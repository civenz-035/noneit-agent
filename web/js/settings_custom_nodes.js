/* Manual SSH / self-host server settings UI (Phase 4B).
 * Classic script exposing window.PARSettingsNodes. Talks to the admin endpoints
 * under /api/agent/workspace/nodes (CRUD, test, public keys).
 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const NODE_ID_RE = /^[a-z0-9][a-z0-9_-]{0,47}$/;
  const RESERVED_IDS = new Set(["local", "localhost", "self"]);

  const state = {
    nodes: [],
    editingId: null,
    loading: false,
    testing: false,
    saving: false,
    fetchJson: (path, opts) => fetch(path, { credentials: "same-origin", ...opts }),
    bound: false,
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function setStatus(message, isError = false) {
    const node = $("#nodes-status");
    if (!node) return;
    node.textContent = message || "";
    node.classList.toggle("is-error", Boolean(isError));
  }

  function setFormError(message) {
    const node = $("#node-form-error");
    if (!node) return;
    node.textContent = message || "";
    node.hidden = !message;
  }

  function tagFor(node) {
    if (node.editable) return "manual";
    if (node.source === "ssh_config") return "discovered";
    return node.source || (node.is_self ? "local" : "env");
  }

  // ------------------------------------------------------------- list view

  function renderNodeRow(node) {
    const row = el("div", `nodes-row${node.editable ? "" : " is-readonly"}`);
    const main = el("div", "nodes-row-main");
    const title = el("div", "nodes-row-title");
    title.appendChild(el("span", "nodes-row-name", node.id === "local" ? t("เครื่องนี้ (Local)") : node.id));
    title.appendChild(el("span", `nodes-tag${node.editable ? " is-manual" : ""}`, tagFor(node)));
    main.appendChild(title);

    const bits = [node.is_self ? "localhost" : `${node.user ? `${node.user}@` : ""}${node.host || ""}${node.port ? `:${node.port}` : ""}`];
    if (node.platform) bits.push(node.platform);
    if (node.role) bits.push(node.role);
    main.appendChild(el("div", "nodes-row-sub muted tiny", bits.join(" · ")));
    row.appendChild(main);

    if (node.editable || node.host) {
      const actions = el("div", "nodes-row-actions");
      if (node.host && !node.is_self) {
        const testBtn = el("button", "chip-btn ghost tiny-btn", t("ทดสอบ"));
        testBtn.type = "button";
        testBtn.addEventListener("click", () => quickTestNode(node, testBtn));
        actions.appendChild(testBtn);
        if (window.PARNodeListManager && window.PARNodeListManager.copySshCommand) {
          const copyBtn = el("button", "chip-btn ghost tiny-btn", t("คัดลอกคำสั่ง SSH"));
          copyBtn.type = "button";
          copyBtn.addEventListener("click", () => window.PARNodeListManager.copySshCommand(node));
          actions.appendChild(copyBtn);
        }
      }
      if (node.editable) {
        const dupBtn = el("button", "chip-btn ghost tiny-btn", t("ทำสำเนา"));
        const editBtn = el("button", "chip-btn tiny-btn", t("แก้ไข"));
        const delBtn = el("button", "chip-btn ghost tiny-btn is-danger", t("ลบ"));
        dupBtn.type = editBtn.type = delBtn.type = "button";
        dupBtn.addEventListener("click", () => duplicateNode(node));
        editBtn.addEventListener("click", () => openForm(node));
        delBtn.addEventListener("click", () => deleteNode(node));
        actions.append(dupBtn, editBtn, delBtn);
      }
      if (actions.childNodes.length) row.appendChild(actions);
    }
    return row;
  }

  function renderSummary() {
    const summary = $("#nodes-summary");
    if (!summary) return;
    const custom = state.nodes.filter((n) => n.editable).length;
    const discovered = state.nodes.filter((n) => n.source === "ssh_config").length;
    summary.textContent = t("เซิร์ฟเวอร์ที่กำหนดเอง {custom} · ค้นพบ {discovered} · เครื่องนี้", {
      custom,
      discovered,
    });
  }

  function renderList() {
    const list = $("#nodes-list");
    if (!list) return;
    list.replaceChildren();
    if (state.loading) return void list.appendChild(el("p", "empty", t("กำลังโหลด...")));
    renderSummary();
    if (!state.nodes.length) return void list.appendChild(el("p", "empty", t("ยังไม่มีเซิร์ฟเวอร์ที่ตั้งค่าไว้")));
    for (const node of state.nodes) list.appendChild(renderNodeRow(node));
  }

  async function loadNodes() {
    state.loading = true;
    renderList();
    try {
      const res = await state.fetchJson("/api/agent/workspace/nodes");
      const data = await res.json();
      state.nodes = Array.isArray(data.nodes) ? data.nodes : [];
      setStatus("");
    } catch (err) {
      state.nodes = [];
      setStatus(t("โหลดรายการเซิร์ฟเวอร์ไม่ได้: {message}", { message: err.message }), true);
    } finally {
      state.loading = false;
      renderList();
    }
  }

  // ----------------------------------------------------------- add/edit form

  function setValue(sel, value) {
    const node = $(sel);
    if (node) node.value = value === undefined || value === null ? "" : String(value);
  }

  function openForm(node) {
    const form = $("#node-form");
    if (!form) return;
    state.editingId = node ? node.id : null;
    for (const field of ["id", "host", "user", "key", "platform", "role"]) {
      setValue(`#node-${field}`, node && node[field] ? node[field] : "");
    }
    setValue("#node-port", node && node.port ? node.port : 22);
    const idInput = $("#node-id");
    if (idInput) idInput.disabled = Boolean(node);
    const title = $("#node-form-title");
    if (title) title.textContent = node ? t("แก้ไขเซิร์ฟเวอร์: {id}", { id: node.id }) : t("เพิ่มเซิร์ฟเวอร์ใหม่");
    const formDelBtn = $("#node-form-delete-btn");
    if (formDelBtn) formDelBtn.hidden = !node;
    setFormError("");
    resetTestResult();
    form.hidden = false;
    form.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const focusTarget = node ? $("#node-host") : idInput;
    if (focusTarget) focusTarget.focus();
  }

  function closeForm() {
    const form = $("#node-form");
    if (form) form.hidden = true;
    state.editingId = null;
    setFormError("");
    resetTestResult();
  }

  function readForm() {
    const val = (sel) => ($(sel) ? $(sel).value.trim() : "");
    const nodeId = val("#node-id").toLowerCase();
    const host = val("#node-host");
    const port = Number(val("#node-port") || 22);
    const user = val("#node-user");
    const key = val("#node-key");
    const platform = $("#node-platform") ? $("#node-platform").value : "";
    const role = val("#node-role");

    if (!state.editingId) {
      if (!nodeId) return { ok: false, error: t("กรุณากรอก Node ID") };
      if (RESERVED_IDS.has(nodeId)) return { ok: false, error: t("Node ID นี้สงวนไว้: {id}", { id: nodeId }) };
      if (!NODE_ID_RE.test(nodeId)) return { ok: false, error: t("Node ID ต้องเป็น a-z, 0-9, - หรือ _ (สูงสุด 48 ตัวอักษร)") };
    }
    if (!host) return { ok: false, error: t("กรุณากรอก Host") };
    if (!Number.isInteger(port) || port < 1 || port > 65535) return { ok: false, error: t("Port ต้องเป็นตัวเลข 1–65535") };
    if (key && (/-----BEGIN/i.test(key) || /-----END/i.test(key) || /[\r\n]/.test(key))) {
      return { ok: false, error: t("Private Key ต้องเป็น path ของไฟล์เท่านั้น") };
    }
    return { ok: true, payload: { node_id: nodeId, host, port, user, key, platform, role } };
  }

  async function saveNode(event) {
    if (event) event.preventDefault();
    if (state.saving) return;
    const check = readForm();
    if (!check.ok) return setFormError(check.error);
    setFormError("");
    state.saving = true;
    const editing = state.editingId;
    const saveBtn = $("#node-save-btn");
    if (saveBtn) saveBtn.disabled = true;
    try {
      if (editing) {
        const payload = { ...check.payload };
        delete payload.node_id;
        await state.fetchJson(`/api/agent/workspace/nodes/${encodeURIComponent(editing)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      } else {
        await state.fetchJson("/api/agent/workspace/nodes", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(check.payload),
        });
      }
      closeForm();
      await loadNodes();
      setStatus(t("บันทึกแล้ว ({id}) — มีผลเมื่อเชื่อมต่อครั้งถัดไป", { id: editing || check.payload.node_id }));
    } catch (err) {
      setFormError(t("บันทึกไม่สำเร็จ: {message}", { message: err.message }));
    } finally {
      state.saving = false;
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  function duplicateNode(node) {
    openForm(null);
    setValue("#node-id", `${node.id}-copy`.slice(0, 48));
    for (const field of ["host", "user", "key", "platform", "role"]) {
      setValue(`#node-${field}`, node && node[field] ? node[field] : "");
    }
    setValue("#node-port", node && node.port ? node.port : 22);
    const idInput = $("#node-id");
    if (idInput) {
      idInput.disabled = false;
      idInput.focus();
      idInput.select();
    }
  }

  async function quickTestNode(node, btn) {
    if (btn) btn.disabled = true;
    const t0 = performance.now();
    setStatus(t("Testing connection...") + ` (${node.id})`);
    try {
      const res = await state.fetchJson("/api/agent/workspace/nodes/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          node_id: node.id,
          host: node.host,
          port: node.port || 22,
          user: node.user || "",
          key: node.key || "",
          platform: node.platform || "",
        }),
      });
      const data = await res.json();
      const ms = Math.round(performance.now() - t0);
      if (data.ok) {
        setStatus(`✓ ${node.id} · ${data.platform || "ssh"} · ${ms} ms`);
      } else {
        setStatus(`✗ ${node.id} [${data.stage || "connect"}] ${data.detail || ""} (${ms} ms)`, true);
      }
    } catch (err) {
      setStatus(`✗ ${node.id}: ${err.message}`, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function deleteNode(node) {
    if (!window.confirm(t("ลบเซิร์ฟเวอร์ {id} ?", { id: node.id }))) return;
    setStatus("");
    try {
      await state.fetchJson(`/api/agent/workspace/nodes/${encodeURIComponent(node.id)}`, { method: "DELETE" });
      if (state.editingId === node.id) closeForm();
      await loadNodes();
      setStatus(t("ลบเซิร์ฟเวอร์ {id} แล้ว", { id: node.id }));
    } catch (err) {
      setStatus(t("ลบไม่สำเร็จ: {message}", { message: err.message }), true);
    }
  }

  // -------------------------------------------------------- connection test

  function resetTestResult() {
    const box = $("#node-test-result");
    if (!box) return;
    box.hidden = true; box.className = "nodes-test-result"; box.replaceChildren();
  }

  function showTestResult(kind, stage, detail) {
    const box = $("#node-test-result");
    if (!box) return;
    box.hidden = false;
    box.className = `nodes-test-result is-${kind}`;
    box.replaceChildren();
    if (kind === "loading") return void box.append(el("span", "nodes-spinner"), el("span", "", detail));
    if (kind === "ok") return void box.append(el("span", "nodes-result-icon", "✓"), el("span", "", detail));
    box.append(el("span", "nodes-result-icon", "✗"), el("strong", "", `[${stage || "connect"}]`), el("span", "", ` ${detail || ""}`));
  }

  async function testConnection() {
    if (state.testing) return;
    const check = readForm();
    if (!check.ok) return setFormError(check.error);
    setFormError("");
    state.testing = true;
    const btn = $("#node-test-btn");
    if (btn) btn.disabled = true;
    showTestResult("loading", "", t("Testing connection..."));
    try {
      const body = { ...check.payload };
      if (!body.node_id) delete body.node_id;
      const res = await state.fetchJson("/api/agent/workspace/nodes/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.ok) {
        showTestResult(
          "ok",
          "",
          t("เชื่อมต่อสำเร็จ · platform: {platform} · home: {home}", {
            platform: data.platform || "-",
            home: data.home_dir || "-",
          })
        );
      } else {
        showTestResult("err", data.stage || "connect", data.detail || t("เชื่อมต่อไม่สำเร็จ"));
      }
    } catch (err) {
      showTestResult("err", "connect", err.message);
    } finally {
      state.testing = false;
      if (btn) btn.disabled = false;
    }
  }

  // ------------------------------------------------------------ public keys

  async function loadPublicKeys() {
    const list = $("#nodes-pubkeys-list");
    if (!list) return;
    list.replaceChildren(el("p", "empty", t("กำลังโหลด...")));
    let keys = [];
    try {
      const res = await state.fetchJson("/api/agent/workspace/nodes/public-keys");
      const data = await res.json();
      keys = Array.isArray(data.keys) ? data.keys : [];
    } catch (err) {
      list.replaceChildren(el("p", "nodes-error tiny", t("โหลด public key ไม่ได้: {message}", { message: err.message })));
      return;
    }
    list.replaceChildren();
    if (!keys.length) return void list.appendChild(el("p", "empty", t("ไม่พบไฟล์ .pub ใน ~/.ssh")));
    for (const item of keys) {
      const btn = el("button", "nodes-pubkey-btn");
      btn.type = "button";
      btn.title = t("คลิกเพื่อคัดลอก public key");
      const hint = el("span", "nodes-pubkey-hint", t("คัดลอก"));
      btn.append(el("span", "nodes-pubkey-name", item.name || "key.pub"), el("code", "nodes-pubkey-val", item.key || ""), hint);
      btn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(item.key || "");
          hint.textContent = t("คัดลอกแล้ว ✓");
        } catch {
          hint.textContent = t("คัดลอกไม่ได้");
        }
        window.setTimeout(() => {
          if (hint.isConnected) hint.textContent = t("คัดลอก");
        }, 1400);
      });
      list.appendChild(btn);
    }
  }

  function togglePublicKeys() {
    const list = $("#nodes-pubkeys-list");
    const toggle = $("#nodes-pubkeys-toggle");
    if (!list) return;
    const willOpen = list.hidden;
    list.hidden = !willOpen;
    if (toggle) toggle.setAttribute("aria-expanded", String(willOpen));
    if (willOpen) loadPublicKeys();
  }

  // ------------------------------------------------------------------ wiring

  function openAdd() {
    document.dispatchEvent(new CustomEvent("par:open-settings", { detail: { tab: "nodes" } }));
    openForm(null);
    loadNodes();
  }

  function bind() {
    if (state.bound) return;
    state.bound = true;
    window.PARNodeListManager?.init({
      fetchJson: state.fetchJson,
      reloadMain: loadNodes,
      openEdit: (node) => openForm(node),
    });
    $("#nodes-add-btn")?.addEventListener("click", () => openForm(null));
    $("#nodes-refresh-btn")?.addEventListener("click", () => loadNodes());
    $("#node-form")?.addEventListener("submit", saveNode);
    $("#node-cancel-btn")?.addEventListener("click", closeForm);
    $("#node-form-delete-btn")?.addEventListener("click", () => {
      const target = state.nodes.find((n) => n.id === state.editingId);
      if (target) deleteNode(target);
    });
    $("#node-test-btn")?.addEventListener("click", testConnection);
    $("#nodes-pubkeys-toggle")?.addEventListener("click", togglePublicKeys);
    document.querySelector('[data-settings-tab="nodes"]')?.addEventListener("click", () => loadNodes());
    document.addEventListener("par:langchange", () => {
      if (!state.loading) renderList();
    });
  }

  window.PARSettingsNodes = {
    init(options = {}) {
      if (typeof options.fetchJson === "function") state.fetchJson = options.fetchJson;
      bind();
    },
    openAdd,
    loadNodes,
  };
})();
