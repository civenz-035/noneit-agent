/* Code editor for the Open file viewer.
 * Classic script (no build step) loaded before files.js. Renders a styled
 * textarea immediately, then upgrades it to Monaco from a CDN when the loader
 * is reachable. If the CDN is blocked the textarea stays and editing still
 * works. Exposes window.PAREditor.create({ container, path, value, ... }).
 */
(() => {
  const MONACO_BASE = "https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min";
  const MONACO_TIMEOUT_MS = 10000;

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

  // ------------------------------------------------------------ monaco loader

  let monacoPromise = null;

  function loadMonaco() {
    if (window.monaco && window.monaco.editor) return Promise.resolve(window.monaco);
    if (monacoPromise) return monacoPromise;
    monacoPromise = new Promise((resolve, reject) => {
      const base = MONACO_BASE;
      window.MonacoEnvironment = {
        getWorkerUrl() {
          const code =
            `self.MonacoEnvironment = { baseUrl: ${JSON.stringify(base + "/")} };` +
            `importScripts(${JSON.stringify(base + "/vs/base/worker/workerMain.js")});`;
          return URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
        },
      };
      let settled = false;
      const fail = () => {
        if (settled) return;
        settled = true;
        monacoPromise = null;
        reject(new Error("monaco unavailable"));
      };
      const timer = window.setTimeout(fail, MONACO_TIMEOUT_MS);
      const start = () => {
        try {
          window.require.config({ paths: { vs: `${base}/vs` } });
          window.require(
            ["vs/editor/editor.main"],
            () => {
              if (settled) return;
              settled = true;
              window.clearTimeout(timer);
              resolve(window.monaco);
            },
            fail
          );
        } catch {
          window.clearTimeout(timer);
          fail();
        }
      };
      if (window.require && window.require.config) {
        start();
        return;
      }
      const script = document.createElement("script");
      script.src = `${base}/vs/loader.js`;
      script.async = true;
      script.onload = start;
      script.onerror = () => {
        window.clearTimeout(timer);
        fail();
      };
      document.head.appendChild(script);
    });
    return monacoPromise;
  }

  function currentTheme() {
    return document.documentElement.dataset.theme === "light" ? "vs" : "vs-dark";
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
    };

    container.replaceChildren();
    container.classList.add("files-editor");
    const wrap = document.createElement("div");
    wrap.className = "files-editor-wrap";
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
    wrap.appendChild(highlightPre);
    wrap.appendChild(textarea);
    container.appendChild(wrap);
    const monacoHost = document.createElement("div");
    monacoHost.className = "files-editor-monaco";
    monacoHost.hidden = true;
    container.appendChild(monacoHost);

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
    };

    syncHighlight();

    const emitChange = () => {
      if (state.suppress) return;
      state.value = textarea.value;
      syncHighlight();
      state.onChange(state.value);
    };

    textarea.addEventListener("input", emitChange);
    textarea.addEventListener("scroll", () => {
      highlightPre.scrollTop = textarea.scrollTop;
      highlightPre.scrollLeft = textarea.scrollLeft;
    });
    textarea.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        state.onSave();
        return;
      }
      if (event.key === "Tab" && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        const start = textarea.selectionStart;
        const end = textarea.selectionEnd;
        textarea.value = `${textarea.value.slice(0, start)}  ${textarea.value.slice(end)}`;
        textarea.selectionStart = textarea.selectionEnd = start + 2;
        emitChange();
      }
    });

    const resizeObserver = new ResizeObserver(() => {
      if (state.editor) state.editor.layout();
    });
    resizeObserver.observe(container);

    const themeObserver = new MutationObserver(() => {
      if (state.monaco && state.editor) {
        state.monaco.editor.setTheme(currentTheme());
      }
    });
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });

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

    // Under Electron CSP external jsDelivr scripts are blocked; keep the local
    // syntax-highlighted editor cleanly without emitting CSP console errors.
    const isElectron = /\bElectron\b/i.test(navigator.userAgent || "");
    if (!isElectron) {
      loadMonaco().then(upgrade).catch(() => {
        /* CDN blocked: keep the local highlighted textarea editor. */
      });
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
      },
      getEditor() {
        return state.editor;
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
        resizeObserver.disconnect();
        themeObserver.disconnect();
        if (state.editor) {
          state.editor.dispose();
          state.editor = null;
        }
        container.replaceChildren();
      },
    };
    return controller;
  }

  window.PAREditor = { create, languageFor, languageLabel };
})();
