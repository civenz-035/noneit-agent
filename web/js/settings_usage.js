/* Settings pane: Usage analytics dashboard (KPIs, budgets, daily chart, model breakdown, history).
 * Classic script exposing window.PARSettingsUsage.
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

  function fmtNum(value) {
    const num = Number(value || 0);
    return Number.isFinite(num) ? num.toLocaleString() : "0";
  }

  function fmtCompact(value) {
    const num = Number(value || 0);
    if (!Number.isFinite(num)) return "0";
    if (num >= 1_000_000) return (num / 1_000_000).toFixed(1) + "M";
    if (num >= 1_000) return (num / 1_000).toFixed(1) + "k";
    return String(Math.round(num));
  }

  function fmtUsd(value) {
    const num = Number(value || 0);
    if (!Number.isFinite(num)) return "$0.0000";
    if (num >= 1) return "$" + num.toFixed(2);
    return "$" + num.toFixed(4);
  }

  function fmtTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  async function apiJson(path) {
    const response = await fetch(path, { credentials: "same-origin" });
    if (!response.ok) {
      throw new Error(`${response.status} ${response.statusText}`);
    }
    return response.json();
  }

  const state = {
    days: 14,
    data: null,
    filter: "",
    wired: false,
  };

  function renderKpis(data) {
    const box = $("usage-cards");
    if (!box) return;
    const today = data.today || {};
    const summary = data.summary || {};
    const cards = [
      {
        label: tr("โทเค็นวันนี้", "Tokens today"),
        value: fmtNum(today.total_tokens),
        sub: `${tr("เข้า", "in")} ${fmtCompact(today.prompt_tokens)} · ${tr("ออก", "out")} ${fmtCompact(today.completion_tokens)}`,
      },
      {
        label: tr("ค่าใช้จ่ายวันนี้", "Cost today"),
        value: fmtUsd(today.cost_usd),
        sub: `${summary.days || state.days}${tr(" วัน:", "d:")} ${fmtUsd(summary.cost_usd)}`,
      },
      {
        label: tr("Runs วันนี้", "Runs today"),
        value: fmtNum(today.runs),
        sub: `${summary.days || state.days}${tr(" วัน:", "d:")} ${fmtNum(summary.runs)}`,
      },
      {
        label: tr("เฉลี่ยโทเค็น/Run", "Avg tokens/run"),
        value: fmtNum(Math.round(summary.avg_tokens_per_run || 0)),
        sub: `${tr("รวม", "total")} ${fmtCompact(summary.total_tokens)}`,
      },
    ];
    box.replaceChildren(
      ...cards.map((item) => {
        const card = node("div", "settings-stat usage-kpi");
        card.appendChild(node("span", "settings-stat-label", item.label));
        card.appendChild(node("span", "settings-stat-value", item.value));
        card.appendChild(node("span", "usage-kpi-sub", item.sub));
        return card;
      })
    );
  }

  function renderBudgets(data) {
    const box = $("usage-budgets");
    if (!box) return;
    const today = data.today || {};
    const limits = data.limits || {};
    const notice = $("usage-price-notice");
    if (notice) notice.hidden = Boolean(limits.prices_configured);

    const meters = [
      {
        label: tr("งบโทเค็นรายวัน", "Daily token budget"),
        used: Number(today.total_tokens || 0),
        limit: Number(limits.max_day_tokens || 0),
        fmt: fmtNum,
      },
      {
        label: tr("งบค่าใช้จ่ายรายวัน", "Daily cost budget"),
        used: Number(today.cost_usd || 0),
        limit: Number(limits.max_day_cost_usd || 0),
        fmt: fmtUsd,
      },
    ];

    box.replaceChildren(
      ...meters.map((m) => {
        const row = node("div", "usage-budget-row");
        const head = node("div", "usage-budget-head");
        head.appendChild(node("span", "usage-budget-label", m.label));
        if (!m.limit) {
          head.appendChild(chip(`${m.fmt(m.used)} / ${tr("ไม่จำกัด", "Unlimited")}`));
        } else {
          const pct = Math.min(100, Math.round((m.used / m.limit) * 100));
          head.appendChild(node("span", "tiny muted", `${m.fmt(m.used)} / ${m.fmt(m.limit)} (${pct}%)`));
        }
        row.appendChild(head);
        const track = node("div", "usage-bar-track");
        const fill = node("div", "usage-bar-fill");
        const ratio = m.limit ? Math.min(100, (m.used / m.limit) * 100) : 0;
        fill.style.width = `${m.limit ? ratio : 0}%`;
        if (ratio >= 90) fill.classList.add("is-danger");
        else if (ratio >= 70) fill.classList.add("is-warn");
        track.appendChild(fill);
        row.appendChild(track);
        return row;
      })
    );
  }

  function renderDailyChart(data) {
    const box = $("usage-chart");
    if (!box) return;
    const daily = Array.isArray(data.daily) ? data.daily : [];
    const maxTokens = daily.reduce((acc, item) => Math.max(acc, Number(item.total_tokens || 0)), 0);
    if (!daily.length || maxTokens === 0) {
      box.replaceChildren(node("p", "empty", tr("ยังไม่มีข้อมูลในช่วงเวลานี้", "No usage recorded in this period")));
      return;
    }
    const bars = node("div", "usage-chart-bars");
    for (const item of daily) {
      const col = node("div", "usage-chart-col");
      const val = Number(item.total_tokens || 0);
      const pct = maxTokens ? Math.max(val > 0 ? 4 : 0, Math.round((val / maxTokens) * 100)) : 0;
      const bar = node("div", "usage-chart-bar");
      bar.style.height = `${pct}%`;
      if (val === 0) bar.classList.add("is-empty");
      col.title = `${item.day}\n${fmtNum(val)} tokens · ${fmtNum(item.runs)} runs · ${fmtUsd(item.cost_usd)}`;
      const label = node("span", "usage-chart-label", (item.day || "").slice(5));
      col.append(bar, label);
      bars.appendChild(col);
    }
    box.replaceChildren(bars);
  }

  function renderModels(data) {
    const box = $("usage-models");
    if (!box) return;
    const items = Array.isArray(data.by_model) ? data.by_model : [];
    if (!items.length) {
      box.replaceChildren(node("p", "empty", tr("ยังไม่มีข้อมูลตามโมเดล", "No model usage yet")));
      return;
    }
    const total = items.reduce((acc, m) => acc + Number(m.total_tokens || 0), 0) || 1;
    box.replaceChildren(
      ...items.map((m) => {
        const share = Math.round((Number(m.total_tokens || 0) / total) * 100);
        const row = node("div", "usage-model-row");
        const top = node("div", "usage-model-head");
        top.appendChild(node("span", "settings-card-title", m.model || "unknown"));
        top.appendChild(chip(`${share}%`, "settings-chip-ok"));
        top.appendChild(chip(fmtUsd(m.cost_usd)));
        row.appendChild(top);
        const track = node("div", "usage-bar-track");
        const fill = node("div", "usage-bar-fill");
        fill.style.width = `${share}%`;
        track.appendChild(fill);
        row.appendChild(track);
        row.appendChild(
          node(
            "div",
            "tiny muted",
            `${fmtNum(m.runs)} runs · ${fmtNum(m.total_tokens)} tokens (${tr("เข้า", "in")} ${fmtCompact(m.prompt_tokens)} / ${tr("ออก", "out")} ${fmtCompact(m.completion_tokens)})`
          )
        );
        return row;
      })
    );
  }

  function renderHistory() {
    const list = $("usage-list");
    if (!list || !state.data) return;
    const recent = Array.isArray(state.data.recent) ? state.data.recent : [];
    const q = state.filter.trim().toLowerCase();
    const filtered = q
      ? recent.filter((item) =>
          [item.model, item.trace_id, item.session_id, item.day]
            .filter(Boolean)
            .join(" ")
            .toLowerCase()
            .includes(q)
        )
      : recent;

    if (!filtered.length) {
      list.replaceChildren(
        node("p", "empty", q ? tr("ไม่พบรายการที่ค้นหา", "No matching runs") : tr("ยังไม่มีการใช้งาน", "No usage yet"))
      );
      return;
    }

    list.replaceChildren(
      ...filtered.map((item) => {
        const card = node("div", "settings-card usage-run-card");
        const head = node("div", "settings-card-head");
        head.appendChild(node("span", "settings-card-title", item.model || item.trace_id || "run"));
        head.appendChild(chip(fmtUsd(item.cost_usd), "settings-chip-ok"));
        card.appendChild(head);
        const meta = [
          `${fmtNum(item.total_tokens)} tokens`,
          `(${tr("เข้า", "in")} ${fmtNum(item.prompt_tokens)} / ${tr("ออก", "out")} ${fmtNum(item.completion_tokens)})`,
          fmtTime(item.created_at) || item.day || "",
        ].filter(Boolean);
        card.appendChild(node("p", "settings-card-desc", meta.join(" · ")));
        return card;
      })
    );
  }

  function exportCsv() {
    const recent = (state.data && state.data.recent) || [];
    if (!recent.length) return;
    const cols = ["created_at", "model", "session_id", "trace_id", "prompt_tokens", "completion_tokens", "total_tokens", "cost_usd"];
    const escape = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [cols.join(",")];
    for (const row of recent) {
      lines.push(cols.map((c) => escape(row[c])).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = node("a");
    link.href = url;
    link.download = `noneit-usage-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  async function load() {
    const list = $("usage-list");
    if (list) list.replaceChildren(node("p", "empty", tr("กำลังโหลด...", "Loading...")));
    try {
      const data = await apiJson(`/api/agent/costs?limit=50&days=${state.days}`);
      state.data = data;
      renderKpis(data);
      renderBudgets(data);
      renderDailyChart(data);
      renderModels(data);
      renderHistory();
    } catch (err) {
      if (list) list.replaceChildren(node("p", "tiny settings-error", err.message));
    }
  }

  function wire() {
    if (state.wired) return;
    state.wired = true;
    $("usage-refresh-btn")?.addEventListener("click", load);
    $("usage-export-btn")?.addEventListener("click", exportCsv);
    $("usage-filter")?.addEventListener("input", (event) => {
      state.filter = event.target.value || "";
      renderHistory();
    });
    document.querySelectorAll("[data-usage-days]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const days = Number(btn.dataset.usageDays || 14);
        state.days = days;
        document.querySelectorAll("[data-usage-days]").forEach((el) => {
          const active = el === btn;
          el.classList.toggle("is-active", active);
          el.setAttribute("aria-pressed", String(active));
        });
        load();
      });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }

  window.PARSettingsUsage = { load };
})();
