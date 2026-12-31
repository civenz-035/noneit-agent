/* Monaco selection -> chat context bridge.
 * Classic script loaded after editor.js and before files.js. Registers the
 * "Attach selection to chat" editor action (context menu + Alt+L /
 * Ctrl+Shift+L), updates the toolbar button to "Attach L<start>-<end>", and
 * pushes removable snippet chips into the composer.
 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const t = (text, vars) => (window.PARI18n ? window.PARI18n.t(text, vars) : text);
  const ACTION_ID = "noneit.attachSelectionToChat";

  let active = null;

  function rangeText(range) {
    if (!range) return "";
    return range.endLine > range.startLine
      ? `${range.startLine}-${range.endLine}`
      : `${range.startLine}`;
  }

  function lineMaxColumn(model, line) {
    try {
      if (typeof model.getLineMaxColumn === "function") return model.getLineMaxColumn(line);
      if (typeof model.getLineLength === "function") return model.getLineLength(line) + 1;
    } catch {
      /* fall through */
    }
    return 1;
  }

  function linesFallbackText(model, startLine, startColumn, endLine, endColumn) {
    try {
      const lines = typeof model.getLinesContent === "function" ? model.getLinesContent() : null;
      if (!Array.isArray(lines)) return "";
      const picked = lines.slice(startLine - 1, endLine);
      if (!picked.length) return "";
      picked[0] = String(picked[0]).slice(startColumn - 1);
      const last = picked.length - 1;
      picked[last] = String(picked[last]).slice(0, Math.max(0, endColumn - 1));
      return picked.join("\n");
    } catch {
      return "";
    }
  }

  function computeRange(editor, monaco) {
    if (!editor || typeof editor.getSelection !== "function") return null;
    const sel = editor.getSelection();
    if (!sel) return null;
    const empty = typeof sel.isEmpty === "function" ? sel.isEmpty() : sel.isEmpty;
    if (empty) return null;
    const model = typeof editor.getModel === "function" ? editor.getModel() : null;
    if (!model) return null;

    let startLine = Number(sel.startLineNumber) || 1;
    let startColumn = Number(sel.startColumn) || 1;
    let endLine = Number(sel.endLineNumber) || startLine;
    let endColumn = Number(sel.endColumn) || startColumn;
    if (endLine < startLine || (endLine === startLine && endColumn <= startColumn)) return null;

    // Selecting through column 1 of the next line should not include that line.
    if (endLine > startLine && endColumn === 1) {
      endLine -= 1;
      endColumn = lineMaxColumn(model, endLine);
    }
    if (endLine === startLine && endColumn <= startColumn) return null;

    let text = "";
    try {
      if (typeof model.getValueInRange === "function") {
        if (monaco && monaco.Range) {
          text = model.getValueInRange(new monaco.Range(startLine, startColumn, endLine, endColumn));
        } else {
          text = model.getValueInRange({
            startLineNumber: startLine,
            startColumn,
            endLineNumber: endLine,
            endColumn,
          });
        }
      }
    } catch {
      text = "";
    }
    if (!text) text = linesFallbackText(model, startLine, startColumn, endLine, endColumn);
    if (!text) return null;

    let language = "plaintext";
    try {
      if (typeof model.getLanguageId === "function") language = model.getLanguageId();
      else if (typeof model.getLanguageIdAtPosition === "function") {
        language = model.getLanguageIdAtPosition(startLine, startColumn);
      }
    } catch {
      /* keep plaintext */
    }
    return { startLine, endLine, language, text };
  }

  function updateButton(range) {
    const btns = ["#files-attach", "#files-insert-chat"]
      .map((sel) => $(sel))
      .filter(Boolean);
    for (const btn of btns) {
      if (range) {
        btn.textContent = t("แนบ L{range}", { range: rangeText(range) });
        btn.classList.add("is-selection");
        btn.dataset.range = rangeText(range);
        delete btn.dataset.i18n;
        const label = t("แนบส่วนที่เลือกเข้าแชท");
        btn.title = label;
        btn.setAttribute("aria-label", label);
        continue;
      }
      btn.classList.remove("is-selection");
      delete btn.dataset.range;
      btn.dataset.i18n = "แนบเป็น context";
      btn.textContent = t("แนบเป็น context");
      const title = t("แนบไฟล์นี้เป็น context");
      btn.title = title;
      btn.setAttribute("aria-label", title);
    }
  }

  function currentRange() {
    if (!active) return null;
    if (active.editor) return computeRange(active.editor, active.monaco);
    if (active.controller && typeof active.controller.getSelectionRange === "function") {
      return active.controller.getSelectionRange();
    }
    return null;
  }

  function attachCurrent() {
    if (!active) return false;
    const range = currentRange();
    if (!range) return false;
    const path = active.getPath
      ? active.getPath()
      : active.controller && typeof active.controller.getPath === "function"
        ? active.controller.getPath()
        : "";
    if (!path) return false;
    const payload = {
      path,
      language: range.language,
      startLine: range.startLine,
      endLine: range.endLine,
      text: range.text,
    };
    const fn =
      (window.PARComposer && window.PARComposer.attachSnippet) ||
      (window.PARComposerSnippets && window.PARComposerSnippets.attach);
    if (typeof fn === "function") fn(payload);
    return true;
  }

  function cleanup() {
    if (!active) return;
    for (const disposable of active.disposables) {
      try {
        if (typeof disposable === "function") disposable();
        else if (disposable && typeof disposable.dispose === "function") disposable.dispose();
      } catch {
        /* ignore teardown noise */
      }
    }
    active = null;
    updateButton(null);
  }

  function attach(controller) {
    if (!controller || typeof controller.onReady !== "function") return;
    if (active && active.controller === controller) return;
    cleanup();
    const record = {
      controller,
      editor: null,
      monaco: null,
      getPath: () => (typeof controller.getPath === "function" ? controller.getPath() : ""),
      disposables: [],
    };
    active = record;
    if (typeof controller.onSelectionChange === "function") {
      const offSel = controller.onSelectionChange((range) => {
        if (active !== record || record.editor) return;
        updateButton(range);
      });
      if (typeof offSel === "function") record.disposables.push(offSel);
    }
    const offReady = controller.onReady(({ editor, monaco, getPath }) => {
      if (active !== record) return;
      record.editor = editor;
      record.monaco = monaco;
      record.getPath = getPath;
      const keybindings = [];
      // Alt+L and Ctrl+Shift+L (Ctrl+Cmd+L on macOS)
      if (monaco && monaco.KeyMod && monaco.KeyCode && monaco.KeyCode.KeyL !== undefined) {
        if (monaco.KeyMod.Alt !== undefined) {
          keybindings.push(monaco.KeyMod.Alt | monaco.KeyCode.KeyL);
        }
        if (monaco.KeyMod.CtrlCmd !== undefined && monaco.KeyMod.Shift !== undefined) {
          keybindings.push(monaco.KeyMod.CtrlCmd | monaco.KeyMod.Shift | monaco.KeyCode.KeyL);
        }
      }
      if (typeof editor.addAction === "function") {
        const action = editor.addAction({
          id: ACTION_ID,
          label: t("แนบส่วนที่เลือกเข้าแชท"),
          precondition: "editorHasSelection",
          contextMenuGroupId: "navigation",
          contextMenuOrder: 1.1,
          keybindings,
          run: () => {
            attachCurrent();
          },
        });
        if (action) record.disposables.push(action);
      }
      if (typeof editor.onDidChangeCursorSelection === "function") {
        const sub = editor.onDidChangeCursorSelection(() => {
          if (active !== record) return;
          updateButton(computeRange(editor, monaco));
        });
        if (sub) record.disposables.push(sub);
      }
    });
    if (typeof offReady === "function") record.disposables.push(offReady);
    if (record.editor || controller.getEditor?.()) {
      record.editor = record.editor || controller.getEditor();
      if (record.editor) {
        record.monaco = window.monaco || record.monaco;
        updateButton(computeRange(record.editor, record.monaco));
      }
    }
  }

  function detach(controller) {
    if (!controller || (active && active.controller === controller)) cleanup();
  }

  document.addEventListener("par:langchange", () => {
    if (active) updateButton(currentRange());
  });

  window.PAREditorSelectionContext = {
    ACTION_ID,
    attach,
    detach,
    attachCurrent,
    sendActiveSelectionToChat: attachCurrent,
    currentRange,
    computeRange,
    rangeText,
  };
})();
