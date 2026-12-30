/* Lightweight local syntax highlighter for the Open file editor.
 * Classic script (no build step, no CDN, works offline and under Electron CSP).
 * Exposes window.PAREditorHighlight.highlight(code, languageId).
 */
(() => {
  "use strict";

  const KEYWORDS = {
    python: new Set([
      "and", "as", "assert", "async", "await", "break", "class", "continue",
      "def", "del", "elif", "else", "except", "False", "finally", "for", "from",
      "global", "if", "import", "in", "is", "lambda", "None", "nonlocal", "not",
      "or", "pass", "raise", "return", "True", "try", "while", "with", "yield",
    ]),
    javascript: new Set([
      "async", "await", "break", "case", "catch", "class", "const", "continue",
      "default", "delete", "do", "else", "export", "extends", "false", "finally",
      "for", "from", "function", "if", "import", "in", "instanceof", "let", "new",
      "null", "of", "return", "static", "super", "switch", "this", "throw", "true",
      "try", "typeof", "undefined", "var", "void", "while", "yield",
    ]),
    shell: new Set([
      "case", "do", "done", "elif", "else", "esac", "export", "fi", "for",
      "function", "if", "in", "local", "readonly", "return", "select", "shift",
      "then", "unset", "until", "while", "true", "false",
    ]),
    powershell: new Set([
      "begin", "break", "catch", "class", "continue", "do", "else", "elseif",
      "end", "exit", "finally", "for", "foreach", "function", "if", "in", "param",
      "process", "return", "switch", "throw", "trap", "try", "while", "$true", "$false", "$null",
    ]),
    sql: new Set([
      "select", "from", "where", "insert", "into", "values", "update", "set",
      "delete", "create", "table", "alter", "drop", "index", "join", "inner",
      "left", "right", "on", "group", "by", "order", "asc", "desc", "limit",
      "offset", "and", "or", "not", "null", "is", "as", "distinct", "having",
      "union", "all", "primary", "key", "foreign", "references", "default", "true", "false",
    ]),
    go: new Set([
      "break", "case", "chan", "const", "continue", "default", "defer", "else",
      "fallthrough", "for", "func", "go", "goto", "if", "import", "interface",
      "map", "package", "range", "return", "select", "struct", "switch", "type",
      "var", "true", "false", "nil",
    ]),
    rust: new Set([
      "as", "async", "await", "break", "const", "continue", "crate", "dyn", "else",
      "enum", "extern", "false", "fn", "for", "if", "impl", "in", "let", "loop",
      "match", "mod", "move", "mut", "pub", "ref", "return", "self", "Self",
      "static", "struct", "super", "trait", "true", "type", "unsafe", "use", "where", "while",
    ]),
    c_like: new Set([
      "auto", "bool", "break", "case", "catch", "char", "class", "const", "continue",
      "default", "do", "double", "else", "enum", "extends", "extern", "false", "final",
      "float", "for", "if", "implements", "import", "int", "interface", "long", "namespace",
      "new", "null", "nullptr", "package", "private", "protected", "public", "return",
      "short", "signed", "sizeof", "static", "struct", "super", "switch", "template",
      "this", "throw", "true", "try", "typedef", "typename", "unsigned", "using",
      "virtual", "void", "volatile", "while", "var", "string", "override", "async", "await",
    ]),
    ruby: new Set([
      "alias", "and", "begin", "break", "case", "class", "def", "defined?", "do",
      "else", "elsif", "end", "ensure", "false", "for", "if", "in", "module",
      "next", "nil", "not", "or", "redo", "rescue", "retry", "return", "self",
      "super", "then", "true", "undef", "unless", "until", "when", "while", "yield",
    ]),
    php: new Set([
      "abstract", "and", "array", "as", "break", "case", "catch", "class", "const",
      "continue", "declare", "default", "do", "echo", "else", "elseif", "empty",
      "extends", "false", "final", "finally", "fn", "for", "foreach", "function",
      "global", "if", "implements", "include", "instanceof", "interface", "match",
      "namespace", "new", "null", "or", "private", "protected", "public", "readonly",
      "require", "return", "static", "switch", "throw", "trait", "true", "try", "use", "var", "while",
    ]),
    dockerfile: new Set([
      "FROM", "RUN", "CMD", "LABEL", "EXPOSE", "ENV", "ADD", "COPY", "ENTRYPOINT",
      "VOLUME", "USER", "WORKDIR", "ARG", "ONBUILD", "STOPSIGNAL", "HEALTHCHECK", "SHELL", "AS",
    ]),
  };
  KEYWORDS.typescript = new Set([
    ...KEYWORDS.javascript, "type", "interface", "implements", "declare",
    "enum", "namespace", "readonly", "private", "protected", "public", "as",
    "is", "keyof", "never", "unknown", "any", "string", "number", "boolean",
  ]);
  KEYWORDS.java = KEYWORDS.c_like;
  KEYWORDS.c = KEYWORDS.c_like;
  KEYWORDS.cpp = KEYWORDS.c_like;
  KEYWORDS.csharp = KEYWORDS.c_like;

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function span(cls, raw) {
    return `<span class="tok-${cls}">${escapeHtml(raw)}</span>`;
  }

  function buildRegex(lang) {
    if (lang === "html" || lang === "xml") {
      return /(<!--[\s\S]*?-->)|(<\/?[A-Za-z][\w:-]*)|([A-Za-z_:][\w:.-]*(?=\s*=))|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(\/?>)/g;
    }
    if (lang === "css") {
      return /(\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(#[0-9a-fA-F]{3,8}\b)|(\b\d+(?:\.\d+)?(?:px|rem|em|vh|vw|dvh|%|ms|s|deg|fr)?\b)|(@[a-z-]+)|([a-z-]+(?=\s*:))/gi;
    }
    if (lang === "json") {
      return /("(?:\\.|[^"\\])*"(?=\s*:))|("(?:\\.|[^"\\])*")|(\b(?:true|false|null)\b)|(-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g;
    }
    if (lang === "yaml" || lang === "ini") {
      return /(#.*$|;.*$)|(\[[^\]\n]+\])|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(^[\t ]*[A-Za-z0-9_.-]+(?=\s*[:=]))|(\b(?:true|false|null|yes|no)\b)|(-?\b\d+(?:\.\d+)?\b)/gm;
    }
    if (lang === "markdown") {
      return /^(#{1,6}\s.*$)|(`{3}[\s\S]*?`{3}|`[^`\n]+`)|(\*\*[^*\n]+\*\*|__[^_\n]+__)|(\[[^\]\n]+\]\([^)\n]+\))/gm;
    }
    if (lang === "sql") {
      return /(--.*$|\/\*[\s\S]*?\*\/)|('(?:''|[^'])*')|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;
    }
    if (lang === "python" || lang === "shell" || lang === "powershell" || lang === "ruby" || lang === "dockerfile") {
      const comment = lang === "powershell" ? "(<# [\\s\\S]*? #>|#.*$)" : "(#.*$)";
      const str = lang === "python"
        ? "(?:[rRbBfFuU]{0,2})(?:\"\"\"[\\s\\S]*?\"\"\"|'''[\\s\\S]*?'''|\"(?:\\\\.|[^\"\\\\])*\"|'(?:\\\\.|[^'\\\\])*')"
        : "\"(?:\\\\.|[^\"\\\\])*\"|'(?:\\\\.|[^'\\\\])*'";
      const word = lang === "powershell" ? "\\$[A-Za-z_][A-Za-z0-9_]*|\\b[A-Za-z_][A-Za-z0-9_-]*\\b" : "\\b[A-Za-z_][A-Za-z0-9_]*\\??\\b";
      return new RegExp(`${comment}|(${str})|(\\b\\d+(?:\\.\\d+)?\\b)|(${word})`, "gm");
    }
    // JS/TS/Go/Rust/C/C++/C#/Java/PHP
    return /(\/\/.*$|\/\*[\s\S]*?\*\/)|(`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_$][A-Za-z0-9_$]*\b)/gm;
  }

  function highlight(code, lang) {
    const src = String(code ?? "");
    if (!src) return "";
    if (!lang || lang === "plaintext") return escapeHtml(src);

    const kw = KEYWORDS[lang];
    const re = buildRegex(lang);
    let out = "";
    let last = 0;

    for (const m of src.matchAll(re)) {
      const idx = m.index;
      if (idx > last) out += escapeHtml(src.slice(last, idx));
      const full = m[0];

      if (lang === "html" || lang === "xml") {
        if (m[1]) out += span("comment", full);
        else if (m[2] || m[5]) out += span("tag", full);
        else if (m[3]) out += span("attr", full);
        else if (m[4]) out += span("string", full);
        else out += escapeHtml(full);
      } else if (lang === "css") {
        if (m[1]) out += span("comment", full);
        else if (m[2]) out += span("string", full);
        else if (m[3] || m[4]) out += span("number", full);
        else if (m[5]) out += span("keyword", full);
        else if (m[6]) out += span("attr", full);
        else out += escapeHtml(full);
      } else if (lang === "json") {
        if (m[1]) out += span("key", full);
        else if (m[2]) out += span("string", full);
        else if (m[3]) out += span("keyword", full);
        else if (m[4]) out += span("number", full);
        else out += escapeHtml(full);
      } else if (lang === "yaml" || lang === "ini") {
        if (m[1]) out += span("comment", full);
        else if (m[2]) out += span("keyword", full);
        else if (m[3]) out += span("string", full);
        else if (m[4]) out += span("key", full);
        else if (m[5]) out += span("keyword", full);
        else if (m[6]) out += span("number", full);
        else out += escapeHtml(full);
      } else if (lang === "markdown") {
        if (m[1]) out += span("heading", full);
        else if (m[2]) out += span("string", full);
        else if (m[3]) out += span("keyword", full);
        else if (m[4]) out += span("attr", full);
        else out += escapeHtml(full);
      } else {
        if (m[1]) out += span("comment", full);
        else if (m[2]) out += span("string", full);
        else if (m[3]) out += span("number", full);
        else if (m[4]) {
          const word = m[4];
          const hit = kw && (lang === "sql" || lang === "powershell"
            ? kw.has(word.toLowerCase())
            : kw.has(word));
          if (hit) out += span("keyword", word);
          else if (lang === "powershell" && word.startsWith("$")) out += span("attr", word);
          else out += escapeHtml(word);
        } else {
          out += escapeHtml(full);
        }
      }
      last = idx + full.length;
    }
    if (last < src.length) out += escapeHtml(src.slice(last));
    // Keep trailing newline height matched with textarea.
    if (src.endsWith("\n")) out += " ";
    return out;
  }

  window.PAREditorHighlight = { highlight };
})();
