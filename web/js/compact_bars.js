/* Compact single-row helpers: browser device dropdown + terminal tooltip.
 * Menu clicks delegate to existing [data-device] buttons so browser.js state
 * and existing selectors stay intact.
 */
(() => {
  "use strict";

  const DEVICE_META = {
    desktop: { icon: "🖥", label: "Desktop (1280×800)" },
    tablet: { icon: "▭", label: "Tablet (820×1180)" },
    mobile: { icon: "📱", label: "Mobile (390×844)" },
  };
  const NAMES = ["desktop", "tablet", "mobile"];

  function activeDevice() {
    return NAMES.find((name) => {
      const btn = document.querySelector(`#browser-device-${name}`);
      return btn && btn.getAttribute("aria-pressed") === "true";
    }) || "desktop";
  }

  function syncDevice() {
    const active = activeDevice();
    const meta = DEVICE_META[active] || DEVICE_META.desktop;
    const trigger = document.getElementById("browser-device-compact");
    if (trigger) {
      const icon = trigger.querySelector(".browser-device-icon");
      if (icon) icon.textContent = meta.icon;
      trigger.title = meta.label;
      trigger.setAttribute("aria-label", meta.label);
    }
    document.querySelectorAll(".browser-device-option").forEach((option) => {
      option.setAttribute("aria-checked", String(option.dataset.deviceTarget === active));
    });
  }

  function setupDeviceMenu() {
    const group = document.querySelector("#workspace-panel-browser .preview-app-devices");
    if (!group || document.getElementById("browser-device-compact")) return;

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.id = "browser-device-compact";
    trigger.className = "icon-btn ghost browser-device-compact";
    trigger.setAttribute("aria-haspopup", "menu");
    trigger.setAttribute("aria-expanded", "false");
    trigger.innerHTML =
      '<span class="browser-device-icon" aria-hidden="true">🖥</span>' +
      '<span class="browser-device-caret" aria-hidden="true">▾</span>';

    const menu = document.createElement("div");
    menu.id = "browser-device-menu";
    menu.className = "browser-device-menu";
    menu.setAttribute("role", "menu");
    menu.hidden = true;
    const close = () => {
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
    };

    for (const name of NAMES) {
      const meta = DEVICE_META[name];
      const option = document.createElement("button");
      option.type = "button";
      option.className = "browser-device-option";
      option.dataset.deviceTarget = name;
      option.setAttribute("role", "menuitemradio");
      option.innerHTML =
        `<span class="opt-icon" aria-hidden="true">${meta.icon}</span>` +
        `<span>${meta.label}</span>`;
      option.addEventListener("click", () => {
        const target = document.getElementById(`browser-device-${name}`);
        if (target) {
          target.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
        }
        close();
        syncDevice();
      });
      menu.appendChild(option);
    }

    trigger.addEventListener("click", (event) => {
      event.stopPropagation();
      const willOpen = menu.hidden;
      menu.hidden = !willOpen;
      trigger.setAttribute("aria-expanded", String(willOpen));
      if (willOpen) syncDevice();
    });
    document.addEventListener("click", (event) => {
      if (!group.contains(event.target)) close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
    group.append(trigger, menu);

    const observer = new MutationObserver(syncDevice);
    for (const name of NAMES) {
      const btn = document.getElementById(`browser-device-${name}`);
      if (btn) observer.observe(btn, { attributes: true, attributeFilter: ["aria-pressed"] });
    }
    syncDevice();
  }

  function syncTerminalTitle() {
    const status = document.getElementById("terminal-status");
    if (!status) return;
    const meta = document.getElementById("terminal-meta");
    const statusText = (status.textContent || "").trim();
    const metaText = meta ? (meta.textContent || "").trim() : "";
    const full = [statusText, metaText].filter(Boolean).join(" · ");
    if (full) status.title = full;
    else status.removeAttribute("title");
  }

  function setupTerminalTooltip() {
    const status = document.getElementById("terminal-status");
    if (!status) return;
    const meta = document.getElementById("terminal-meta");
    const observer = new MutationObserver(syncTerminalTitle);
    observer.observe(status, {
      childList: true, characterData: true, subtree: true,
      attributes: true, attributeFilter: ["data-kind"],
    });
    if (meta) observer.observe(meta, { childList: true, characterData: true, subtree: true });
    syncTerminalTitle();
  }

  function init() {
    setupDeviceMenu();
    setupTerminalTooltip();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();

  window.PARCompactBars = { syncDevice, syncTerminalTitle };
})();
