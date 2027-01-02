/* Settings Commands panel: Custom slash commands CRUD and import. */
(function () {
  "use strict";

  const state = {
    mounted: false,
    commands: [],
    view: "list",
    editTarget: null,
    message: null,
    loadSeq: 0,
  };

  function tr(th, en) {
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

  function setBanner(el, text, kind) {
    if (!el) return;
    el.textContent = text || "";
    el.className = "commands-banner" + (kind ? " is-" + kind : "");
  }

  async function apiJson(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    const token = localStorage.getItem("par_api_token") || "";
    const headers = Object.assign(
      opts.body ? { "Content-Type": "application/json" } : {},
      token ? { Authorization: "Bearer " + token } : {},
      opts.headers || {}
    );
    const response = await fetch(path, Object.assign({}, opts, { headers }));
    if (!response.ok) {
      let detail = response.status + " " + response.statusText;
      try {
        const body = await response.json();
        if (body && body.detail) {
          detail =
            typeof body.detail === "string"
              ? body.detail
              : JSON.stringify(body.detail);
        }
      } catch (_err) {}
      throw new Error(detail);
    }
    return response.json();
  }

  function dispatchCommandsUpdated() {
    document.dispatchEvent(new CustomEvent("par:commands-updated"));
  }

  function sanitizeName(value) {
    return (value || "")
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
 .replace(/^-+|-+$/g, "")
      .slice(0, 64);
  }

  // --------------------------------------------------------------- list view
  function mountPanel() {
    const pane = document.querySelector('[data-settings-pane="commands"]');
    if (!pane) return null;
    const placeholder = pane.querySelector("#commands-list");
    if (placeholder) {
      const group = placeholder.closest(".settings-group");
      if (group) {
        group.hidden = true;
        group.style.display = "none";
      } else {
        placeholder.hidden = true;
        placeholder.style.display = "none";
      }
    }
    let root = pane.querySelector(".commands-studio");
    if (!root) {
      root = node("div", "commands-studio");
      pane.appendChild(root);
    }
    state.mounted = true;
    return root;
  }

  function renderList() {
    const root = mountPanel();
    if (!root) return;
    state.view = "list";
    root.replaceChildren();

    const bar = node("div", "commands-actionbar");
    bar.appendChild(
      makeButton(
        tr("+ สร้างคำสั่งใหม่", "+ Create Command"),
        "is-primary",
        () => openEditor(null)
      )
    );

    const importInput = node("input");
    importInput.type = "file";
    importInput.accept = ".md,.json,.markdown";
    importInput.hidden = true;
    const importBtn = makeButton(
      tr("นำเข้าไฟล์", "Import File"),
      "",
      function () {
        importInput.click();
      }
    );
    importInput.addEventListener("change", function () {
      const file = importInput.files && importInput.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = function () {
        showImportPreview(file.name, String(reader.result || ""));
      };
      reader.readAsText(file);
      importInput.value = "";
    });
    bar.appendChild(importBtn);
    bar.appendChild(importInput);
    bar.appendChild(makeButton(tr("รีเฟรช", "Refresh"), "", function () {
      load(true);
    }));
    root.appendChild(bar);

    root.appendChild(
      node(
        "p",
        "commands-caption",
        tr(
          "คำสั่ง custom (Custom Commands) ใช้เพื่อสั่ง agent ทำงานตาม template ที่กำหนด เรียกได้จาก /ชื่อคำสั่ง",
          "Custom commands run agent workflows from a template. Invoke with /command-name."
        )
      )
    );

    const banner = node("div", "commands-banner");
    banner.setAttribute("role", "status");
    banner.setAttribute("aria-live", "polite");
    if (state.message) {
      setBanner(banner, state.message.text, state.message.kind);
      state.message = null;
    }
    root.appendChild(banner);

    const cards = node("div", "commands-cards");
    root.appendChild(cards);
    renderCards(cards);
  }

  function renderCards(container) {
    container.replaceChildren();
    if (!state.commands.length) {
      container.appendChild(
        node(
          "p",
          "commands-caption",
          tr(
            "ยังไม่มีคำสั่ง — กดสร้างใหม่หรือนำเข้าไฟล์",
            "No commands yet — create one or import a file."
          )
        )
      );
      return;
    }
    for (const cmd of state.commands) {
      container.appendChild(renderCard(cmd));
    }
  }

  function renderCard(cmd) {
    const card = node("article", "commands-card");
    card.dataset.cmdName = cmd.name;

    const main = node("div", "commands-card-main");
    main.appendChild(node("h4", "commands-card-title", cmd.name));
    main.appendChild(node("p", "commands-card-desc", cmd.description || ""));

    const meta = node("div", "commands-card-meta");
    meta.appendChild(node("code", "commands-id", "/" + cmd.name));
    if (cmd.aliases && cmd.aliases.length) {
      for (const alias of cmd.aliases.slice(0, 3)) {
        meta.appendChild(node("span", "commands-pill", alias));
      }
    }
    main.appendChild(meta);

    const side = node("div", "commands-card-side");
    const actions = node("div", "commands-card-actions");
    actions.appendChild(
      makeButton(tr("แก้ไข", "Edit"), "", function () {
        openEditor(cmd);
      })
    );
    actions.appendChild(
      makeButton(tr("ลบ", "Delete"), "is-danger", function () {
        deleteCommand(cmd.name);
      })
    );
    side.appendChild(actions);

    card.appendChild(main);
    card.appendChild(side);
    return card;
  }

  function makeButton(label, cls, onClick) {
    const btn = node("button", "commands-btn" + (cls ? " " + cls : ""), label);
    btn.type = "button";
    btn.addEventListener("click", onClick);
    return btn;
  }

  // -------------------------------------------------------------- editor view
  function openEditor(cmd) {
    const root = mountPanel();
    if (!root) return;
    state.view = "editor";
    state.editTarget = cmd;
    root.replaceChildren();

    const form = node("form", "commands-form");
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      saveEditor();
    });

    const head = node("div", "commands-form-head");
    const backBtn = makeButton(
      tr("‹ กลับ", "‹ Back"),
      "",
      function () {
        renderList();
      }
    );
    head.appendChild(backBtn);
    form.appendChild(head);

    const titleText = cmd
      ? tr("แก้ไขคำสั่ง", "Edit Command")
      : tr("สร้างคำสั่งใหม่", "Create Command");
    form.appendChild(node("h3", "commands-form-title", titleText));

    const nameField = node("div", "commands-field");
    nameField.appendChild(node("label", "commands-label", tr("ชื่อคำสั่ง", "Command name")));
    const nameInput = node("input", "commands-input");
    nameInput.type = "text";
    nameInput.id = "cmd-edit-name";
    nameInput.placeholder = "my-command";
    nameInput.value = cmd ? cmd.name : "";
    nameInput.required = true;
    nameField.appendChild(nameInput);
    form.appendChild(nameField);

    const descField = node("div", "commands-field");
    descField.appendChild(node("label", "commands-label", tr("คำอธิบาย", "Description")));
    const descInput = node("input", "commands-input");
    descInput.type = "text";
    descInput.id = "cmd-edit-desc";
    descInput.placeholder = tr("คำอธิบายสั้นๆ", "Short description");
    descInput.value = cmd ? cmd.description || "" : "";
    descField.appendChild(descInput);
    form.appendChild(descField);

    const aliasesField = node("div", "commands-field");
    aliasesField.appendChild(node("label", "commands-label", tr("นามแฝง (คั่นด้วย ,)", "Aliases (comma-separated)")));
    const aliasesInput = node("input", "commands-input");
    aliasesInput.type = "text";
    aliasesInput.id = "cmd-edit-aliases";
    aliasesInput.placeholder = "alias1, alias2";
    aliasesInput.value = cmd && cmd.aliases ? cmd.aliases.join(", ") : "";
    aliasesField.appendChild(aliasesInput);
    form.appendChild(aliasesField);

    const templateField = node("div", "commands-field");
    templateField.appendChild(
      node("label", "commands-label", tr("Template (ใช้ $ARGUMENTS สำหรับ arguments จากผู้ใช้)", "Template (use $ARGUMENTS for user input)"))
    );
    const templateArea = node("textarea", "commands-textarea");
    templateArea.id = "cmd-edit-template";
    templateArea.placeholder = "Run the following workflow: $ARGUMENTS";
    templateArea.rows = 6;
    templateArea.value = cmd ? cmd.prompt_template || "" : "";
    templateField.appendChild(templateArea);
    form.appendChild(templateField);

    const actions = node("div", "commands-form-actions");
    const saveBtn = node("button", "commands-btn is-primary", tr("บันทึก", "Save"));
    saveBtn.type = "submit";
    actions.appendChild(saveBtn);
    const status = node("span", "commands-status muted tiny");
    status.id = "cmd-edit-status";
    actions.appendChild(status);
    form.appendChild(actions);

    root.appendChild(form);
  }

  async function saveEditor() {
    const name = sanitizeName(document.getElementById("cmd-edit-name").value);
    const description = document.getElementById("cmd-edit-desc").value.trim();
    const aliasesRaw = document.getElementById("cmd-edit-aliases").value;
    const prompt_template = document.getElementById("cmd-edit-template").value.trim();
    const status = document.getElementById("cmd-edit-status");

    if (!name) {
      status.textContent = tr("กรุณากรอกชื่อคำสั่ง", "Enter a command name");
      return;
    }
    if (!prompt_template) {
      status.textContent = tr("กรุณากรอก template", "Enter a template");
      return;
    }

    const aliases = aliasesRaw
      .split(",")
      .map(function (a) {
        return a.trim().toLowerCase();
      })
      .filter(function (a) {
        return a.length > 0;
      });

    status.textContent = tr("กำลังบันทึก...", "Saving...");

    try {
      const data = await apiJson("/api/commands/custom", {
        method: "POST",
        body: JSON.stringify({
          name: name,
          description: description,
          prompt_template: prompt_template,
          aliases: aliases,
        }),
      });
      state.message = { text: tr("บันทึกแล้ว", "Saved"), kind: "ok" };
      dispatchCommandsUpdated();
      renderList();
      load(true);
    } catch (error) {
      status.textContent = error.message;
    }
  }

  async function deleteCommand(name) {
    if (!confirm(tr("ลบคำสั่ง '" + name + "'?", "Delete command '" + name + "'?"))) {
      return;
    }
    try {
      await apiJson("/api/commands/custom/" + encodeURIComponent(name), {
        method: "DELETE",
      });
      state.message = { text: tr("ลบแล้ว", "Deleted"), kind: "ok" };
      dispatchCommandsUpdated();
      load(true);
    } catch (error) {
      state.message = { text: error.message, kind: "error" };
    }
    renderList();
  }

  // ---------------------------------------------------------- import preview
  function showImportPreview(filename, content) {
    const root = mountPanel();
    if (!root) return;
    state.view = "import";
    root.replaceChildren();

    const modal = node("div", "import-modal");
    modal.appendChild(
      node("h3", "import-modal-title", tr("นำเข้าไฟล์", "Import File"))
    );

    const preview = node("div", "import-preview");
    preview.appendChild(node("p", "muted", filename));
    preview.appendChild(node("textarea", "import-preview-area", content.slice(0, 2000)));
    modal.appendChild(preview);

    const typeField = node("div", "import-field");
    typeField.appendChild(node("label", "import-label", tr("ประเภท", "Type")));
    const typeSelect = node("select", "import-select");
    typeSelect.id = "import-type";
    typeSelect.innerHTML =
      '<option value="">' +
      tr("ตรวจอัตโนมัติ", "Auto-detect") +
      '</option><option value="skill">' +
      tr("Skill", "Skill") +
      '</option><option value="command">' +
      tr("คำสั่ง", "Command") +
      "</option>";
    typeField.appendChild(typeSelect);
    modal.appendChild(typeField);

    const status = node("p", "import-status muted", "");
    status.id = "import-status";
    modal.appendChild(status);

    const actions = node("div", "import-actions");
    actions.appendChild(
      makeButton(tr("นำเข้า", "Import"), "is-primary", function () {
        doImport(filename, content, typeSelect.value);
      })
    );
    actions.appendChild(
      makeButton(tr("ยกเลิก", "Cancel"), "", function () {
        renderList();
      })
    );
    modal.appendChild(actions);

    root.appendChild(modal);
  }

  async function doImport(filename, content, forceType) {
    const status = document.getElementById("import-status");
    status.textContent = tr("กำลังนำเข้า...", "Importing...");

    try {
      const data = await apiJson("/api/skills-commands/import", {
        method: "POST",
        body: JSON.stringify({
          filename: filename,
          content: content,
          force_type: forceType || null,
        }),
      });
      state.message = {
        text:
          tr("นำเข้าแล้ว", "Imported") +
          ": " +
          (data.name || data.id || filename),
        kind: "ok",
      };
      dispatchCommandsUpdated();
      load(true);
      renderList();
    } catch (error) {
      status.textContent = error.message;
    }
  }

  // ------------------------------------------------------------------- load
  async function load(force) {
    const root = mountPanel();
    if (!root) return;
    if (state.view === "editor" && !force) return;
    if (state.view === "import" && !force) return;
    const seq = ++state.loadSeq;
    if (state.view === "list") {
      root.replaceChildren(
        node("p", "commands-caption", tr("กำลังโหลด...", "Loading..."))
      );
    }
    try {
      const data = await apiJson("/api/commands/custom");
      if (seq !== state.loadSeq) return;
      state.commands = Array.isArray(data.commands) ? data.commands : [];
      if (state.view === "list" || force) {
        renderList();
      }
    } catch (error) {
      if (seq !== state.loadSeq) return;
      state.message = { text: error.message, kind: "error" };
      renderList();
    }
  }

  document.addEventListener("par:langchange", function () {
    if (state.mounted && state.view === "list") {
      renderList();
    }
  });

  window.PARCommands = {
    load: function () {
      load(true);
    },
  };
})();
