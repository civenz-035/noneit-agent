/* Manage SSH server list panel: search, reachability test, bulk delete,
 * import/export JSON and copy SSH command. Classic script loaded before
 * settings_custom_nodes.js; uses the existing /api/agent/workspace/nodes API.
 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);

  const state = {
    nodes: [],
    selected: new Set(),
    query: "",
    busy: false,
    fetchJson: (path, opts) => fetch(path, { credentials: "same-origin", ...opts }),
    reloadMain: null,
    openEdit: null,
    bound: false,
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function isEditable(node) {
    return Boolean(node && node.editable);
  }

  function summaryBits(node) {
    const target = node.is_self
      ? "localhost"
      : `${node.user ? `${node.user}@` : ""}${node.host || ""}${node.port ? `:${node.port}` : ""}`;
    const bits = [target];
    if (node.platform) bits.push(node.platform);
    if (node.role) bits.push(node.role);
    return bits.join(" · ");
  }

  function statusTarget() {
    const panel = $("#nodes-manager");
    const managerStatus = $("#nodes-manager-status");
    if (panel && !panel.hidden && managerStatus) return managerStatus;
    return $("#nodes-status") || managerStatus;
  }

  function setStatus(message, isError = false) {
    const node = statusTarget();
    if (!node) return;
    node.textContent = message || "";
    node.classList.toggle("is-error", Boolean(isError));
  }

  async function readJson(res) {
    let body = null;
    try {
      body = await res.json();
    } catch (_err) {
      body = null;
    }
    if (!res.ok) {
      const detail =
        body && body.detail
          ? typeof body.detail === "string"
            ? body.detail
            : JSON.stringify(body.detail)
          : `HTTP ${res.status}`;
      throw new Error(detail);
    }
    return body || {};
  }

  function sshCommand(node) {
    if (!node || node.is_self || !node.host) return "";
    const port = node.port ? ` -p ${node.port}` : "";
    const user = node.user ? `${node.user}@` : "";
    return `ssh${port} ${user}${node.host}`;
  }

  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const area = el("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }

  async function copySshCommand(node) {
    const cmd = sshCommand(node);
    if (!cmd) return false;
    try {
      await copyText(cmd);
      setStatus(t("คัดลอกคำสั่ง SSH แล้ว: {cmd}", { cmd }));
      return true;
    } catch (_err) {
      setStatus(t("คัดลอกไม่ได้"), true);
      return false;
    }
  }

  function visibleNodes() {
    const q = state.query.trim().toLowerCase();
    if (!q) return state.nodes;
    return state.nodes.filter((node) => {
      const hay = [
        node.id,
        node.host,
        node.user,
        node.role,
        node.platform,
        node.is_self ? "local localhost" : "",
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }

  function reachBadge(node) {
    if (node.is_self) return null;
    if (node.reachable === true) return el("span", "nodes-reach is-ok", t("พอร์ตเปิด"));
    if (node.reachable === false) return el("span", "nodes-reach is-fail", t("ไม่ตอบสนอง"));
    return el("span", "nodes-reach is-unknown", t("ยังไม่ได้ทดสอบ"));
  }

  function syncSelectionControls(list) {
    const editableVisible = list.filter(isEditable);
    const selectAll = $("#nodes-select-all");
    if (selectAll) {
      selectAll.disabled = !editableVisible.length;
      selectAll.checked = editableVisible.length > 0 && editableVisible.every((n) => state.selected.has(n.id));
      selectAll.indeterminate =
        editableVisible.some((n) => state.selected.has(n.id)) && !selectAll.checked;
    }
    const delBtn = $("#nodes-delete-selected-btn");
    if (delBtn) {
      const count = state.selected.size;
      delBtn.disabled = count === 0 || state.busy;
      delBtn.textContent = count ? `${t("ลบที่เลือก")} (${count})` : t("ลบที่เลือก");
    }
  }

  function renderRow(node, list) {
    const row = el("div", "nodes-manage-row");
    if (isEditable(node)) {
      const check = el("input");
      check.type = "checkbox";
      check.checked = state.selected.has(node.id);
      check.setAttribute("aria-label", t("เลือกเซิร์ฟเวอร์ {id}", { id: node.id }));
      check.addEventListener("change", () => {
        if (check.checked) state.selected.add(node.id);
        else state.selected.delete(node.id);
        syncSelectionControls(list);
      });
      row.appendChild(check);
    }

    const main = el("div", "nodes-manage-row-main");
    const title = el("div", "nodes-row-title");
    title.appendChild(el("span", "nodes-row-name", node.id === "local" ? t("เครื่องนี้ (Local)") : node.id));
    const tag = node.editable
      ? "manual"
      : node.source === "ssh_config"
      ? "discovered"
      : node.source || (node.is_self ? "local" : "env");
    title.appendChild(el("span", `nodes-tag${node.editable ? " is-manual" : ""}`, tag));
    main.appendChild(title);
    main.appendChild(el("div", "nodes-row-sub muted tiny", summaryBits(node)));
    row.appendChild(main);

    const badge = reachBadge(node);
    if (badge) row.appendChild(badge);

    const actions = el("div", "nodes-manage-row-actions");
    if (sshCommand(node)) {
      const copyBtn = el("button", "chip-btn tiny-btn", t("คัดลอกคำสั่ง SSH"));
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => copySshCommand(node));
      actions.appendChild(copyBtn);
    }
    if (isEditable(node) && typeof state.openEdit === "function") {
      const editBtn = el("button", "chip-btn tiny-btn", t("แก้ไข"));
      editBtn.type = "button";
      editBtn.addEventListener("click", () => state.openEdit(node));
      actions.appendChild(editBtn);
    }
    if (isEditable(node)) {
      const delBtn = el("button", "chip-btn ghost tiny-btn is-danger", t("ลบ"));
      delBtn.type = "button";
      delBtn.addEventListener("click", () => deleteOne(node));
      actions.appendChild(delBtn);
    }
    if (actions.childNodes.length) row.appendChild(actions);
    return row;
  }

  async function deleteOne(node) {
    if (state.busy) return;
    if (!window.confirm(t("ลบเซิร์ฟเวอร์ {id} ?", { id: node.id }))) return;
    state.busy = true;
    try {
      await readJson(
        await state.fetchJson(`/api/agent/workspace/nodes/${encodeURIComponent(node.id)}`, { method: "DELETE" })
      );
      state.selected.delete(node.id);
      state.busy = false;
      await refresh(false);
      if (typeof state.reloadMain === "function") await state.reloadMain();
      setStatus(t("ลบเซิร์ฟเวอร์ {id} แล้ว", { id: node.id }));
    } catch (err) {
      state.busy = false;
      setStatus(t("ลบไม่สำเร็จ: {message}", { message: err.message }), true);
    }
  }

  function renderList() {
    const listBox = $("#nodes-manager-list");
    if (!listBox) return;
    const list = visibleNodes();
    const selectable = new Set(list.filter(isEditable).map((n) => n.id));
    for (const id of Array.from(state.selected)) {
      if (!selectable.has(id)) state.selected.delete(id);
    }
    if (!list.length) {
      const text = state.query.trim()
        ? t("ไม่พบเซิร์ฟเวอร์ที่ตรงกับ '{query}'", { query: state.query.trim() })
        : t("รายการเซิร์ฟเวอร์ว่าง");
      listBox.replaceChildren(el("p", "empty", text));
    } else {
      listBox.replaceChildren(...list.map((node) => renderRow(node, list)));
    }
    syncSelectionControls(list);
  }

  async function refresh(probe = false) {
    if (state.busy) return;
    state.busy = true;
    const listBox = $("#nodes-manager-list");
    if (listBox && !listBox.childNodes.length) {
      listBox.replaceChildren(el("p", "empty", t("กำลังโหลด...")));
    }
    try {
      const url = probe ? "/api/agent/workspace/nodes?probe=true" : "/api/agent/workspace/nodes";
      const data = await readJson(await state.fetchJson(url));
      state.nodes = Array.isArray(data.nodes) ? data.nodes : [];
      setStatus("");
      renderList();
    } catch (err) {
      setStatus(t("โหลดรายการเซิร์ฟเวอร์ไม่ได้: {message}", { message: err.message }), true);
    } finally {
      state.busy = false;
      syncSelectionControls(visibleNodes());
    }
  }

  async function testAll() {
    if (state.busy) return;
    state.busy = true;
    const btn = $("#nodes-test-all-btn");
    if (btn) btn.disabled = true;
    setStatus(t("กำลังทดสอบ..."));
    try {
      const data = await readJson(await state.fetchJson("/api/agent/workspace/nodes?probe=true"));
      state.nodes = Array.isArray(data.nodes) ? data.nodes : [];
      renderList();
      const checked = state.nodes.filter((n) => !n.is_self && typeof n.reachable === "boolean");
      const ok = checked.filter((n) => n.reachable).length;
      const fail = checked.length - ok;
      setStatus(t("ทดสอบ TCP เสร็จแล้ว: เปิด {ok} · ไม่ได้ {fail}", { ok, fail }), fail > 0);
    } catch (err) {
      setStatus(t("ทดสอบไม่สำเร็จ: {message}", { message: err.message }), true);
    } finally {
      state.busy = false;
      if (btn) btn.disabled = false;
      syncSelectionControls(visibleNodes());
    }
  }

  async function deleteSelected() {
    if (state.busy || !state.selected.size) return;
    const ids = Array.from(state.selected);
    if (!window.confirm(t("ลบเซิร์ฟเวอร์ที่เลือก {count} รายการ?", { count: ids.length }))) return;
    state.busy = true;
    syncSelectionControls(visibleNodes());
    let deleted = 0;
    const failed = [];
    for (const id of ids) {
      try {
        await readJson(
          await state.fetchJson(`/api/agent/workspace/nodes/${encodeURIComponent(id)}`, { method: "DELETE" })
        );
        state.selected.delete(id);
        deleted += 1;
      } catch (err) {
        failed.push(`${id}: ${err.message}`);
      }
    }
    state.busy = false;
    await refresh(false);
    if (typeof state.reloadMain === "function") await state.reloadMain();
    if (failed.length) {
      setStatus(t("ลบไม่สำเร็จ: {message}", { message: failed.join("; ") }), true);
    } else {
      setStatus(t("ลบแล้ว {count} รายการ", { count: deleted }));
    }
  }

  function exportNodes() {
    const editable = state.nodes.filter(isEditable);
    const payload = {
      version: 1,
      exported_at: new Date().toISOString(),
      nodes: editable.map((n) => ({
        node_id: n.id,
        host: n.host || "",
        port: n.port || 22,
        user: n.user || "",
        key: n.key || "",
        platform: n.platform || "",
        role: n.role || "",
        bookmarks: Array.isArray(n.bookmarks)
          ? n.bookmarks
              .filter((bm) => bm && bm.label && bm.path)
              .map((bm) => ({ label: bm.label, path: bm.path }))
          : [],
      })),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = el("a");
    link.href = url;
    link.download = `ssh-servers-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setStatus(t("ส่งออกเซิร์ฟเวอร์ {count} รายการ", { count: payload.nodes.length }));
  }

  async function importFile(file) {
    if (!file || state.busy) return;
    let parsed;
    try {
      parsed = JSON.parse(await file.text());
    } catch (_err) {
      setStatus(t("ไฟล์ JSON ไม่ถูกต้อง"), true);
      return;
    }
    const rawNodes = Array.isArray(parsed) ? parsed : parsed && Array.isArray(parsed.nodes) ? parsed.nodes : null;
    if (!rawNodes) {
      setStatus(t("ไฟล์ JSON ไม่ถูกต้อง"), true);
      return;
    }
    const existingIds = new Set(state.nodes.filter(isEditable).map((n) => n.id));
    const conflicts = new Set();
    for (const raw of rawNodes) {
      if (!raw || typeof raw !== "object") continue;
      const nodeId = String(raw.node_id || raw.id || "").trim().toLowerCase();
      if (nodeId && existingIds.has(nodeId)) conflicts.add(nodeId);
    }
    if (
      conflicts.size &&
      !window.confirm(
        t("มีเซิร์ฟเวอร์เดิม {count} รายการจะถูกเขียนทับ ดำเนินการต่อ?", { count: conflicts.size })
      )
    ) {
      return;
    }
    const allowed = ["host", "port", "user", "key", "platform", "role", "bookmarks"];
    state.busy = true;
    syncSelectionControls(visibleNodes());
    let imported = 0;
    const failed = [];
    try {
      for (const raw of rawNodes) {
        if (!raw || typeof raw !== "object") continue;
        const nodeId = String(raw.node_id || raw.id || "").trim().toLowerCase();
        if (!nodeId || !raw.host) {
          failed.push(`${nodeId || "?"}: ${t("ต้องมี node_id และ host")}`);
          continue;
        }
        const body = { node_id: nodeId };
        for (const key of allowed) {
          if (raw[key] !== undefined && raw[key] !== null) body[key] = raw[key];
        }
        try {
          await readJson(
            await state.fetchJson("/api/agent/workspace/nodes", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(body),
            })
          );
          imported += 1;
        } catch (err) {
          failed.push(`${nodeId}: ${err.message}`);
        }
      }
    } finally {
      state.busy = false;
    }
    await refresh(false);
    if (typeof state.reloadMain === "function") await state.reloadMain();
    if (failed.length) {
      setStatus(
        t("นำเข้าแล้ว {ok} รายการ · ล้มเหลว: {failed}", { ok: imported, failed: failed.join("; ") }),
        imported === 0
      );
    } else {
      setStatus(t("นำเข้าแล้ว {ok} รายการ", { ok: imported }));
    }
  }

  function open() {
    const panel = $("#nodes-manager");
    if (!panel) return;
    panel.hidden = false;
    $("#nodes-manage-btn")?.setAttribute("aria-expanded", "true");
    setStatus("");
    refresh(false);
  }

  function close() {
    const panel = $("#nodes-manager");
    if (!panel) return;
    panel.hidden = true;
    $("#nodes-manage-btn")?.setAttribute("aria-expanded", "false");
  }

  function toggle() {
    const panel = $("#nodes-manager");
    if (!panel) return;
    if (panel.hidden) open();
    else close();
  }

  function bind() {
    if (state.bound) return;
    state.bound = true;
    $("#nodes-manage-btn")?.addEventListener("click", toggle);
    $("#nodes-manager-close")?.addEventListener("click", close);
    $("#nodes-test-all-btn")?.addEventListener("click", testAll);
    $("#nodes-delete-selected-btn")?.addEventListener("click", deleteSelected);
    $("#nodes-export-btn")?.addEventListener("click", exportNodes);
    $("#nodes-import-file")?.addEventListener("change", async (event) => {
      const input = event.target;
      const file = input.files && input.files[0];
      await importFile(file);
      input.value = "";
    });
    $("#nodes-search")?.addEventListener("input", (event) => {
      state.query = event.target.value || "";
      renderList();
    });
    $("#nodes-select-all")?.addEventListener("change", (event) => {
      const list = visibleNodes();
      for (const node of list) {
        if (!isEditable(node)) continue;
        if (event.target.checked) state.selected.add(node.id);
        else state.selected.delete(node.id);
      }
      renderList();
    });
  }

  window.PARNodeListManager = {
    init(options = {}) {
      if (typeof options.fetchJson === "function") state.fetchJson = options.fetchJson;
      if (typeof options.reloadMain === "function") state.reloadMain = options.reloadMain;
      if (typeof options.openEdit === "function") state.openEdit = options.openEdit;
      bind();
      return {
        open,
        close,
        toggle,
        refresh,
        isOpen: () => Boolean($("#nodes-manager") && !$("#nodes-manager").hidden),
      };
    },
    copySshCommand,
  };
})();
