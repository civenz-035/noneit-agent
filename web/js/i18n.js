/* UI language: Thai (default) or English, stored in par_ui_prefs.lang.
 * Classic script loaded in <head> after locales/en.js, before theme.js, so
 * every later script and module can call window.PARI18n.t().
 *
 * Static markup is translated through data-i18n / data-i18n-placeholder /
 * data-i18n-title / data-i18n-aria-label attributes. Dynamic text (lists,
 * toasts, bubbles) calls t() at render time, so a language switch only needs
 * a re-render; modules listen for the par:langchange event for that.
 */
(() => {
  "use strict";

  const PREFS_KEY = "par_ui_prefs";
  const SUPPORTED = ["th", "en"];
  const root = document.documentElement;

  let current = "th";

  function readPrefs() {
    try {
      const raw = localStorage.getItem(PREFS_KEY);
      return raw ? JSON.parse(raw) || {} : {};
    } catch {
      return {};
    }
  }

  function writePref(key, value) {
    try {
      const prefs = readPrefs();
      prefs[key] = value;
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {
      // Private mode or full storage: the choice still applies this page view.
    }
  }

  function detect() {
    const stored = readPrefs().lang;
    if (SUPPORTED.indexOf(stored) !== -1) return stored;
    const nav = String(navigator.language || "th").toLowerCase();
    return nav.startsWith("th") ? "th" : "en";
  }

  function dictionary(lang) {
    if (lang !== "en") return null;
    const all = window.PAR_LOCALES || {};
    return all.en || null;
  }

  function interpolate(text, vars) {
    if (!vars) return text;
    return text.replace(/\{(\w+)\}/g, (match, key) =>
      Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : match
    );
  }

  // Source strings are Thai; a missing English entry falls back to Thai
  // instead of showing a raw key.
  function t(text, vars) {
    if (text === undefined || text === null) return "";
    const source = String(text);
    const dict = dictionary(current);
    const translated =
      dict && dict[source] !== undefined ? dict[source] : source;
    return interpolate(translated, vars);
  }

  function apply(node) {
    const scope = node || document;

    for (const item of scope.querySelectorAll("[data-i18n]")) {
      item.textContent = t(item.dataset.i18n);
    }
    for (const item of scope.querySelectorAll("[data-i18n-placeholder]")) {
      item.setAttribute("placeholder", t(item.dataset.i18nPlaceholder));
    }
    for (const item of scope.querySelectorAll("[data-i18n-title]")) {
      item.setAttribute("title", t(item.dataset.i18nTitle));
    }
    for (const item of scope.querySelectorAll("[data-i18n-aria-label]")) {
      item.setAttribute("aria-label", t(item.dataset.i18nAriaLabel));
    }

    for (const button of document.querySelectorAll(
      "#lang-select [data-lang], #topbar-lang-select [data-lang]"
    )) {
      const active = button.dataset.lang === current;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    }
  }

  function applyLang(lang) {
    current = SUPPORTED.indexOf(lang) !== -1 ? lang : "th";
    root.lang = current;
    apply(document);
    document.dispatchEvent(
      new CustomEvent("par:langchange", { detail: { lang: current } })
    );
    return current;
  }

  function set(lang) {
    const next = applyLang(lang);
    writePref("lang", next);
    return next;
  }

  function locale() {
    return current === "en" ? "en-GB" : "th-TH";
  }

  window.PARI18n = {
    get: () => current,
    set,
    t,
    apply,
    locale,
    dateLocale: locale,
    languages: SUPPORTED,
    isThai: () => current === "th",
  };

  current = detect();

  document.addEventListener("DOMContentLoaded", () => {
    applyLang(current);
    for (const id of ["lang-select", "topbar-lang-select"]) {
      const box = document.getElementById(id);
      if (box) {
        box.addEventListener("click", (event) => {
          const button = event.target.closest("[data-lang]");
          if (button) set(button.dataset.lang);
        });
      }
    }
  });
})();
