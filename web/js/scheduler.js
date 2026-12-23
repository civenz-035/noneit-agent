/* Scheduled jobs drawer: list, create, enable/disable, run now, delete.
 * Reads /api/scheduler/jobs. No build step, no CDN.
 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const locale = () => (window.PARI18n ? window.PARI18n.locale() : "th-TH");

  let fetchJson = null;

  function formatSchedule(job) {
    if (job.cron) return `cron ${job.cron}`;
    if (job.interval_seconds) {
      const minutes = Math.round(job.interval_seconds / 60);
      if (minutes % 60 === 0) {
        const hours = minutes / 60;
        return hours === 1
          ? t("ทุก 1 ชั่วโมง")
          : t("ทุก {hours} ชั่วโมง", { hours });
      }
      return t("ทุก {minutes} นาที", { minutes });
    }
    return t("ไม่มีตาราง");
  }

  function formatDate(value) {
    if (!value) return "-";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "-";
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
      document.body.classList.contains("traces-open") ||
      document.body.classList.contains("scheduler-open");
    $("#backdrop").hidden = !(sidebarOpen || drawerOpen);
  }

  function open() {
    document.body.classList.add("scheduler-open");
    syncBackdrop();
    load();
  }

  function close() {
    document.body.classList.remove("scheduler-open");
    syncBackdrop();
  }

  async function call(path, options) {
    const response = await fetchJson(path, options);
    return response.json();
  }

  async function load() {
    const list = $("#scheduler-list");
    list.replaceChildren(empty(t("กำลังโหลด...")));
    try {
      const data = await call("/api/scheduler/jobs");
      renderJobs(data.jobs || []);
    } catch (error) {
      list.replaceChildren(empty(error.message || t("โหลดไม่สำเร็จ")));
    }
  }

  function renderJobs(jobs) {
    const list = $("#scheduler-list");
    if (!jobs.length) {
      list.replaceChildren(empty(t("ยังไม่มีงานที่ตั้งไว้")));
      return;
    }
    list.replaceChildren(
      ...jobs.map((job) => {
        const card = el("div", "scheduler-job");
        const head = el("div", "scheduler-job-head");
        head.append(el("strong", null, job.name));
        const toggle = el("button", "icon-btn ghost", job.enabled ? "⏸" : "▶");
        toggle.type = "button";
        toggle.title = t(job.enabled ? "หยุดชั่วคราว" : "เปิดใหม่");
        toggle.addEventListener("click", () =>
          setEnabled(job.id, !job.enabled),
        );
        head.append(toggle);
        card.append(head);

        const meta = el("div", "muted tiny");
        meta.append(
          el("div", null, formatSchedule(job)),
          el(
            "div",
            null,
            t("ครั้งถัดไป: {time}", { time: formatDate(job.next_run_at) }) +
              (job.last_status ? ` · ${job.last_status}` : "") +
              (job.recipient ? ` · → ${job.recipient}` : ""),
          ),
        );
        card.append(meta);

        const actions = el("div", "scheduler-job-actions");
        const runNow = el("button", "chip-btn", t("รันเดี๋ยวนี้"));
        runNow.type = "button";
        runNow.addEventListener("click", () => runNowJob(job.id));
        const del = el("button", "icon-btn ghost", "🗑");
        del.type = "button";
        del.title = t("ลบงาน");
        del.addEventListener("click", () => deleteJob(job.id));
        actions.append(runNow, del);
        card.append(actions);
        return card;
      }),
    );
  }

  async function setEnabled(jobId, enabled) {
    try {
      await call(`/api/scheduler/jobs/${encodeURIComponent(jobId)}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      });
      load();
    } catch (error) {
      alert(error.message || t("แก้สถานะไม่สำเร็จ"));
    }
  }

  async function runNowJob(jobId) {
    try {
      await call(`/api/scheduler/jobs/${encodeURIComponent(jobId)}/run`, {
        method: "POST",
      });
      load();
    } catch (error) {
      alert(error.message || t("รันไม่สำเร็จ"));
    }
  }

  async function deleteJob(jobId) {
    if (!window.confirm(t("ลบงานนี้?"))) return;
    try {
      await call(`/api/scheduler/jobs/${encodeURIComponent(jobId)}`, {
        method: "DELETE",
      });
      load();
    } catch (error) {
      alert(error.message || t("ลบไม่สำเร็จ"));
    }
  }

  async function createJob(event) {
    event.preventDefault();
    const status = $("#scheduler-form-status");
    status.textContent = "";

    const name = $("#scheduler-name").value.trim();
    const prompt = $("#scheduler-prompt").value.trim();
    const scheduleMode = $("#scheduler-mode").value;
    const recipient = $("#scheduler-recipient").value.trim();
    if (!name || !prompt) {
      status.textContent = t("กรอกชื่อและคำสั่งก่อน");
      return;
    }

    const payload = {
      name,
      prompt,
      enabled: true,
      channel: recipient ? "whatsapp" : null,
      recipient: recipient || null,
    };
    if (scheduleMode === "interval") {
      const minutes = parseInt($("#scheduler-interval").value, 10);
      if (!minutes || minutes < 1) {
        status.textContent = t("ระบุจำนวนนาที");
        return;
      }
      payload.interval_seconds = minutes * 60;
    } else {
      payload.cron = $("#scheduler-cron").value.trim();
      if (!payload.cron) {
        status.textContent = t("ระบุ cron");
        return;
      }
    }

    try {
      await call("/api/scheduler/jobs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      $("#scheduler-name").value = "";
      $("#scheduler-prompt").value = "";
      $("#scheduler-recipient").value = "";
      load();
    } catch (error) {
      status.textContent = error.message || t("สร้างงานไม่สำเร็จ");
    }
  }

  function bind() {
    $("#scheduler-open").addEventListener("click", () => {
      const menu = $("#settings-menu");
      const modal = $("#settings-modal");
      if (menu) menu.hidden = true;
      if (modal && !modal.hidden) $("#settings-close")?.click();
      $("#settings-btn").setAttribute("aria-expanded", "false");
      open();
    });
    $("#scheduler-close").addEventListener("click", close);
    $("#scheduler-refresh").addEventListener("click", load);
    $("#scheduler-form").addEventListener("submit", createJob);
    $("#scheduler-mode").addEventListener("change", (event) => {
      const mode = event.target.value;
      $("#scheduler-interval-field").hidden = mode !== "interval";
      $("#scheduler-cron-field").hidden = mode !== "cron";
    });
    $("#backdrop").addEventListener("click", close);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  window.PARScheduler = {
    init(options = {}) {
      fetchJson = options.fetchJson || window.fetch;
      bind();
    },
    open,
    close,
  };
})();
