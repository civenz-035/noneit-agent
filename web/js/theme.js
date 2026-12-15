/* Theme preference: dark (default) or light, stored in par_ui_prefs.theme.
 * Classic script loaded in <head> so the theme applies before first paint.
 */
(() => {
  const PREFS_KEY = "par_ui_prefs";
  const root = document.documentElement;

  function readTheme() {
    try {
      const prefs = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") || {};
      return prefs.theme === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  }

  function label(theme) {
    const text = theme === "light" ? "☀️ ธีมสว่าง" : "🌙 ธีมมืด";
    return window.PARI18n ? window.PARI18n.t(text) : text;
  }

  function apply(theme) {
    const next = theme === "light" ? "light" : "dark";
    root.dataset.theme = next;
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      btn.textContent = label(next);
      btn.setAttribute("aria-pressed", String(next === "light"));
    }
    return next;
  }

  function set(theme) {
    const next = apply(theme);
    try {
      const prefs = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") || {};
      prefs.theme = next;
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {
      // Private mode or full storage: theme still applies for this page view.
    }
    return next;
  }

  apply(readTheme());

  window.PARTheme = {
    get: () => apply(readTheme()),
    set,
    toggle: () => set(readTheme() === "light" ? "dark" : "light"),
  };

  document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("theme-toggle");
    if (!btn) return;
    apply(readTheme());
    btn.addEventListener("click", () => window.PARTheme.toggle());
  });

  // Relabel the toggle when the UI language changes.
  document.addEventListener("par:langchange", () => apply(readTheme()));
})();
