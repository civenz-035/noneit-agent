/* Standalone NoneIT Agent GUI: Providers, Standard Settings & Update Notifier */
(function () {
  "use strict";

  const state = {
    providers: null,
    selectedPreset: null,
    overview: null,
    updates: null,
    injected: false,
    onboarded: false,
  };

  function h(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === "class") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2), v);
        } else if (v !== undefined && v !== null && v !== false) {
          node.setAttribute(k, v === true ? "" : String(v));
        }
      }
    }
    if (Array.isArray(children)) {
      for (const child of children) {
        if (child) node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
      }
    }
    return node;
  }

  async function apiJson(url, opts) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(opts && opts.headers) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
    return data;
  }

  function activateTab(tabId) {
    const modal = document.getElementById("settings-modal");
    if (!modal) return;
    modal.querySelectorAll(".settings-tab").forEach((btn) => {
      const match = btn.dataset.settingsTab === tabId;
      btn.classList.toggle("is-active", match);
      btn.setAttribute("aria-selected", match ? "true" : "false");
    });
    modal.querySelectorAll(".settings-pane").forEach((pane) => {
      pane.hidden = pane.dataset.settingsPane !== tabId;
    });
    if (tabId === "providers") loadProviders();
    if (tabId === "standard") loadOverview();
    if (tabId === "updates") loadUpdates(false);
  }

  function openSettingsOn(tabId) {
    const settingsBtn = document.getElementById("settings-btn");
    const modal = document.getElementById("settings-modal");
    if (modal && modal.hidden && settingsBtn) {
      settingsBtn.click();
    }
    setTimeout(() => activateTab(tabId), 20);
  }

  function injectTabs() {
    if (state.injected) return;
    const modal = document.getElementById("settings-modal");
    if (!modal) return;
    const nav = modal.querySelector(".settings-tabs");
    const content = modal.querySelector(".settings-content");
    if (!nav || !content) return;

    const specs = [
      { id: "providers", icon: "🔌", label: "Providers" },
      { id: "standard", icon: "🧰", label: "Standard Settings" },
      { id: "updates", icon: "🔄", label: "Updates" },
    ];

    const firstExisting = nav.firstElementChild;
    const firstPane = content.firstElementChild;

    for (const s of specs) {
      const btn = h(
        "button",
        {
          class: "settings-tab",
          type: "button",
          role: "tab",
          "aria-selected": "false",
          "data-settings-tab": s.id,
          onclick: () => activateTab(s.id),
        },
        [
          h("span", { class: "settings-tab-icon", "aria-hidden": "true", text: s.icon }),
          h("span", { text: s.label }),
        ]
      );
      const pane = h("section", {
        class: "settings-pane",
        "data-settings-pane": s.id,
        role: "tabpanel",
        hidden: true,
      });

      if (s.id === "providers") {
        nav.insertBefore(btn, firstExisting);
        content.insertBefore(pane, firstPane);
      } else {
        nav.appendChild(btn);
        content.appendChild(pane);
      }
    }

    // Re-wire existing tabs to hide our panes cleanly
    nav.querySelectorAll(".settings-tab").forEach((btn) => {
      if (!specs.some((s) => s.id === btn.dataset.settingsTab)) {
        btn.addEventListener("click", () => activateTab(btn.dataset.settingsTab));
      }
    });

    // Rebrand sidebar subtly for standalone
    const brandName = document.querySelector(".brand-name");
    if (brandName && brandName.textContent.trim() === "PAR") {
      brandName.textContent = "NoneIT";
    }
    if (document.title.includes("Personal Agent Runtime")) {
      document.title = "NoneIT Agent";
    }

    state.injected = true;
  }

  // --------------------------------------------------------- Providers tab

  async function loadProviders() {
    const pane = document.querySelector('[data-settings-pane="providers"]');
    if (!pane) return;
    pane.replaceChildren(h("p", { class: "muted tiny", text: "Loading providers..." }));
    try {
      const data = await apiJson("/api/settings/providers");
      state.providers = data;
      if (!state.selectedPreset) {
        state.selectedPreset = data.active.preset || "openai";
      }
      renderProviders(pane);
    } catch (err) {
      pane.replaceChildren(
        h("div", { class: "prov-result err", text: `Failed to load providers: ${err.message}` })
      );
    }
  }

  function renderProviders(pane) {
    const data = state.providers;
    const active = data.active;
    const presets = data.presets;
    const chosen = presets.find((p) => p.id === state.selectedPreset) || presets[0];

    const dotClass = active.configured ? "prov-dot ok" : "prov-dot warn";
    const statusText = active.configured
      ? `${active.base_url} · ${active.model_name || "(auto)"}`
      : "No provider model configured yet";

    const statusBar = h("div", { class: "prov-status-bar" }, [
      h("span", { class: "prov-badge" }, [
        h("span", { class: dotClass }),
        h("span", { text: active.configured ? "Active" : "Setup needed" }),
      ]),
      h("span", { class: "muted tiny", text: statusText }),
    ]);

    const urlInput = h("input", {
      type: "text",
      id: "prov-base-url",
      value: state.selectedPreset === active.preset ? active.base_url : chosen.base_url,
      placeholder: "https://api.openai.com/v1",
      autocomplete: "off",
    });

    const keyInput = h("input", {
      type: "password",
      id: "prov-api-key",
      value: "",
      placeholder: active.api_key && active.api_key.set
        ? `Saved (${active.api_key.preview}) — leave blank to keep`
        : chosen.requires_key
          ? "sk-..."
          : "Optional for local servers",
      autocomplete: "new-password",
    });

    const toggleKeyBtn = h("button", {
      class: "chip-btn ghost",
      type: "button",
      text: "Show",
      onclick: () => {
        const show = keyInput.type === "password";
        keyInput.type = show ? "text" : "password";
        toggleKeyBtn.textContent = show ? "Hide" : "Show";
      },
    });

    const modelListId = "prov-models-datalist";
    const modelDataList = h("datalist", { id: modelListId });
    const modelInput = h("input", {
      type: "text",
      id: "prov-model-name",
      list: modelListId,
      value: state.selectedPreset === active.preset
        ? active.model_name
        : chosen.default_model || "",
      placeholder: "e.g. gpt-4.1-mini or qwen2.5-coder:7b",
      autocomplete: "off",
    });

    const thinkingSel = h(
      "select",
      { id: "prov-thinking" },
      (active.thinking_levels || ["off", "low", "medium", "high"]).map((lv) =>
        h("option", { value: lv, selected: active.thinking_mode === lv, text: lv })
      )
    );

    const timeoutInput = h("input", {
      type: "number",
      id: "prov-timeout",
      min: "5",
      max: "1800",
      value: String(active.timeout_sec || 300),
    });

    const resultBox = h("div", { class: "prov-result", hidden: true });
    const showResult = (ok, text) => {
      resultBox.hidden = false;
      resultBox.className = `prov-result ${ok ? "ok" : "err"}`;
      resultBox.textContent = text;
    };

    const grid = h(
      "div",
      { class: "prov-preset-grid" },
      presets.map((p) =>
        h(
          "button",
          {
            type: "button",
            class: `prov-preset-card${p.id === state.selectedPreset ? " is-selected" : ""}`,
            onclick: () => {
              state.selectedPreset = p.id;
              renderProviders(pane);
            },
          },
          [
            h("span", { class: "prov-preset-name", text: p.name }),
            h("span", { class: "prov-preset-kind", text: p.kind }),
          ]
        )
      )
    );

    const hintParts = [chosen.description || ""];
    const hintEl = h("p", { class: "prov-hint" }, [document.createTextNode(hintParts[0])]);
    if (chosen.key_url) {
      hintEl.appendChild(document.createTextNode(" · "));
      hintEl.appendChild(
        h("a", { href: chosen.key_url, target: "_blank", rel: "noreferrer", text: "Get API Key ↗" })
      );
    }

    const testBtn = h("button", {
      class: "chip-btn",
      type: "button",
      text: "Test & List Models",
      onclick: async () => {
        testBtn.disabled = true;
        showResult(true, "Testing connection...");
        try {
          const res = await apiJson("/api/settings/providers/test", {
            method: "POST",
            body: JSON.stringify({
              base_url: urlInput.value,
              api_key: keyInput.value || null,
              use_saved_key: !keyInput.value,
            }),
          });
          if (res.ok) {
            modelDataList.replaceChildren(
              ...(res.models || []).map((m) => h("option", { value: m }))
            );
            if (!modelInput.value && res.models && res.models.length > 0) {
              modelInput.value = res.models[0];
            }
            const sample = (res.models || []).slice(0, 6).join(", ");
            showResult(
              true,
              `Connected · ${res.latency_ms}ms · ${res.model_count || 0} model(s)` +
                (sample ? `\n${sample}${res.model_count > 6 ? " ..." : ""}` : "")
            );
          } else {
            showResult(false, `Failed (${res.latency_ms}ms): ${res.error}`);
          }
        } catch (err) {
          showResult(false, `Error: ${err.message}`);
        } finally {
          testBtn.disabled = false;
        }
      },
    });

    const saveBtn = h("button", {
      class: "chip-btn btn-primary",
      type: "button",
      text: "Save Provider",
      onclick: async () => {
        saveBtn.disabled = true;
        try {
          const updated = await apiJson("/api/settings/providers", {
            method: "POST",
            body: JSON.stringify({
              base_url: urlInput.value,
              api_key: keyInput.value || null,
              model_name: modelInput.value,
              thinking_mode: thinkingSel.value,
              timeout_sec: Number(timeoutInput.value) || 300,
            }),
          });
          state.providers = updated;
          state.selectedPreset = updated.active.preset;
          renderProviders(pane);
          const nextPaneResult = pane.querySelector(".prov-result");
          if (nextPaneResult) {
            nextPaneResult.hidden = false;
            nextPaneResult.className = "prov-result ok";
            nextPaneResult.textContent = "Saved and hot-reloaded. Refreshing model list...";
          }
          // Trigger composer model refresh if exposed
          if (window.PARComposer && typeof apiJson === "function") {
            apiJson("/api/agent/models")
              .then((m) => window.PARComposer.setModels(m))
              .catch(() => {});
          }
        } catch (err) {
          showResult(false, `Save failed: ${err.message}`);
        } finally {
          saveBtn.disabled = false;
        }
      },
    });

    const clearKeyBtn = active.api_key && active.api_key.set
      ? h("button", {
          class: "chip-btn ghost",
          type: "button",
          text: "Clear key",
          onclick: async () => {
            await apiJson("/api/settings/providers", {
              method: "POST",
              body: JSON.stringify({ clear_api_key: true }),
            });
            loadProviders();
          },
        })
      : null;

    const form = h("div", { class: "prov-form" }, [
      hintEl,
      h("div", { class: "prov-field" }, [
        h("label", { for: "prov-base-url", text: "Base URL" }),
        urlInput,
      ]),
      h("div", { class: "prov-field" }, [
        h("label", { for: "prov-api-key", text: "API Key" }),
        h("div", { class: "prov-input-row" }, [keyInput, toggleKeyBtn, clearKeyBtn]),
      ]),
      h("div", { class: "prov-field" }, [
        h("label", { for: "prov-model-name", text: "Model ID" }),
        modelInput,
        modelDataList,
      ]),
      h("div", { class: "prov-grid-2" }, [
        h("div", { class: "prov-field" }, [
          h("label", { for: "prov-thinking", text: "Thinking Mode" }),
          thinkingSel,
        ]),
        h("div", { class: "prov-field" }, [
          h("label", { for: "prov-timeout", text: "Timeout (sec)" }),
          timeoutInput,
        ]),
      ]),
      h("div", { class: "prov-actions" }, [
        testBtn,
        h("div", { class: "prov-input-row" }, [saveBtn]),
      ]),
      resultBox,
    ]);

    pane.replaceChildren(
      h("div", {}, [
        h("h3", { class: "settings-section-title", text: "LLM Providers" }),
        h("p", {
          class: "settings-section-desc",
          text: "Choose an OpenAI-compatible preset or enter any custom endpoint. Keys are stored locally in data/settings.json.",
        }),
      ]),
      statusBar,
      grid,
      form
    );
  }

  // --------------------------------------------------- Standard Settings tab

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
    const resultBox = h("div", { class: "prov-result", hidden: true });
    const cards = [];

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
            type: item.secret ? "password" : item.kind === "int" || item.kind === "float" ? "number" : "text",
            value: item.secret ? "" : item.value == null ? "" : String(item.value),
            placeholder: item.secret && item.secret_state && item.secret_state.set
              ? `Saved (${item.secret_state.preview})`
              : item.secret ? "Leave blank to keep" : "",
          });
        }
        inputs.set(item.env, { item, control });
        return h("div", { class: "std-row" }, [
          h("div", { class: "std-row-meta" }, [
            h("span", {
              class: "std-env",
              text: `${item.env}${item.restart ? " (restart)" : ""}`,
            }),
            h("span", { class: "std-help", text: item.help }),
          ]),
          control,
        ]);
      });

      cards.push(
        h("div", { class: "std-group-card" }, [
          h("h4", { class: "std-group-title", text: groupName }),
          ...rows,
        ])
      );
    }

    const saveBtn = h("button", {
      class: "chip-btn btn-primary",
      type: "button",
      text: "Save Settings",
      onclick: async () => {
        const values = {};
        for (const [env, { item, control }] of inputs.entries()) {
          if (item.kind === "bool") values[env] = control.checked;
          else if (item.secret) {
            if (control.value.trim()) values[env] = control.value.trim();
          } else {
            values[env] = control.value;
          }
        }
        saveBtn.disabled = true;
        try {
          const updated = await apiJson("/api/settings/overview", {
            method: "POST",
            body: JSON.stringify({ values }),
          });
          state.overview = updated;
          resultBox.hidden = false;
          resultBox.className = "prov-result ok";
          resultBox.textContent = "Standard settings saved. Settings marked (restart) apply after restarting the app.";
        } catch (err) {
          resultBox.hidden = false;
          resultBox.className = "prov-result err";
          resultBox.textContent = `Save failed: ${err.message}`;
        } finally {
          saveBtn.disabled = false;
        }
      },
    });

    pane.replaceChildren(
      h("div", {}, [
        h("h3", { class: "settings-section-title", text: "Standard Settings" }),
        h("p", {
          class: "settings-section-desc",
          text: "Configure web search, memory embeddings, cost guards, scheduler, workspace & server options.",
        }),
      ]),
      ...cards,
      h("div", { class: "prov-actions" }, [
        h("span", {
          class: "muted tiny",
          text: state.overview.auth_enabled ? "Auth token: enabled" : "Auth token: open local mode",
        }),
        saveBtn,
      ]),
      resultBox
    );
  }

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

  async function init() {
    injectTabs();

    // When user clicks Settings button the first time, land on Providers tab cleanly
    const settingsBtn = document.getElementById("settings-btn");
    if (settingsBtn) {
      settingsBtn.addEventListener("click", () => {
        setTimeout(() => {
          const modal = document.getElementById("settings-modal");
          if (modal && !modal.hidden && !state.onboarded) {
            state.onboarded = true;
          }
        }, 30);
      });
    }

    // Background check: update notification pill + first-run setup check
    try {
      const prov = await apiJson("/api/settings/providers");
      state.providers = prov;
      if (prov.active && prov.active.needs_setup) {
        openSettingsOn("providers");
      }
    } catch {
      // Ignore if auth required until login
    }

    try {
      const info = await apiJson("/api/updates/status");
      state.updates = info;
      renderUpdateNotifier(info);
    } catch {
      // Offline / auth required
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
