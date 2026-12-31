/* Code editor for the Open file viewer (No-CDN, offline + Electron CSP safe).
 * Classic script (no build step) loaded before files.js. Mounts a local
 * syntax-highlighted editor with synchronized line-number gutter, Tab/Shift+Tab
 * indentation, and Selection-to-Chat hooks immediately with zero network fetches.
 * Optionally upgrades only if window.monaco.editor is already pre-bundled locally.
 */
(() => {
  "use strict";

  const LANGS = [
    [/\.py$/i, "python"], [/\.(m?js|cjs|jsx)$/i, "javascript"],
    [/\.(ts|tsx)$/i, "typescript"], [/\.json$/i, "json"], [/\.md$/i, "markdown"],
    [/\.(css|scss|less)$/i, "css"], [/\.html?$/i, "html"], [/\.(sh|bash|zsh)$/i, "shell"],
    [/\.ya?ml$/i, "yaml"], [/\.sql$/i, "sql"], [/\.go$/i, "go"], [/\.rs$/i, "rust"],
    [/\.java$/i, "java"], [/\.(c|h)$/i, "c"], [/\.(cpp|cc|hpp)$/i, "cpp"],
    [/\.(cs)$/i, "csharp"], [/\.php$/i, "php"], [/\.rb$/i, "ruby"],
    [/\.xml$/i, "xml"], [/\.(ini|cfg|toml)$/i, "ini"], [/\.ps1$/i, "powershell"],
    [/\.(dockerfile)$/i, "dockerfile"], [/\.txt$/i, "plaintext"],
  ];

  function languageFor(path) {
    const name = String(path || "").split("/").pop() || "";
    if (/^dockerfile$/i.test(name)) return "dockerfile";
    for (const [re, id] of LANGS) {
      if (re.test(name)) return id;
    }
    return "plaintext";
  }

  function languageLabel(id) {
    const labels = {
      python: "Python", javascript: "JavaScript", typescript: "TypeScript",
      json: "JSON", markdown: "Markdown", css: "CSS", html: "HTML",
      shell: "Shell", yaml: "YAML", sql: "SQL", go: "Go", rust: "Rust",
      java: "Java", c: "C", cpp: "C++", csharp: "C#", php: "PHP", ruby: "Ruby",
      xml: "XML", ini: "INI/TOML", powershell: "PowerShell",
      dockerfile: "Dockerfile", plaintext: "Text",
    };
    return labels[id] || id;
  }

  function currentTheme() {
    return document.documentElement.dataset.theme === "light" ? "vs" : "vs-dark";
  }

  function countLines(text) {
    if (!text) return 1;
    let count = 1;
    for (let i = 0; i < text.length; i += 1) {
      if (text.charCodeAt(i) === 10) count += 1;
    }
    return count;
  }

  function computeIndentEdit(value, start, end, shift) {
    const text = String(value || "");
    const lineStart = text.lastIndexOf("\n", Math.max(0, start - 1)) + 1;
    const isMultiLine = text.slice(start, end).includes("\n");

    if (!shift && start === end) {
      return {
        value: `${text.slice(0, start)}  ${text.slice(end)}`,
        selectionStart: start + 2,
        selectionEnd: start + 2,
      };
    }

    if (!shift && !isMultiLine) {
      return {
        value: `${text.slice(0, start)}  ${text.slice(end)}`,
        selectionStart: start + 2,
        selectionEnd: start + 2,
      };
    }

    const blockEndRaw = end > start && text[end - 1] === "\n" ? end - 1 : end;
    const nextNewline = text.indexOf("\n", blockEndRaw);
    const blockEnd = nextNewline === -1 ? text.length : nextNewline;
    const block = text.slice(lineStart, blockEnd);
    const lines = block.split("\n");

    let nextStart = start;
    let nextEnd = end;
    let offset = lineStart;

    const updated = lines.map((line, idx) => {
      const lineBegin = offset;
      offset += line.length + 1;
      if (!shift) {
        if (idx === 0) nextStart += 2;
        nextEnd += 2;
        return `  ${line}`;
      }
      const match = line.match(/^( {1,2}|\t)/);
      if (!match) return line;
      const removed = match[1].length;
      if (idx === 0) {
        nextStart = Math.max(lineBegin, nextStart - removed);
      }
      nextEnd = Math.max(nextStart, nextEnd - removed);
      return line.slice(removed);
    });

    return {
      value: `${text.slice(0, lineStart)}${updated.join("\n")}${text.slice(blockEnd)}`,
      selectionStart: nextStart,
      selectionEnd: nextEnd,
    };
  }

  function computeTextareaSelection(value, selectionStart, selectionEnd, path) {
    const text = String(value || "");
    const start = Number(selectionStart) || 0;
    const end = Number(selectionEnd) || 0;
    if (end <= start) return null;
    const selectedText = text.slice(start, end);
    if (!selectedText) return null;

    const beforeStart = text.slice(0, start);
    const startLine = countLines(beforeStart);
    const endsAtLineStart = selectedText.endsWith("\n");
    const effective = endsAtLineStart ? selectedText.slice(0, -1) : selectedText;
    if (!effective) return null;

    const endLine = startLine + countLines(effective) - 1;
    return {
      startLine,
      endLine: Math.max(startLine, endLine),
      language: languageFor(path),
      text: effective,
    };
  }

  // ------------------------------------------------------------ controller

  function create(options) {
    const container = options.container;
    const state = {
      path: options.path || "",
      value: options.value || "",
      readOnly: Boolean(options.readOnly),
      onChange: options.onChange || (() => {}),
      onSave: options.onSave || (() => {}),
      monaco: null,
      editor: null,
      disposed: false,
      suppress: false,
      readyCallbacks: [],
      selectionCallbacks: [],
    };

    container.replaceChildren();
    container.classList.add("files-editor");

    const wrap = document.createElement("div");
    wrap.className = "files-editor-wrap";

    const gutter = document.createElement("div");
    gutter.className = "files-editor-gutter";
    gutter.setAttribute("aria-hidden", "true");

    const codePane = document.createElement("div");
    codePane.className = "files-editor-code-pane";

    const highlightPre = document.createElement("pre");
    highlightPre.className = "files-editor-highlight";
    highlightPre.setAttribute("aria-hidden", "true");
    const highlightCode = document.createElement("code");
    highlightPre.appendChild(highlightCode);

    const textarea = document.createElement("textarea");
    textarea.className = "files-editor-fallback";
    textarea.spellcheck = false;
    textarea.autocapitalize = "off";
    textarea.autocomplete = "off";
    textarea.setAttribute("wrap", "off");
    textarea.setAttribute("aria-label", state.path || "file editor");
    textarea.value = state.value;
    textarea.readOnly = state.readOnly;

    codePane.append(highlightPre, textarea);
    wrap.append(gutter, codePane);
    container.appendChild(wrap);

    const monacoHost = document.createElement("div");
    monacoHost.className = "files-editor-monaco";
    monacoHost.hidden = true;
    container.appendChild(monacoHost);

    let lastLineCount = 0;

    const syncGutter = () => {
      const lines = countLines(textarea.value);
      if (lines !== lastLineCount) {
        lastLineCount = lines;
        const nums = new Array(lines);
        for (let i = 0; i < lines; i += 1) nums[i] = String(i + 1);
        gutter.textContent = nums.join("\n");
      }
      gutter.scrollTop = textarea.scrollTop;
    };

    const syncHighlight = () => {
      if (state.editor) return;
      const hl = window.PAREditorHighlight;
      if (hl && hl.highlight) {
        highlightCode.innerHTML = hl.highlight(textarea.value, languageFor(state.path));
      } else {
        highlightCode.textContent = textarea.value;
      }
      highlightPre.scrollTop = textarea.scrollTop;
      highlightPre.scrollLeft = textarea.scrollLeft;
      syncGutter();
    };

    const emitSelection = () => {
      if (state.editor) return;
      const range = computeTextareaSelection(
        textarea.value,
        textarea.selectionStart,
        textarea.selectionEnd,
        state.path
      );
      for (const cb of state.selectionCallbacks) {
        try {
          cb(range);
        } catch (error) {
          console.error("[editor] selection callback failed", error);
        }
      }
    };

    const emitChange = () => {
      if (state.suppress) return;
      state.value = textarea.value;
      syncHighlight();
      state.onChange(state.value);
      emitSelection();
    };

    syncHighlight();

    textarea.addEventListener("input", emitChange);
    textarea.addEventListener("select", emitSelection);
    textarea.addEventListener("keyup", emitSelection);
    textarea.addEventListener("mouseup", emitSelection);
    textarea.addEventListener("scroll", () => {
      highlightPre.scrollTop = textarea.scrollTop;
      highlightPre.scrollLeft = textarea.scrollLeft;
      gutter.scrollTop = textarea.scrollTop;
    });
    textarea.addEventListener("keydown", (event) => {
      const key = event.key.toLowerCase();
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && key === "s") {
        event.preventDefault();
        state.onSave();
        return;
      }
      if (
        (event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && key === "l") ||
        ((event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && key === "l")
      ) {
        if (window.PAREditorSelectionContext?.attachCurrent?.()) {
          event.preventDefault();
        }
        return;
      }
      if (event.key === "Tab" && !event.ctrlKey && !event.metaKey && !event.altKey) {
        if (state.readOnly) return;
        event.preventDefault();
        const edit = computeIndentEdit(
          textarea.value,
          textarea.selectionStart,
          textarea.selectionEnd,
          event.shiftKey
        );
        textarea.value = edit.value;
        textarea.selectionStart = edit.selectionStart;
        textarea.selectionEnd = edit.selectionEnd;
        emitChange();
      }
    });

    const resizeObserver =
      typeof ResizeObserver === "function"
        ? new ResizeObserver(() => {
            if (state.editor) state.editor.layout();
          })
        : null;
    if (resizeObserver) resizeObserver.observe(container);

    const themeObserver =
      typeof MutationObserver === "function"
        ? new MutationObserver(() => {
            if (state.monaco && state.editor) {
              state.monaco.editor.setTheme(currentTheme());
            }
          })
        : null;
    if (themeObserver) {
      themeObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"],
      });
    }

    const upgrade = (monaco) => {
      if (state.disposed || state.editor) return;
      const editor = monaco.editor.create(monacoHost, {
        value: textarea.value,
        language: languageFor(state.path),
        theme: currentTheme(),
        readOnly: state.readOnly,
        automaticLayout: false,
        fontSize: 12.5,
        lineHeight: 20,
        tabSize: 2,
        minimap: { enabled: false },
        scrollBeyondLastLine: false,
        wordWrap: "off",
        renderWhitespace: "selection",
      });
      editor.onDidChangeModelContent(() => {
        if (state.suppress) return;
        state.value = editor.getValue();
        textarea.value = state.value;
        state.onChange(state.value);
      });
      editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
        state.onSave();
      });
      state.monaco = monaco;
      state.editor = editor;
      monacoHost.hidden = false;
      wrap.hidden = true;
      textarea.hidden = true;
      window.requestAnimationFrame(() => editor.layout());
      const ready = state.readyCallbacks.splice(0);
      for (const callback of ready) {
        try {
          callback({ editor, monaco, getPath: () => state.path });
        } catch (error) {
          console.error("[editor] ready callback failed", error);
        }
      }
    };

    // Only use Monaco if pre-bundled locally (no external CDN fetch, Electron CSP safe).
    if (window.monaco && window.monaco.editor) {
      upgrade(window.monaco);
    }

    const controller = {
      getValue() {
        return state.editor ? state.editor.getValue() : textarea.value;
      },
      setValue(value, { silent = false } = {}) {
        const next = value == null ? "" : String(value);
        state.value = next;
        if (silent) state.suppress = true;
        textarea.value = next;
        syncHighlight();
        if (state.editor) state.editor.setValue(next);
        if (silent) state.suppress = false;
      },
      setPath(path) {
        state.path = path || "";
        textarea.setAttribute("aria-label", state.path || "file editor");
        syncHighlight();
        if (state.monaco && state.editor) {
          const model = state.editor.getModel();
          if (model) state.monaco.editor.setModelLanguage(model, languageFor(state.path));
        }
      },
      getPath() {
        return state.path;
      },
      setReadOnly(readOnly) {
        state.readOnly = Boolean(readOnly);
        textarea.readOnly = state.readOnly;
        if (state.editor) state.editor.updateOptions({ readOnly: state.readOnly });
      },
      focus() {
        if (state.editor) state.editor.focus();
        else textarea.focus();
      },
      layout() {
        if (state.editor) state.editor.layout();
        else syncGutter();
      },
      isLocal() {
        return !state.editor;
      },
      getEditor() {
        return state.editor;
      },
      getSelectionRange() {
        if (state.editor) return null;
        return computeTextareaSelection(
          textarea.value,
          textarea.selectionStart,
          textarea.selectionEnd,
          state.path
        );
      },
      onSelectionChange(callback) {
        if (typeof callback !== "function") return () => {};
        state.selectionCallbacks.push(callback);
        return () => {
          const idx = state.selectionCallbacks.indexOf(callback);
          if (idx !== -1) state.selectionCallbacks.splice(idx, 1);
        };
      },
      onReady(callback) {
        if (typeof callback !== "function") return () => {};
        if (state.editor) {
          callback({ editor: state.editor, monaco: state.monaco, getPath: () => state.path });
          return () => {};
        }
        state.readyCallbacks.push(callback);
        return () => {
          const index = state.readyCallbacks.indexOf(callback);
          if (index !== -1) state.readyCallbacks.splice(index, 1);
        };
      },
      dispose() {
        if (state.disposed) return;
        state.disposed = true;
        state.readyCallbacks = [];
        state.selectionCallbacks = [];
        if (resizeObserver) resizeObserver.disconnect();
        if (themeObserver) themeObserver.disconnect();
        if (state.editor) {
          state.editor.dispose();
          state.editor = null;
        }
        container.replaceChildren();
      },
    };
    return controller;
  }

  window.PAREditor = {
    create,
    languageFor,
    languageLabel,
    computeIndentEdit,
    computeTextareaSelection,
  };
})();
