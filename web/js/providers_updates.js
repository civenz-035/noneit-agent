/* Settings Updates tab and update notifier.
 * Classic script loaded before providers_ui.js.
 */
(function () {
  "use strict";

  window.PARProvidersUpdates = {
    create({ h, apiJson, state, openSettingsOn }) {
  // --------------------------------------------------- Updates tab & notifier

  function renderUpdateNotifier(info) {
    const topRight = document.querySelector(".topbar-right");
    if (!topRight) return;

    const footNote = document.querySelector(".foot-note");
    if (footNote && info.version) {
      footNote.textContent = `NoneIT v${info.version}`;
    }

    let badge = document.getElementById("update-notify-btn");
    if (!info.update_available) {
      if (badge) badge.remove();
      return;
    }

    if (!badge) {
      badge = h("button", {
        id: "update-notify-btn",
        class: "update-notify-btn",
        type: "button",
        title: "A newer version is available — click to review and update",
        onclick: () => openSettingsOn("updates"),
      });
      topRight.insertBefore(badge, topRight.lastElementChild);
    }

    badge.replaceChildren(
      h("span", { class: "update-notify-dot" }),
      h("span", {
        text: `Update ${info.latest_version !== info.version ? "v" + info.latest_version : "+" + info.commits_behind}`,
      })
    );
  }

  async function loadUpdates(refresh) {
    const pane = document.querySelector('[data-settings-pane="updates"]');
    if (pane) {
      pane.replaceChildren(h("p", { class: "muted tiny", text: "Checking for updates..." }));
    }
    try {
      const info = await apiJson(`/api/updates/status${refresh ? "?refresh=1" : ""}`);
      state.updates = info;
      renderUpdateNotifier(info);
      if (pane) renderUpdatesPane(pane, info);
    } catch (err) {
      if (pane) {
        pane.replaceChildren(
          h("div", { class: "prov-result err", text: `Update check failed: ${err.message}` })
        );
      }
    }
  }

  function renderUpdatesPane(pane, info) {
    const resultBox = h("div", { class: "prov-result", hidden: true });
    if (info.error) {
      resultBox.hidden = false;
      resultBox.className = "prov-result err";
      resultBox.textContent = info.error;
    }

    const dotClass = info.update_available ? "prov-dot warn" : "prov-dot ok";
    const statusLabel = info.update_available
      ? `Update available (${info.commits_behind} commit${info.commits_behind === 1 ? "" : "s"} behind)`
      : "Up to date";

    const checkBtn = h("button", {
      class: "chip-btn",
      type: "button",
      text: "Check for Updates",
      onclick: () => loadUpdates(true),
    });

    const applyBtn = info.update_available
      ? h("button", {
          class: "chip-btn btn-primary",
          type: "button",
          text: "Update Now",
          onclick: async () => {
            applyBtn.disabled = true;
            resultBox.hidden = false;
            resultBox.className = "prov-result ok";
            resultBox.textContent = "Pulling updates...";
            try {
              const res = await apiJson("/api/updates/apply", { method: "POST" });
              if (res.ok) {
                resultBox.className = "prov-result ok";
                resultBox.textContent =
                  `Updated to ${res.updated_to} (v${res.version}).\n` +
                  (res.log || "") +
                  (res.restart_required ? "\n\nPlease restart the app to load updated code." : "");
                loadUpdates(false);
              } else {
                resultBox.className = "prov-result err";
                resultBox.textContent = `${res.error}\n${res.log || ""}`;
              }
            } catch (err) {
              resultBox.className = "prov-result err";
              resultBox.textContent = `Update failed: ${err.message}`;
            } finally {
              applyBtn.disabled = false;
            }
          },
        })
      : null;

    const card = h("div", { class: "prov-form" }, [
      h("div", { class: "prov-status-bar" }, [
        h("span", { class: "prov-badge" }, [
          h("span", { class: dotClass }),
          h("span", { text: statusLabel }),
        ]),
        h("span", {
          class: "muted tiny",
          text: `v${info.version} · ${info.branch}@${info.commit}`,
        }),
      ]),
      h("p", {
        class: "prov-hint",
        text: info.target_ref
          ? `Tracking remote: ${info.target_ref}` +
            (info.dirty ? " · (local uncommitted changes detected)" : "")
          : "No remote tracking branch configured yet.",
      }),
      info.changelog && info.changelog.length
        ? h("ul", { class: "update-changelog" }, info.changelog.map((c) => h("li", { text: c })))
        : null,
      h("div", { class: "prov-actions" }, [checkBtn, applyBtn]),
      resultBox,
    ]);

    pane.replaceChildren(
      h("div", {}, [
        h("h3", { class: "settings-section-title", text: "Software Updates" }),
        h("p", {
          class: "settings-section-desc",
          text: "Check for new releases from the configured git remote and apply fast-forward updates safely.",
        }),
      ]),
      card
    );
  }

      return { renderUpdateNotifier, loadUpdates, renderUpdatesPane };
    },
  };
})();
