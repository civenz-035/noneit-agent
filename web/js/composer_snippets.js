/* Composer snippet attachments: removable <file>:<start>-<end> chips and
 * outgoing workspace context serialization for editor selections.
 * Classic script loaded after composer.js (augments window.PARComposer) and
 * before editor_selection_context.js.
 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const MAX_SNIPPETS = 12;
  const MAX_TOTAL_CHARS = 60000;

  function core() {
    return window.PARComposerCore || null;
  }

  function baseName(path) {
    const parts = String(path || "").split(/[\\/]/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : String(path || "");
  }

  function rangeText(item) {
    const start = Number(item.startLine) || 1;
    const end = Math.max(start, Number(item.endLine) || start);
    return end > start ? `${start}-${end}` : `${start}`;
  }

  function chipLabel(item) {
    const start = Number(item.startLine) || 1;
    const end = Math.max(start, Number(item.endLine) || start);
    return `${baseName(item.path)}:${start}-${end}`;
  }

  function fenceFor(text) {
    return String(text || "").indexOf("```") === -1 ? "```" : "````";
  }

  function render(box) {
    const state = core()?.state;
    const host = box || $("#attachments");
    if (!state || !host || !Array.isArray(state.snippets)) return;
    for (const item of state.snippets) {
      const chip = document.createElement("span");
      chip.className = "attach-chip attach-snippet-chip";
      chip.dataset.path = item.path;
      chip.dataset.range = rangeText(item);
      chip.title = t("ส่วนที่เลือกจาก {file} บรรทัด {range}", {
        file: item.path,
        range: rangeText(item),
      });

      const kind = document.createElement("span");
      kind.className = "attach-kind";
      kind.textContent = "SEL";

      const name = document.createElement("span");
      name.className = "attach-name attach-snippet-label";
      name.textContent = chipLabel(item);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "attach-remove";
      remove.textContent = "×";
      remove.title = t("เอาส่วนที่เลือกออก");
      remove.setAttribute("aria-label", remove.title);
      remove.addEventListener("click", () => {
        state.snippets = state.snippets.filter((entry) => entry !== item);
        core()?.renderAttachments?.();
      });
      chip.append(kind, name, remove);
      host.appendChild(chip);
    }
  }

  function context() {
    const state = core()?.state;
    if (!state || !Array.isArray(state.snippets) || !state.snippets.length) return "";
    const parts = [t("ข้อความที่แนบจากตัวแก้ไข:")];
    for (const item of state.snippets) {
      const range = rangeText(item);
      const fence = fenceFor(item.text);
      parts.push(
        `### ${item.path}:${range} (${item.language || "plaintext"})\n` +
          `${fence}${item.language || ""}\n${item.text || ""}\n${fence}`
      );
    }
    return parts.join("\n\n");
  }

  function totalChars(state) {
    return (state.snippets || []).reduce((sum, item) => sum + String(item.text || "").length + 40, 0);
  }

  function attach(raw) {
    const state = core()?.state;
    if (!state || !raw || typeof raw !== "object") {
      return { ok: false, message: t("แนบส่วนที่เลือกไม่ได้: ข้อมูลว่าง") };
    }
    if (!Array.isArray(state.snippets)) state.snippets = [];
    const path = String(raw.path || "").trim();
    const text = String(raw.text || "");
    const startLine = Math.max(1, Number(raw.startLine) || 1);
    const endLine = Math.max(startLine, Number(raw.endLine) || startLine);
    if (!path || !text) {
      return { ok: false, message: t("แนบส่วนที่เลือกไม่ได้: ไม่มีข้อความที่เลือก") };
    }
    if (state.snippets.some((item) =>
      item.path === path && item.startLine === startLine && item.endLine === endLine)) {
      return { ok: false, duplicate: true, message: t("แนบส่วนที่เลือกนี้แล้ว") };
    }
    if (state.snippets.length >= MAX_SNIPPETS) {
      return { ok: false, message: t("แนบส่วนที่เลือกได้สูงสุด {max} รายการ", { max: MAX_SNIPPETS }) };
    }
    if (totalChars(state) + text.length + 40 > MAX_TOTAL_CHARS) {
      return { ok: false, message: t("เนื้อหารวมเกิน {kb}KB — เอารายการที่แนบไว้ออกก่อน", { kb: MAX_TOTAL_CHARS / 1000 }) };
    }
    const item = {
      kind: "snippet",
      path,
      name: baseName(path),
      language: String(raw.language || "plaintext"),
      startLine,
      endLine,
      text,
    };
    state.snippets.push(item);
    core()?.renderAttachments?.();
    const meta = $("#attach-meta");
    if (meta) {
      meta.textContent = t("แนบโค้ดส่วนที่เลือกแล้ว · {file}:{range}", {
        file: baseName(path),
        range: rangeText(item),
      });
    }
    const prompt = $("#prompt");
    if (prompt && typeof prompt.focus === "function") prompt.focus();
    return { ok: true, item, message: meta?.textContent || "" };
  }

  function clear() {
    const state = core()?.state;
    if (state) state.snippets = [];
  }

  window.PARComposerSnippets = { attach, context, render, clear, chipLabel, rangeText };

  if (window.PARComposer) {
    window.PARComposer.attachSnippet = (item) => attach(item);
  }
})();
