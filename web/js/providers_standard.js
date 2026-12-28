/* Settings Standard tab with debounced auto-save.
 * Classic script loaded after settings_agent_ux.js and before providers_ui.js.
 */
(function () {
  "use strict";

  window.PARProvidersStandard = {
    create({ h, apiJson, state }) {
      const { createAutoSaver } = window.PARSettingsAgentUX;

      async function loadOverview() {
        const pane = document.querySelector('[data-settings-pane="standard"]');
        if (!pane) return;
        pane.replaceChildren(h("p", { class: "muted tiny", text: "Loading settings..." }));
        try {
          const data = await apiJson("/api/settings/overview");
          state.overview = data;
          renderOverview(pane);
        } catch (err) {
          pane.replaceChildren(
            h("div", { class: "prov-result err", text: `Failed to load settings: ${err.message}` })
          );
        }
      }

      function renderOverview(pane) {
        const items = state.overview.items || [];
        const groups = new Map();
        for (const item of items) {
          if (!groups.has(item.group)) groups.set(item.group, []);
          groups.get(item.group).push(item);
        }

        const inputs = new Map();
        let saver = null;
        const statusEl = h("span", {
          class: "agent-settings-status",
          text: "Changes are auto-saved",
        });
        const cards = [];

        function collectValues() {
          const values = {};
          for (const [env, { item, control }] of inputs.entries()) {
            if (item.kind === "bool") values[env] = control.checked;
            else if (item.secret) {
              if (control.value.trim()) values[env] = control.value.trim();
            } else {
              values[env] = control.value;
            }
          }
          return values;
        }

        saver = createAutoSaver({
          statusEl,
          save: async () => {
            const updated = await apiJson("/api/settings/overview", {
              method: "POST",
              body: JSON.stringify({ values: collectValues() }),
            });
            state.overview = updated;
            for (const [env, { item, control }] of inputs.entries()) {
              if (item.secret) control.value = "";
              else if (item.kind === "bool") continue;
            }
          },
        });

        for (const [groupName, groupItems] of groups.entries()) {
          const rows = groupItems.map((item) => {
            let control;
            if (item.kind === "bool") {
              control = h("input", {
                type: "checkbox",
                checked: Boolean(item.value),
              });
            } else if (item.kind === "choice" && item.choices.length) {
              control = h(
                "select",
                { class: "std-input" },
                item.choices.map((c) =>
                  h("option", { value: c, selected: String(item.value) === c, text: c })
                )
              );
            } else {
              control = h("input", {
                class: "std-input",
                type: item.secret
                  ? "password"
                  : item.kind === "int" || item.kind === "float"
                  ? "number"
                  : "text",
                value: item.secret ? "" : item.value == null ? "" : String(item.value),
                placeholder:
                  item.secret && item.secret_state && item.secret_state.set
                    ? `Saved (${item.secret_state.preview})`
                    : item.secret
                    ? "Leave blank to keep"
                    : "",
              });
            }
            inputs.set(item.env, { item, control });
            if (item.kind === "bool" || (item.kind === "choice" && item.choices.length)) {
              control.addEventListener("change", () => saver.schedule());
            } else {
              control.addEventListener("input", () => saver.schedule());
              control.addEventListener("change", () => saver.schedule());
            }
            return h("div", { class: "std-row" }, [
              h("div", { class: "std-row-meta" }, [
                h("span", {
                  class: "std-env",
                  text: `${item.env}${item.restart ? " (restart)" : ""}`,
                }),
                h("span", { class: "std-help", text: item.help, "data-i18n": item.help }),
              ]),
              control,
            ]);
          });

          cards.push(
            h("div", { class: "std-group-card" }, [
              h("h4", { class: "std-group-title", text: groupName, "data-i18n": groupName }),
              ...rows,
            ])
          );
        }

        pane.replaceChildren(
          h("div", {}, [
            h("h3", { class: "settings-section-title", text: "Standard Settings" }),
            h("p", {
              class: "settings-section-desc",
              text: "Configure web search, memory embeddings, cost guards, scheduler, workspace & server options. Changes save automatically.",
            }),
          ]),
          ...cards,
          h("div", { class: "prov-actions" }, [
            h("span", {
              class: "muted tiny",
              text: state.overview.auth_enabled ? "Auth token: enabled" : "Auth token: open local mode",
            }),
            statusEl,
          ]),
          h("p", {
            class: "muted tiny",
            text: "Settings marked (restart) apply after restarting the app.",
          })
        );
        if (window.PARI18n && typeof window.PARI18n.apply === "function") {
          window.PARI18n.apply(pane);
        }
      }

      return { loadOverview, renderOverview };
    },
  };
})();
