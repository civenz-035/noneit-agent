/* Interactive Skills Manager: list view, toggles, slash use, and editor host. */
(function () {
  "use strict";

  const state = {
    mounted: false,
    skills: [],
    view: "list",
    query: "",
    message: null,
    mount: null,
    root: null,
    loadSeq: 0,
  };

  function tr(th, en) {
    if (window.PARSkillsEditor && typeof window.PARSkillsEditor.tr === "function") {
      return window.PARSkillsEditor.tr(th, en);
    }
    try {
      return window.PARI18n ? (window.PARI18n.isThai() ? th : en) : en;
    } catch (_err) {
      return en;
    }
  }

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function ensureAssets() {
    if (!document.querySelector('link[data-par-skills-css]')) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "/ui/css/skills_ux.css";
      link.dataset.parSkillsCss = "1";
      document.head.appendChild(link);
    }
    if (window.PARSkillsEditor) return Promise.resolve();
    const existing = document.querySelector('script[data-par-skills-editor]');
    if (existing) {
      return new Promise((resolve) => {
        existing.addEventListener("load", () => resolve(), { once: true });
        existing.addEventListener("error", () => resolve(), { once: true });
      });
    }
    return new Promise((resolve) => {
      const script = document.createElement("script");
      script.src = "/ui/js/skills_editor.js";
      script.dataset.parSkillsEditor = "1";
      script.addEventListener("load", () => resolve(), { once: true });
      script.addEventListener("error", () => resolve(), { once: true });
      document.body.appendChild(script);
    });
  }

  async function apiJson(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    const token = localStorage.getItem("par_api_token") || "";
    const headers = Object.assign(
      opts.body ? { "Content-Type": "application/json" } : {},
      token ? { Authorization: `Bearer ${token}` } : {},
      opts.headers || {}
    );
    const response = await fetch(path, Object.assign({}, opts, { headers }));
    if (!response.ok) {
      let detail = `${response.status} ${response.statusText}`;
      try {
        const body = await response.json();
        if (body && body.detail) {
          detail =
            typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
        }
      } catch (_err) {
        /* keep status text */
      }
      throw new Error(detail);
    }
    return response.json();
  }

  function setBanner(el, text, kind) {
    if (!el) return;
    el.textContent = text || "";
    el.className = "skills-banner" + (kind ? " is-" + kind : "");
  }

  function closeSettingsAndPrefillPrompt(value) {
    const prompt = document.getElementById("prompt");
    if (prompt) {
      prompt.value = value;
      prompt.dispatchEvent(new Event("input", { bubbles: true }));
    }
    const closeBtn = document.getElementById("settings-close");
    if (closeBtn) closeBtn.click();
    if (prompt) {
      setTimeout(() => {
        prompt.focus();
        const len = prompt.value.length;
        try {
          prompt.setSelectionRange(len, len);
        } catch (_err) {
          /* ignore */
        }
      }, 0);
    }
  }

  function useSkill(skill) {
    const token = "/" + skill.id + " ";
    const prompt = document.getElementById("prompt");
    const current = prompt ? prompt.value : "";
    const next = current && !/\s$/.test(current) ? current + " " + token : current + token;
    closeSettingsAndPrefillPrompt(next);
  }

  function askAgent() {
    const starter = [
      "Help me create a reusable Skill (SKILL.md) for this workflow. Ask me 2-3 quick questions first, then create skills/<my-skill-id>/SKILL.md with YAML frontmatter (name, description, keywords) and clear step-by-step instructions, and tell me how to trigger it with /<my-skill-id>.",
      "ช่วยสร้าง Skill (SKILL.md) สำหรับงานนี้: ถามฉันสั้นๆ 2-3 ข้อก่อน แล้วสร้างไฟล์ skills/<ชื่อ>/SKILL.md พร้อม frontmatter (name, description, keywords) และขั้นตอนการทำงานที่ชัดเจน",
    ].join("\n\n");
    closeSettingsAndPrefillPrompt(starter);
  }

  function mountStudio() {
    const pane = document.querySelector('[data-settings-pane="skills"]');
    const listEl = document.getElementById("skills-list");
    if (!pane || !listEl) return null;
    const oldRefresh = document.getElementById("skills-refresh-btn");
    if (oldRefresh) {
      oldRefresh.hidden = true;
      oldRefresh.style.display = "none";
    }
    let root = pane.querySelector(".skills-studio");
    if (!root) {
      root = node("div", "skills-studio");
      listEl.replaceChildren(root);
      listEl.classList.remove("settings-card-list");
    }
    state.mount = root;
    state.root = pane;
    state.mounted = true;
    return root;
  }

  function makeButton(label, cls, onClick) {
    const btn = node("button", "skills-btn" + (cls ? " " + cls : ""), label);
    btn.type = "button";
    btn.addEventListener("click", onClick);
    return btn;
  }

  function renderCards(container) {
    container.replaceChildren();
    const query = state.query.trim().toLowerCase();
    const visible = state.skills.filter((skill) => {
      if (!query) return true;
      const haystack = [
        skill.id,
        skill.name,
        skill.description,
        (skill.keywords || []).join(" "),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
    if (!visible.length) {
      container.appendChild(
        node(
          "p",
          "skills-caption",
          state.skills.length
            ? tr("ไม่พบ Skill ที่ตรงกับคำค้นหา", "No skills match your search.")
            : tr("ยังไม่มี Skill — กดสร้างใหม่หรือนำเข้า SKILL.md", "No skills yet — create one or import a SKILL.md.")
        )
      );
      return;
    }
    for (const skill of visible) {
      container.appendChild(renderCard(skill));
    }
  }

  function renderCard(skill) {
    const card = node("article", "skills-card" + (skill.enabled ? "" : " is-disabled"));
    card.dataset.skillId = skill.id;

    const main = node("div", "skills-card-main");
    main.appendChild(node("h4", "skills-card-title", skill.name || skill.id));
    main.appendChild(node("p", "skills-card-desc", skill.description || ""));

    const meta = node("div", "skills-card-meta");
    meta.appendChild(node("code", "skills-id", skill.command || "/" + skill.id));
    const sourcePill = node(
      "span",
      "skills-pill" + (skill.source === "Built-in" ? " is-builtin" : ""),
      skill.source || "Custom"
    );
    meta.appendChild(sourcePill);
    const keywords = skill.keywords || [];
    for (const keyword of keywords.slice(0, 6)) {
      meta.appendChild(node("span", "skills-pill", keyword));
    }
    if (keywords.length > 6) {
      meta.appendChild(node("span", "skills-pill", `+${keywords.length - 6}`));
    }
    if (!skill.enabled) {
      meta.appendChild(
        node("span", "skills-pill is-off", tr("ปิดใช้งาน", "Disabled"))
      );
    }
    main.appendChild(meta);

    const side = node("div", "skills-card-side");
    const toggle = node("button", "skills-toggle");
    toggle.type = "button";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-checked", skill.enabled ? "true" : "false");
    toggle.setAttribute(
      "aria-label",
      tr(`เปิด/ปิด ${skill.name}`, `Enable or disable ${skill.name}`)
    );
    toggle.appendChild(
      node("span", "skills-toggle-track")
    ).appendChild(node("span", "skills-toggle-thumb"));
    toggle.appendChild(node("span", "", skill.enabled ? tr("เปิด", "On") : tr("ปิด", "Off")));
    toggle.addEventListener("click", () => toggleSkill(skill, toggle, card));
    side.appendChild(toggle);

    const actions = node("div", "skills-card-actions");
    const useBtn = makeButton(`/${skill.id}`, "", () => useSkill(skill));
    useBtn.title = tr("ใส่ในช่องแชท", "Insert into chat composer");
    actions.appendChild(useBtn);
    actions.appendChild(
      makeButton(tr("แก้ไข", "Edit"), "", () => openEditor(skill))
    );
    side.appendChild(actions);

    card.appendChild(main);
    card.appendChild(side);
    return card;
  }

  async function toggleSkill(skill, toggle, card) {
    const next = !skill.enabled;
    skill.enabled = next;
    toggle.setAttribute("aria-checked", next ? "true" : "false");
    card.classList.toggle("is-disabled", !next);
    const banner = state.mount ? state.mount.querySelector(".skills-banner") : null;
    try {
      const data = await apiJson(`/api/skills/${encodeURIComponent(skill.id)}/toggle`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: next }),
      });
      const detail = data.skill || data;
      if (detail && typeof detail.enabled === "boolean") skill.enabled = detail.enabled;
      setBanner(banner, tr("อัปเดตแล้ว", "Updated"), "ok");
      document.dispatchEvent(new CustomEvent("par:commands-updated"));
    } catch (error) {
      skill.enabled = !next;
      toggle.setAttribute("aria-checked", skill.enabled ? "true" : "false");
      card.classList.toggle("is-disabled", !skill.enabled);
      setBanner(banner, error.message, "error");
    }
  }

  function renderList() {
    const root = mountStudio();
    if (!root) return;
    state.view = "list";
    root.replaceChildren();

    const bar = node("div", "skills-actionbar");
    bar.appendChild(
      makeButton(tr("+ สร้าง Skill ใหม่", "+ Create New Skill"), "is-primary", () =>
        openEditor(null)
      )
    );

    const importInput = node("input");
    importInput.type = "file";
    importInput.accept = ".md,.markdown,text/markdown,text/plain";
    importInput.hidden = true;
    const importBtn = makeButton(tr("นำเข้า SKILL.md", "Import SKILL.md"), "", () =>
      importInput.click()
    );
    importInput.addEventListener("change", () => {
      const file = importInput.files && importInput.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const text = String(reader.result || "");
        const parsed = window.PARSkillsEditor
          ? window.PARSkillsEditor.parseMarkdown(text)
          : { name: file.name.replace(/\.(md|markdown)$/i, ""), keywords: [], instructions: text };
        const fallbackId = (parsed.name || file.name.replace(/\.(md|markdown)$/i, ""))
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .slice(0, 64);
        openEditor(null, Object.assign({}, parsed, { id: parsed.id || fallbackId || "my-skill" }));
      };
      reader.readAsText(file);
      importInput.value = "";
    });
    bar.appendChild(importBtn);
    bar.appendChild(importInput);
    bar.appendChild(makeButton(tr("ให้เอเจนต์สร้าง", "Ask Agent to Create a Skill"), "", askAgent));
    bar.appendChild(makeButton(tr("รีเฟรช", "Refresh"), "", () => load(true)));
    root.appendChild(bar);

    root.appendChild(
      node(
        "p",
        "skills-caption",
        tr(
          "Skill คือคู่มือที่เอเจนต์โหลดเมื่อตรงกับ keywords หรือเรียกด้วย /ชื่อ-skill ใช้สวิตช์เพื่อเปิด/ปิดได้ทันที",
          "Skills are instructions the agent loads when keywords match or when you type /skill-id. Use the switch to enable or disable instantly."
        )
      )
    );

    const banner = node("div", "skills-banner");
    banner.setAttribute("role", "status");
    banner.setAttribute("aria-live", "polite");
    if (state.message) {
      setBanner(banner, state.message.text, state.message.kind);
      state.message = null;
    }
    root.appendChild(banner);

    let search = null;
    if (state.skills.length > 3) {
      search = node("input", "skills-search");
      search.type = "search";
      search.placeholder = tr("ค้นหา Skill...", "Search skills...");
      search.value = state.query;
      search.setAttribute("aria-label", tr("ค้นหา Skill", "Search skills"));
      root.appendChild(search);
    }
    const cards = node("div", "skills-cards");
    root.appendChild(cards);
    if (search) {
      search.addEventListener("input", () => {
        state.query = search.value;
        renderCards(cards);
      });
    }
    renderCards(cards);
  }

  function openEditor(skill, prefill) {
    const root = mountStudio();
    if (!root) return;
    state.view = "editor";
    if (!window.PARSkillsEditor) return;
    window.PARSkillsEditor.render(root, {
      skill,
      prefill: prefill || {},
      apiJson,
      onBack: () => renderList(),
      onSaved: (detail) => {
        if (detail && detail.id) {
          const idx = state.skills.findIndex((item) => item.id === detail.id);
          const cardItem = {
            id: detail.id,
            name: detail.name,
            description: detail.description,
            keywords: detail.keywords || detail.triggers || [],
            enabled: detail.enabled !== false,
            source: detail.source || "Custom",
            command: detail.command || `/${detail.id}`,
            updated_at: detail.updated_at || "",
          };
          if (idx === -1) state.skills.push(cardItem);
          else state.skills[idx] = cardItem;
        }
        state.message = { text: tr("บันทึกแล้ว", "Saved"), kind: "ok" };
        renderList();
      },
      onDeleted: (id) => {
        state.skills = state.skills.filter((item) => item.id !== id);
        state.message = { text: tr("ลบแล้ว", "Deleted"), kind: "ok" };
        renderList();
      },
    });
  }

  async function load(force) {
    await ensureAssets();
    const root = mountStudio();
    if (!root) return;
    if (state.view === "editor" && !force) return;
    const seq = ++state.loadSeq;
    if (state.view !== "editor") {
      root.replaceChildren(node("p", "skills-caption", tr("กำลังโหลด...", "Loading...")));
    }
    try {
      const data = await apiJson("/api/skills");
      if (seq !== state.loadSeq) return;
      state.skills = Array.isArray(data.skills) ? data.skills : [];
      renderList();
    } catch (error) {
      if (seq !== state.loadSeq) return;
      state.message = { text: error.message, kind: "error" };
      renderList();
    }
  }

  document.addEventListener("par:langchange", () => {
    if (state.mounted && state.view === "list") renderList();
  });

  window.PARSkills = {
    load: () => load(true),
    ensureAssets,
    useSkill,
    askAgent,
  };
})();
