/* Non-blocking first-run setup notice shown on the welcome screen when no
 * model provider is configured. Replaces auto-opening the Settings modal. */
(() => {
  "use strict";
  const t = (text) => (window.PARI18n ? window.PARI18n.t(text) : text);

  function show() {
    if (document.getElementById("provider-setup-notice")) return;
    const welcome = document.querySelector(".welcome");
    if (!welcome) return;
    const notice = document.createElement("div");
    notice.id = "provider-setup-notice";
    notice.className = "setup-notice";
    notice.setAttribute("role", "status");

    const text = document.createElement("span");
    text.setAttribute("data-i18n", "ยังไม่ได้ตั้งค่าผู้ให้บริการโมเดล");
    text.textContent = t("ยังไม่ได้ตั้งค่าผู้ให้บริการโมเดล");

    const button = document.createElement("button");
    button.type = "button";
    button.className = "setup-notice-btn";
    button.setAttribute("data-i18n", "ตั้งค่าผู้ให้บริการ");
    button.textContent = t("ตั้งค่าผู้ให้บริการ");
    button.addEventListener("click", () => {
      document.dispatchEvent(
        new CustomEvent("par:open-settings", { detail: { tab: "providers" } })
      );
      window.PARProvidersUI?.activateTab("providers");
    });

    notice.append(text, button);
    const suggestions = welcome.querySelector(".suggestions");
    if (suggestions) suggestions.insertAdjacentElement("beforebegin", notice);
    else welcome.appendChild(notice);
  }

  window.PARSetupNotice = { show };
})();
