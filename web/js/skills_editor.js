/* SKILL.md editor view, import parser, export builder, and bilingual labels. */
(function () {
  "use strict";

  const ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
  const FRONTMATTER_FENCE = /^\s*---\s*$/;

  function isThai() {
    try {
      return window.PARI18n ? window.PARI18n.isThai() : true;
    } catch (_err) {
      return true;
    }
  }

  function tr(th, en) {
    return isThai() ? th : en;
  }

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function slugify(raw) {
    const value = String(raw || "")
      .normalize("NFKD")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64);
    return value || "my-skill";
  }

  function unquote(value) {
    const text = String(value || "").trim();
    if (
      (text.startsWith('"') && text.endsWith('"')) ||
      (text.startsWith("'") && text.endsWith("'"))
    ) {
      try {
        return text.startsWith('"') ? JSON.parse(text) : text.slice(1, -1);
      } catch (_err) {
        return text.slice(1, -1);
      }
    }
    return text;
  }

  function parseMarkdown(rawText) {
    const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
    const meta = {};
    let bodyLines = lines;
    let bodyStart = 0;
    if (lines[0] && FRONTMATTER_FENCE.test(lines[0])) {
      for (let i = 1; i < lines.length; i += 1) {
        if (FRONTMATTER_FENCE.test(lines[i])) {
          bodyStart = i + 1;
          break;
        }
      }
      let lastKey = null;
      for (let i = 1; i < bodyStart - 1; i += 1) {
        const line = lines[i];
        if (!line.trim()) continue;
        const listMatch = line.match(/^\s*-\s+(.*)$/);
        if (listMatch && lastKey) {
          if (!Array.isArray(meta[lastKey])) meta[lastKey] = [];
          meta[lastKey].push(unquote(listMatch[1]));
          continue;
        }
        const kv = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
        if (!kv) continue;
        const key = kv[1].toLowerCase();
        const value = kv[2].trim();
        lastKey = key;
        if (!value) {
          meta[key] = "";
        } else if (value.startsWith("[") && value.endsWith("]")) {
          meta[key] = value
            .slice(1, -1)
            .split(",")
            .map((part) => unquote(part))
            .filter(Boolean);
        } else {
          meta[key] = unquote(value);
        }
      }
      bodyLines = lines.slice(bodyStart);
    }
    let keywords = meta.keywords !== undefined ? meta.keywords : meta.triggers;
    if (typeof keywords === "string") {
      keywords = keywords
        .split(",")
        .map((part) => part.trim())
        .filter(Boolean);
    }
    if (!Array.isArray(keywords)) keywords = [];
    const name = String(meta.name || "");
    return {
      id: meta.id ? slugify(meta.id) : "",
      name,
      description: String(meta.description || ""),
      keywords: keywords.map((k) => String(k).trim()).filter(Boolean),
      source: String(meta.source || ""),
      instructions: bodyLines.join("\n").trim(),
    };
  }

  function quoteYaml(value) {
    return JSON.stringify(String(value || ""));
  }

  function buildMarkdown(data) {
    const keywords = Array.isArray(data.keywords)
      ? data.keywords.filter(Boolean)
      : [];
    const lines = [
      "---",
      `name: ${quoteYaml(data.name)}`,
      `description: ${quoteYaml(data.description)}`,
    ];
    if (keywords.length) {
      lines.push("keywords:");
      for (const keyword of keywords) {
        lines.push(`  - ${quoteYaml(keyword)}`);
      }
    } else {
      lines.push("keywords: []");
    }
    lines.push(`source: ${quoteYaml(data.source || "Custom")}`);
    lines.push("---", "", String(data.instructions || "").trim(), "");
    return lines.join("\n");
  }

  function field(label, control) {
    const wrap = node("label", "skills-field");
    wrap.appendChild(node("span", "skills-field-label", label));
    wrap.appendChild(control);
    return wrap;
  }

  function render(container, opts) {
    const skill = opts.skill || null;
    const prefill = opts.prefill || {};
    const editing = Boolean(skill);

    const root = node("div", "skills-editor");

    const head = node("div", "skills-editor-head");
    const backBtn = node("button", "skills-btn", tr("← กลับ", "← Back"));
    backBtn.type = "button";
    backBtn.addEventListener("click", () => opts.onBack && opts.onBack());
    head.appendChild(backBtn);
    head.appendChild(
      node(
        "h4",
        "skills-editor-title",
        editing ? tr(`แก้ไข Skill: ${skill.name}`, `Edit Skill: ${skill.name}`) : tr("สร้าง Skill ใหม่", "Create New Skill")
      )
    );
    root.appendChild(head);

    const idInput = node("input", "skills-input");
    idInput.type = "text";
    idInput.placeholder = "my-skill";
    idInput.autocomplete = "off";
    idInput.value = editing
      ? skill.id
      : prefill.id || (prefill.name ? slugify(prefill.name) : "");
    if (editing) idInput.disabled = true;

    const nameInput = node("input", "skills-input");
    nameInput.type = "text";
    nameInput.placeholder = tr("ชื่อ Skill", "Skill name");
    nameInput.value = editing ? skill.name : prefill.name || "";

    const descInput = node("input", "skills-input");
    descInput.type = "text";
    descInput.placeholder = tr("อธิบายสั้นๆ ว่าใช้เมื่อไหร่", "Short description of when to use it");
    descInput.value = editing ? skill.description : prefill.description || "";

    const kwInput = node("input", "skills-input");
    kwInput.type = "text";
    kwInput.placeholder = "beam, slab, concrete";
    kwInput.value = editing
      ? (skill.keywords || []).join(", ")
      : (prefill.keywords || []).join(", ");

    const bodyInput = node("textarea", "skills-textarea");
    bodyInput.spellcheck = false;
    bodyInput.value = editing
      ? skill.instructions || skill.body || ""
      : prefill.instructions ||
        [
          "# New skill",
          "",
          "## When to use",
          "Describe the situations where this skill applies.",
          "",
          "## Instructions",
          "1. First step",
          "2. Second step",
        ].join("\n");

    let idTouched = editing || Boolean(prefill.id);
    idInput.addEventListener("input", () => {
      idTouched = true;
    });
    nameInput.addEventListener("input", () => {
      if (!editing && !idTouched) idInput.value = slugify(nameInput.value);
    });

    root.appendChild(field(tr("Skill ID (ตัวพิมพ์เล็ก a-z, 0-9, -, _)", "Skill ID (lowercase a-z, 0-9, -, _)"), idInput));
    root.appendChild(field(tr("ชื่อ", "Name"), nameInput));
    root.appendChild(field(tr("คำอธิบาย", "Description"), descInput));
    root.appendChild(field(tr("Keywords (คั่นด้วยจุลภาค)", "Keywords (comma separated)"), kwInput));
    root.appendChild(field(tr("คำแนะนำ (Markdown)", "Instructions (Markdown)"), bodyInput));

    const status = node("div", "skills-banner");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    root.appendChild(status);

    function setStatus(text, kind) {
      status.textContent = text || "";
      status.className = "skills-banner" + (kind ? " is-" + kind : "");
    }

    function readFields() {
      return {
        id: idInput.value.trim(),
        name: nameInput.value.trim() || idInput.value.trim(),
        description: descInput.value.trim(),
        keywords: kwInput.value
          .split(",")
          .map((part) => part.trim())
          .filter(Boolean),
        instructions: bodyInput.value.trim(),
        source: skill && skill.source ? skill.source : "Custom",
      };
    }

    const foot = node("div", "skills-editor-foot");
    const left = node("div", "skills-card-actions");
    const right = node("div", "skills-card-actions");

    const importInput = node("input");
    importInput.type = "file";
    importInput.accept = ".md,.markdown,text/markdown,text/plain";
    importInput.hidden = true;
    const importBtn = node("button", "skills-btn", tr("นำเข้า SKILL.md", "Import SKILL.md"));
    importBtn.type = "button";
    importBtn.addEventListener("click", () => importInput.click());
    importInput.addEventListener("change", () => {
      const file = importInput.files && importInput.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const parsed = parseMarkdown(String(reader.result || ""));
        if (!editing) {
          const fromFile = file.name.replace(/\.(md|markdown)$/i, "");
          idInput.value = parsed.id || slugify(parsed.name || fromFile);
          idTouched = true;
        }
        if (parsed.name) nameInput.value = parsed.name;
        if (parsed.description) descInput.value = parsed.description;
        if (parsed.keywords.length) kwInput.value = parsed.keywords.join(", ");
        if (parsed.instructions) bodyInput.value = parsed.instructions;
        setStatus(tr("อิมพอร์ต SKILL.md แล้ว", "Imported SKILL.md"), "ok");
      };
      reader.onerror = () => setStatus(tr("อ่านไฟล์ไม่สำเร็จ", "Could not read file"), "error");
      reader.readAsText(file);
      importInput.value = "";
    });
    left.appendChild(importBtn);
    left.appendChild(importInput);

    const exportBtn = node("button", "skills-btn", tr("ส่งออก SKILL.md", "Export SKILL.md"));
    exportBtn.type = "button";
    exportBtn.addEventListener("click", () => {
      const fields = readFields();
      const blob = new Blob([buildMarkdown(fields)], { type: "text/markdown" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${fields.id || "skill"}.SKILL.md`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    left.appendChild(exportBtn);

    if (editing) {
      const deleteBtn = node("button", "skills-btn is-danger", tr("ลบ Skill", "Delete"));
      deleteBtn.type = "button";
      deleteBtn.addEventListener("click", async () => {
        const ok = window.confirm(
          tr(`ลบ Skill "${skill.id}" ใช่ไหม?`, `Delete skill "${skill.id}"?`)
        );
        if (!ok) return;
        deleteBtn.disabled = true;
        try {
          await opts.apiJson(`/api/skills/${encodeURIComponent(skill.id)}`, {
            method: "DELETE",
          });
          if (opts.onDeleted) opts.onDeleted(skill.id);
        } catch (error) {
          deleteBtn.disabled = false;
          setStatus(error.message, "error");
        }
      });
      left.appendChild(deleteBtn);
    }

    const saveBtn = node("button", "skills-btn is-primary", tr("บันทึก", "Save changes"));
    saveBtn.type = "button";
    saveBtn.addEventListener("click", async () => {
      const fields = readFields();
      if (!ID_RE.test(fields.id)) {
        setStatus(
          tr(
            "Skill ID ต้องเป็นตัวพิมพ์เล็ก a-z, 0-9, - หรือ _ เท่านั้น",
            "Skill ID must use lowercase a-z, 0-9, - or _ only."
          ),
          "error"
        );
        return;
      }
      if (!fields.name) {
        setStatus(tr("กรุณาใส่ชื่อ Skill", "Please enter a skill name."), "error");
        return;
      }
      saveBtn.disabled = true;
      setStatus(tr("กำลังบันทึก...", "Saving..."), "");
      try {
        const data = await opts.apiJson(`/api/skills/${encodeURIComponent(fields.id)}`, {
          method: "PUT",
          body: JSON.stringify({
            name: fields.name,
            description: fields.description,
            keywords: fields.keywords,
            instructions: fields.instructions,
            source: fields.source,
          }),
        });
        setStatus(tr("บันทึกแล้ว", "Saved"), "ok");
        document.dispatchEvent(new CustomEvent("par:commands-updated"));
        if (opts.onSaved) opts.onSaved(data.skill || data);
      } catch (error) {
        saveBtn.disabled = false;
        setStatus(error.message, "error");
      }
    });
    right.appendChild(saveBtn);

    foot.appendChild(left);
    foot.appendChild(right);
    root.appendChild(foot);

    container.replaceChildren(root);
    (editing ? nameInput : idInput).focus();
  }

  window.PARSkillsEditor = {
    tr,
    slugify,
    parseMarkdown,
    buildMarkdown,
    render,
  };
})();
