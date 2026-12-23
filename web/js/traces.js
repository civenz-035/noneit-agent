/* Traces drawer: recent agent runs with step, tool, latency and token detail.
 * Reads /api/agent/traces and /api/agent/traces/{id}. No build step, no CDN.
 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const locale = () => (window.PARI18n ? window.PARI18n.locale() : "th-TH");

  let fetchJson = null;
  let selected = null;

  function shortId(id) {
    if (!id) return "-";
    return id.length > 10 ? `${id.slice(0, 8)}…` : id;
  }

  function formatMs(ms) {
    const value = Number(ms) || 0;
    return value >= 1000 ? `${(value / 1000).toFixed(1)}s` : `${Math.round(value)}ms`;
  }

  function formatDate(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleString(locale(), {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function empty(message) {
    return el("p", "empty", message);
  }

  function syncBackdrop() {
    const sidebarOpen =
      document.body.classList.contains("sidebar-open") && window.innerWidth < 900;
    const drawerOpen =
      document.body.classList.contains("approvals-open") ||
      document.body.classList.contains("traces-open");
    $("#backdrop").hidden = !(sidebarOpen || drawerOpen);
  }

  function open() {
    document.body.classList.add("traces-open");
    selected = null;
    $("#trace-detail").hidden = true;
    $("#trace-list").hidden = false;
    syncBackdrop();
    load();
  }

  function close() {
    document.body.classList.remove("traces-open");
    syncBackdrop();
  }

  async function load() {
    const list = $("#trace-list");
    list.replaceChildren(empty(t("กำลังโหลด...")));
    try {
      const response = await fetchJson("/api/agent/traces?limit=30");
      const payload = await response.json();
      renderList(payload.traces || []);
    } catch (error) {
      list.replaceChildren(
        empty(t("โหลด traces ไม่ได้: {message}", { message: error.message }))
      );
    }
  }

  function renderList(traces) {
    const list = $("#trace-list");
    if (!traces.length) {
      list.replaceChildren(empty(t("ยังไม่มี run — ส่งข้อความให้ agent ก่อน")));
      return;
    }
    list.replaceChildren();
    for (const trace of traces) {
      const card = el("button", "trace-card");
      card.type = "button";
      card.dataset.traceId = trace.trace_id;

      const head = el("div", "trace-card-head");
      head.append(
        el("span", `trace-stop ${trace.stop_reason || ""}`, trace.stop_reason || "-")
      );
      head.append(el("span", "muted tiny", formatDate(trace.created_at)));

      const title = el("div", "trace-card-title", trace.model || "(unknown model)");
      const meta = el(
        "div",
        "trace-card-meta muted tiny",
        `${trace.total_steps} steps · ${trace.total_tokens} tok · ${formatMs(
          trace.total_latency_ms
        )} · ${shortId(trace.trace_id)}`
      );
      card.append(head, title, meta);
      card.addEventListener("click", () => showTrace(trace.trace_id));
      list.append(card);
    }
  }

  async function showTrace(traceId) {
    selected = traceId;
    const detail = $("#trace-detail");
    const steps = $("#trace-steps");
    steps.replaceChildren(empty(t("กำลังโหลด...")));
    detail.hidden = false;
    $("#trace-list").hidden = true;
    $("#trace-detail-title").textContent = traceId;
    try {
      const response = await fetchJson(`/api/agent/traces/${encodeURIComponent(traceId)}`);
      renderTrace(await response.json());
    } catch (error) {
      steps.replaceChildren(
        empty(t("โหลด trace ไม่ได้: {message}", { message: error.message }))
      );
    }
  }

  function renderTrace(trace) {
    const steps = $("#trace-steps");
    steps.replaceChildren();

    const summary = el("div", "trace-summary");
    for (const [label, value] of [
      ["model", trace.model],
      ["stop", trace.stop_reason],
      ["steps", trace.total_steps],
      ["tokens", trace.total_tokens],
      ["latency", formatMs(trace.total_latency_ms)],
      ["session", shortId(trace.session_id)],
      ["when", formatDate(trace.created_at)],
    ]) {
      const row = el("div", "trace-summary-row");
      row.append(el("span", "muted tiny", label), el("span", "", String(value ?? "-")));
      summary.append(row);
    }
    steps.append(summary);

    if (trace.error) {
      steps.append(el("pre", "trace-error", trace.error));
    }

    for (const step of trace.steps || []) {
      const card = el("div", "trace-step");
      const head = el("div", "trace-step-head");
      head.append(el("strong", "", `step ${step.step_number}`));
      head.append(
        el(
          "span",
          "muted tiny",
          `${formatMs(step.llm_latency_ms)} · ${step.total_tokens} tok`
        )
      );
      card.append(head);

      if (step.tool_calls && step.tool_calls.length) {
        const tools = el("div", "trace-tools");
        for (const name of step.tool_calls) tools.append(el("code", "", name));
        card.append(tools);
      }
      if (step.tool_errors) {
        card.append(
          el(
            "p",
            "trace-error tiny",
            `${step.tool_errors} tool error(s), ${formatMs(step.tool_latency_ms)} in tools`
          )
        );
      }
      steps.append(card);
    }

    if (!(trace.steps || []).length)
      steps.append(empty(t("trace นี้ไม่มี step")));

    const raw = el("details", "trace-raw");
    raw.append(el("summary", "", t("JSON ดิบ")));
    raw.append(el("pre", "", JSON.stringify(trace, null, 2)));
    steps.append(raw);
  }

  function back() {
    selected = null;
    $("#trace-detail").hidden = true;
    $("#trace-list").hidden = false;
    load();
  }

  function bind() {
    $("#traces-open").addEventListener("click", () => {
      const menu = $("#settings-menu");
      const modal = $("#settings-modal");
      if (menu) menu.hidden = true;
      if (modal && !modal.hidden) $("#settings-close")?.click();
      $("#settings-btn").setAttribute("aria-expanded", "false");
      open();
    });
    $("#traces-close").addEventListener("click", close);
    $("#traces-refresh").addEventListener("click", () => (selected ? showTrace(selected) : load()));
    $("#trace-back").addEventListener("click", back);
    $("#backdrop").addEventListener("click", close);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  window.PARTraces = {
    init(options = {}) {
      fetchJson = options.fetchJson || window.fetch;
      bind();
    },
    open,
    close,
  };

  document.addEventListener("par:langchange", () => {
    if (selected) showTrace(selected);
    else if (document.body.classList.contains("traces-open")) load();
  });
})();
