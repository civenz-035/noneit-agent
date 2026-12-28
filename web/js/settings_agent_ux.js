/* Shared Agent settings renderer + debounced auto-save for Settings panes.
 * Classic script loaded before providers_standard.js and providers_ui.js.
 */
(function () {
  "use strict";

  const AUTO_SAVE_MS = 600;

  function createAutoSaver({ save, statusEl, delayMs = AUTO_SAVE_MS }) {
    let timer = null;
    let saving = false;
    let dirty = false;
    let lastError = null;

    function setStatus(kind, text) {
      if (!statusEl) return;
      statusEl.className = `agent-settings-status ${kind}`;
      statusEl.textContent = text;
    }

    async function flush() {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (saving) {
        dirty = true;
        return;
      }
      saving = true;
      setStatus("is-saving", "Saving...");
      try {
        await save();
        lastError = null;
        setStatus("is-saved", "Saved");
      } catch (err) {
        lastError = err;
        setStatus("is-error", `Save failed: ${err.message}`);
      } finally {
        saving = false;
        if (dirty) {
          dirty = false;
          schedule();
        }
      }
    }

    function schedule() {
      dirty = true;
      setStatus("is-dirty", "Unsaved changes...");
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        dirty = false;
        flush();
      }, delayMs);
    }

    function cancel() {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      dirty = false;
    }

    return { schedule, flush, cancel, get lastError() { return lastError; } };
  }

  function create({ h, apiJson }) {
    function createAgentSettingsPane({ onSaved } = {}) {
      let current = null;

      function render(pane, data) {
        current = data;
        const modeValues = data.available_modes || [];
        const workerValues = data.available_workers || [];

        const modeSel = h(
          "select",
          {
            class: "std-input",
            id: "agent-default-mode",
            "aria-label": "Default work mode",
          },
          modeValues.map((m) => h("option", { value: m, text: m }))
        );
        modeSel.value = data.default_mode || "";

        const workerSel = h(
          "select",
          {
            class: "std-input",
            id: "agent-default-worker",
            "aria-label": "Default worker",
          },
          workerValues.map((w) => h("option", { value: w, text: w }))
        );
        workerSel.value = data.default_worker || "";
        if (workerSel.value !== (data.default_worker || "")) {
          workerSel.selectedIndex = 0;
        }

        const routerInput = h("input", {
          class: "std-input",
          id: "agent-router-model",
          type: "text",
          "aria-label": "Worker router model",
          value: data.worker_router_model || "",
          placeholder: data.router_model_uses_main_model
            ? "Empty = use the main model"
            : "e.g. gpt-4.1-mini",
          autocomplete: "off",
        });

        const statusEl = h("span", {
          class: "agent-settings-status",
          text: "Changes are auto-saved",
        });

        const saver = createAutoSaver({
          statusEl,
          save: async () => {
            const updated = await apiJson("/api/settings/agent", {
              method: "POST",
              body: JSON.stringify({
                default_mode: modeSel.value,
                default_worker: workerSel.value,
                worker_router_model: routerInput.value.trim(),
              }),
            });
            current = updated;
            if (typeof onSaved === "function") onSaved(updated);
          },
        });

        modeSel.addEventListener("change", () => saver.schedule());
        workerSel.addEventListener("change", () => saver.schedule());
        routerInput.addEventListener("input", () => saver.schedule());

        pane.dataset.agentLoader = "bound";
        pane.replaceChildren(
          h("div", {}, [
            h("h3", { class: "settings-section-title agent-settings-title", text: "Chat Defaults" }),
            h("p", {
              class: "settings-section-desc",
              text: "Defaults applied to new chats: work mode, specialist worker and the model used for automatic worker routing. Changes save automatically.",
            }),
          ]),
          h("div", { class: "std-group-card agent-settings-card" }, [
            h("div", { class: "std-row agent-settings-row" }, [
              h("div", { class: "std-row-meta" }, [
                h("span", { class: "std-env", text: "DEFAULT_WORK_MODE" }),
                h("span", {
                  class: "std-help",
                  text: "Default work mode for new chats (plan / brief / guided / auto). Follows APPROVAL_MODE when unset.",
                }),
              ]),
              modeSel,
            ]),
            h("div", { class: "std-row agent-settings-row" }, [
              h("div", { class: "std-row-meta" }, [
                h("span", { class: "std-env", text: "DEFAULT_WORKER" }),
                h("span", {
                  class: "std-help",
                  text: "Default specialist for new chats. auto lets the router pick per message.",
                }),
              ]),
              workerSel,
            ]),
            h("div", { class: "std-row agent-settings-row" }, [
              h("div", { class: "std-row-meta" }, [
                h("span", { class: "std-env", text: "WORKER_ROUTER_MODEL" }),
                h("span", {
                  class: "std-help",
                  text: "Optional model used only for routing when the worker is auto. Empty uses the main model.",
                }),
              ]),
              routerInput,
            ]),
          ]),
          h("div", { class: "prov-actions agent-settings-actions" }, [
            h("span", {
              class: "muted tiny",
              text: "Applies to new chats; existing chats keep their chosen mode and worker.",
            }),
            statusEl,
          ])
        );
      }

      async function load(pane) {
        if (!pane) return;
        pane.replaceChildren(h("p", { class: "muted tiny", text: "Loading agent settings..." }));
        try {
          const data = await apiJson("/api/settings/agent");
          render(pane, data);
        } catch (err) {
          pane.replaceChildren(
            h("div", { class: "prov-result err", text: `Failed to load agent settings: ${err.message}` })
          );
        }
      }

      return { load, render, get data() { return current; } };
    }

    return { createAgentSettingsPane, createAutoSaver };
  }

  window.PARSettingsAgentUX = {
    AUTO_SAVE_MS,
    createAutoSaver,
    create,
    createAgentSettingsPane: (opts) => create(opts).createAgentSettingsPane(),
  };
})();
