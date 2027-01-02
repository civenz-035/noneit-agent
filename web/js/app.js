/* NoneIT Agent Runtime - chat-first Web UI entrypoint.
 * Plain ES modules + fetch + SSE. No build step, no CDN.
 */
// Keep clampSteps local so a stale cached core.js never breaks module linking.
const clampSteps = (raw) => (Number.isFinite(Number(raw)) ? Math.min(500, Math.max(1, Math.round(Number(raw)))) : 100);
import {
  $,
  actions,
  api,
  applyPrefs,
  closeApprovals,
  closeMenus,
  closeSidebar,
  distanceFromBottom,
  getAutoFollow,
  getIgnoreScrollUntil,
  openApprovals,
  openSidebar,
  preview,
  rememberSession,
  savePref,
  scrollChat,
  setAutoFollow,
  setBusy,
  setStatus,
  state,
  syncBackdrop,
  t,
  updateScrollHint,
} from "./core.js";
import { loadApprovals } from "./approvals.js";
import { checkAuthStatus, initAuth, openLoginModal } from "./auth.js";
import {
  loadSessions,
  newSession,
  openSession,
  restoreLastSession,
} from "./sessions.js";
import {
  hasToolList,
  closeChannelModal,
  closePromptModal,
  closeSettingsModal,
  closeVoiceModal,
  loadApprovalSettings,
  loadModels,
  loadPromptFiles,
  loadTools,
  loadVoiceSettings,
  openChannelModal,
  openPromptModal,
  openSettingsModal,
  openVoiceModal,
  promptMeta,
  saveApprovalSetting,
  savePromptFile,
  saveVoiceSetting,
  uncheckedToolNames,
  selectPromptFile,
  selectSettingsTab,
  updateVoiceLabels,
} from "./settings.js";
import {
  addUserMessage,
  buildWelcome,
  createAgentBubble,
  handleAgentEvent,
  handleSharedEvent,
  renderHistory,
  streamRun,
} from "./stream.js";
import {
  cancelSharedSession,
  setSharedHandler,
  startGlobalStream,
} from "./sync.js";
import { renderMarkdown } from "./core.js";
import voice from "./voice.js";

let activeStream = null;
let sessionsRefreshTimer = null;
let approvalsRefreshTimer = null;

function scheduleSessionsRefresh() {
  window.clearTimeout(sessionsRefreshTimer);
  sessionsRefreshTimer = window.setTimeout(() => {
    loadSessions().catch(() => {});
  }, 150);
}

function scheduleApprovalsRefresh() {
  window.clearTimeout(approvalsRefreshTimer);
  approvalsRefreshTimer = window.setTimeout(() => {
    loadApprovals().catch(() => {});
  }, 150);
}

const SESSION_LIST_EVENTS = new Set([
  "session_created",
  "session_updated",
  "session_deleted",
  "turn_started",
  "user_message",
  "turn_complete",
  "turn_cancelled",
  "turn_error",
]);

function handleGlobalEvent(envelope) {
  if (!envelope || typeof envelope !== "object") return;
  const name = envelope.event;
  if (name === "resync") {
    scheduleSessionsRefresh();
    scheduleApprovalsRefresh();
    return;
  }
  if (SESSION_LIST_EVENTS.has(name)) scheduleSessionsRefresh();
  if (name === "approval_required" || name === "approval_resolved") {
    scheduleApprovalsRefresh();
  }
}

function updateStopButton() {
  const stop = $("#stop-run");
  if (stop) stop.classList.toggle("hidden", !state.busy);
}

async function submitPrompt(text) {
  const prompt = (text || "").trim();
  if (!prompt) return;

  if (state.busy) {
    // When busy, send as a steering instruction instead of canceling
    if (state.runId) {
      try {
        const response = await api("/api/agent/runs/" + state.runId + "/steer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: prompt }),
        });
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          setStatus(t("แทรกคำสั่งไม่สำเร็จ: {message}", { message: data.detail || "Unknown error" }), "error");
          return;
        }
        setStatus(t("แทรกคำสั่งแล้ว"), "note");
      } catch (error) {
        setStatus(t("แทรกคำสั่งไม่สำเร็จ: {message}", { message: error.message }), "error");
      }
    } else {
      setStatus(t("เซสชันนี้กำลังทำงานอยู่ — รอให้เสร็จก่อน"), "busy");
    }
    return;
  }

  if (!state.sessionId) {
    state.sessionId = `s-${Date.now().toString(36)}`;
    $("#session-id-label").textContent = state.sessionId;
    $("#session-title").textContent = preview(prompt, 44);
    rememberSession(state.sessionId);
    if (window.PARWorkspacePicker) window.PARWorkspacePicker.syncSession(state.sessionId);
  }

  closeMenus();
  addUserMessage(prompt);
  state.pendingBubble = null;
  const bubble = createAgentBubble();
  setBusy(true);
  updateStopButton();
  voice.beginThinking();

  const selectedModel = window.PARComposer.getModel();
  const payload = {
    prompt,
    session_id: state.sessionId,
    voice_mode: voice.takeVoiceTurn(),
    workspace_context: window.PARComposer.getWorkspaceContext(),
    model: selectedModel || undefined,
    mode: window.PARComposerMode ? window.PARComposerMode.getMode() : undefined,
    worker: window.PARComposerMode ? window.PARComposerMode.getWorker() : undefined,
    max_steps: clampSteps($("#max-steps").value),
    temperature: 0.7,
    max_tokens: 4096,
    enable_mesh: $("#enable-mesh").checked,
    // Deny-list only: newly registered built-in tools stay enabled by
    // default; an empty tool list means nothing was opted out yet.
    disabled_tools: hasToolList() ? uncheckedToolNames() : [],
  };
  window.PARComposer.clearAttachments();

  try {
    activeStream = streamRun(payload, bubble);
    await activeStream;
    await Promise.all([loadSessions(), loadApprovals()]);
  } catch (error) {
    bubble.setText(
      t("❌ เรียก agent ไม่สำเร็จ: {message}", { message: error.message })
    );
    bubble.finish();
    voice.abort();
    setStatus(t("ผิดพลาด"), "error");
  } finally {
    activeStream = null;
    voice.finish();
    if (prompt.startsWith("/")) {
      voice.loadSettings().catch(() => {});
    }
    setBusy(false);
    updateStopButton();
    loadSessions().catch(() => {});
  }
}

function autoGrow(textarea) {
  textarea.style.height = "auto";
  textarea.style.height = `${Math.min(textarea.scrollHeight, 160)}px`;
}

function bind() {
  if (window.innerWidth >= 900) {
    document.body.classList.add("sidebar-open");
  }

  $("#sidebar-toggle").addEventListener("click", () => {
    if (document.body.classList.contains("sidebar-open")) closeSidebar();
    else openSidebar();
  });
  $("#sidebar-close").addEventListener("click", closeSidebar);
  $("#approvals-btn").addEventListener("click", () => {
    if (document.body.classList.contains("approvals-open")) closeApprovals();
    else openApprovals();
  });
  $("#drawer-close").addEventListener("click", closeApprovals);

  $("#scroll-bottom").addEventListener("click", () => scrollChat(true));

  const chat = $("#chat");
  chat.addEventListener(
    "scroll",
    () => {
      if (performance.now() < getIgnoreScrollUntil()) return;
      setAutoFollow(distanceFromBottom() < 80);
      updateScrollHint();
    },
    { passive: true }
  );
  chat.addEventListener(
    "wheel",
    (event) => {
      if (event.deltaY < 0) {
        setAutoFollow(false);
        updateScrollHint();
      }
    },
    { passive: true }
  );
  chat.addEventListener("touchmove", updateScrollHint, { passive: true });

  $("#settings-btn").addEventListener("click", () => {
    const modal = $("#settings-modal");
    if (modal && modal.hidden) {
      openSettingsModal();
    } else {
      closeSettingsModal();
    }
  });
  $("#settings-close")?.addEventListener("click", closeSettingsModal);
  $("#settings-modal")?.addEventListener("click", (event) => {
    if (event.target === $("#settings-modal")) closeSettingsModal();
  });
  for (const tab of document.querySelectorAll("[data-settings-tab]")) {
    tab.addEventListener("click", () => selectSettingsTab(tab.dataset.settingsTab));
  }
  // Lets classic scripts (e.g. settings_custom_nodes.js) open Settings on a tab.
  document.addEventListener("par:open-settings", (event) => {
    openSettingsModal(event.detail && event.detail.tab);
  });
  for (const card of document.querySelectorAll("[data-approval-mode]")) {
    card.addEventListener("click", () => {
      saveApprovalSetting(card.dataset.approvalMode);
    });
  }
  $("#approval-mode")?.addEventListener("change", (event) => {
    saveApprovalSetting(event.target.value);
  });

  $("#backdrop").addEventListener("click", () => {
    closeMenus();
    closeApprovals();
    closeSidebar();
    if (window.PARPreview) window.PARPreview.close();
    if (window.PARFiles) window.PARFiles.close();
    if (window.PARWorkspace) window.PARWorkspace.close();
  });

  $("#view-tab-chat").addEventListener("click", () => {
    closeApprovals();
    if (window.PARPreview) window.PARPreview.close();
    if (window.PARFiles) window.PARFiles.close();
    if (window.PARWorkspace) window.PARWorkspace.close();
  });

  $("#stop-run").addEventListener("click", async () => {
    try {
      if (!state.sessionId) {
        setStatus(t("ไม่พบ run ที่กำลังทำงาน"), "error");
        return;
      }
      const result = await cancelSharedSession(state.sessionId);
      if (!result || !result.cancelled) {
        setStatus(t("ไม่พบ run ที่กำลังทำงาน"), "error");
        return;
      }
      setStatus(t("กำลังหยุด…"), "busy");
    } catch (error) {
      setStatus(t("หยุดไม่สำเร็จ: {message}", { message: error.message }), "error");
    }
  });

  document.addEventListener("click", (event) => {
    if (!event.target.closest(".menu-wrap")) closeMenus();
    const action = event.target.closest("[data-action]");
    if (action) {
      if (action.dataset.action === "preview") {
        if (window.PARPreview) window.PARPreview.open();
      } else if (action.dataset.action === "voice") {
        openVoiceModal();
      } else if (action.dataset.action === "files") {
        if (window.PARWorkspace && typeof window.PARWorkspace.open === "function") {
          window.PARWorkspace.open("files");
        }
      }
      return;
    }
    const target = event.target.closest("[data-prompt]");
    if (target) {
      $("#prompt").value = t(target.dataset.prompt);
      $("#composer").requestSubmit();
    }
  });

  document.addEventListener("click", async (event) => {
    const codeBtn = event.target.closest
      ? event.target.closest(".code-copy")
      : null;
    if (!codeBtn) return;
    const codeEl = codeBtn.closest(".code-block")?.querySelector("code");
    if (!codeEl) return;
    try {
      await navigator.clipboard.writeText(codeEl.textContent || "");
      codeBtn.textContent = "✓";
    } catch {
      codeBtn.textContent = "✕";
    }
    window.setTimeout(() => {
      if (codeBtn.isConnected) codeBtn.textContent = "⧉";
    }, 1200);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    closePromptModal();
    closeSettingsModal();
    closeChannelModal();
    closeVoiceModal();
    closeMenus();
    closeApprovals();
    if (window.PARPreview) window.PARPreview.close();
    if (window.PARFiles) window.PARFiles.close();
    if (window.PARWorkspace) window.PARWorkspace.close();
    if (window.innerWidth < 900) closeSidebar();
  });

  window.addEventListener("resize", () => {
    if (window.innerWidth >= 900) {
      document.body.classList.add("sidebar-open");
    }
    syncBackdrop();
    if (getAutoFollow()) scrollChat();
  });

  $("#composer").addEventListener("submit", (event) => {
    event.preventDefault();
    const prompt = $("#prompt").value;
    $("#prompt").value = "";
    autoGrow($("#prompt"));
    submitPrompt(prompt);
  });

  $("#prompt").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      $("#composer").requestSubmit();
    }
  });

  $("#prompt").addEventListener("input", (event) => autoGrow(event.target));
  $("#new-session").addEventListener("click", newSession);
  $("#refresh-sessions").addEventListener("click", () => loadSessions());

  $("#prompt-open").addEventListener("click", openPromptModal);
  $("#prompt-close").addEventListener("click", closePromptModal);
  $("#prompt-reload").addEventListener("click", () => {
    loadPromptFiles().catch((error) => {
      $("#prompt-meta").textContent = t("โหลดไม่ได้: {message}", {
        message: error.message,
      });
    });
  });
  $("#prompt-save").addEventListener("click", savePromptFile);
  $("#prompt-editor").addEventListener("input", promptMeta);
  for (const tab of document.querySelectorAll(".prompt-tab")) {
    tab.addEventListener("click", () => selectPromptFile(tab.dataset.file));
  }
  $("#prompt-modal").addEventListener("click", (event) => {
    if (event.target === $("#prompt-modal")) closePromptModal();
  });
  $("#max-steps").addEventListener("change", (event) => {
    const clamped = clampSteps(event.target.value);
    event.target.value = clamped;
    savePref("maxSteps", clamped);
  });
  $("#enable-mesh").addEventListener("change", (event) => {
    savePref("mesh", event.target.checked);
  });
  $("#voice-enabled").addEventListener("change", (event) => {
    saveVoiceSetting({ enabled: event.target.checked });
  });
  $("#voice-gender").addEventListener("change", (event) => {
    saveVoiceSetting({ gender: event.target.value });
  });
  $("#voice-engine").addEventListener("change", (event) => {
    saveVoiceSetting({ engine: event.target.value });
  });
  $("#voice-whatsapp-reply").addEventListener("change", (event) => {
    saveVoiceSetting({ whatsapp_reply: event.target.value });
  });
  $("#voice-wake-enabled").addEventListener("change", (event) => {
    voice.setWakeConfig({ enabled: event.target.checked });
  });
  $("#voice-settings-open").addEventListener("click", openVoiceModal);
  $("#voice-back").addEventListener("click", () => {
    closeVoiceModal();
    $("#voice-settings-open")?.focus({ preventScroll: true });
  });
  $("#whatsapp-open").addEventListener("click", openChannelModal);
  $("#channel-back").addEventListener("click", () => {
    closeChannelModal();
    $("#whatsapp-open")?.focus({ preventScroll: true });
  });
  $("#voice-rate").addEventListener("input", updateVoiceLabels);
  $("#voice-rate").addEventListener("change", (event) => {
    saveVoiceSetting({ rate: Number(event.target.value) });
  });
  $("#voice-pitch").addEventListener("input", updateVoiceLabels);
  $("#voice-pitch").addEventListener("change", (event) => {
    saveVoiceSetting({ pitch: Number(event.target.value) });
  });
  $("#voice-test-btn").addEventListener("click", () => {
    voice.beginThinking();
    voice.finish(t("สวัสดีครับ ทดสอบความเร็วและโทนเสียงพูดครับ"));
  });
  $("#voice-reset-btn").addEventListener("click", () => {
    saveVoiceSetting({ reset: true });
    voice.setWakeConfig({ enabled: false, words: "cupid, คิวปิด" });
  });
  $("#voice-wake-word").addEventListener("change", (event) => {
    voice.setWakeConfig({ words: event.target.value });
  });
}

// Re-render dynamic chrome after a language switch. Static markup is handled
// by PARI18n.apply(); each module re-renders its own list.
function refreshLocale() {
  if (!state.busy) setStatus(t("พร้อม"), "idle");
  const toolList = $("#tool-list");
  if (toolList && window.PARI18n) window.PARI18n.apply(toolList);
  loadApprovals().catch(() => {});
  if (document.querySelector("#chat .welcome")) {
    $("#chat").replaceChildren(buildWelcome());
  }
  updateVoiceLabels();
}

// Live version badge: prefer the backend's VERSION file via /api/health;
// the static "v0.6.0" in index.html is only the fallback before auth/backend.
async function refreshVersionBadge() {
  const labels = document.querySelectorAll("[data-app-version], #app-version-label");
  if (!labels.length) return;
  try {
    const health = await (await api("/api/health")).json();
    if (health && health.version) {
      for (const label of labels) label.textContent = `NoneIT v${health.version}`;
    }
  } catch {
    /* keep the static fallback */
  }
}

async function init() {
  actions.loadSessions = loadSessions;
  actions.loadApprovals = loadApprovals;
  actions.cancelActiveTurn = async () => {
    if (!state.sessionId) return { cancelled: false };
    return cancelSharedSession(state.sessionId);
  };
  actions.openSession = openSession;
  actions.buildWelcome = buildWelcome;
  actions.renderHistory = renderHistory;
  actions.onSharedActiveTurn = (snapshot) => {
    if (snapshot && snapshot.active_turn) setBusy(true);
    updateStopButton();
  };
  setSharedHandler(handleSharedEvent);
  document.addEventListener("par:shared-busy", updateStopButton);
  document.addEventListener("par:shared-busy", () => {
    if (!state.busy) updateStopButton();
  });

  voice.onTranscript = (text) => {
    submitPrompt(text).catch(() => voice.abort());
    if (!state.busy) voice.abort();
  };
  voice.onNotice = (message) => setStatus(message, "error");

  document.addEventListener("par:langchange", refreshLocale);

  bind();
  initAuth();
  applyPrefs();
  syncBackdrop();
  refreshVersionBadge();
  setStatus(t("พร้อม"), "idle");
  const authState = await checkAuthStatus();
  if (authState.auth_required && !authState.authenticated) {
    await openLoginModal("");
  }
  startGlobalStream(handleGlobalEvent);

  window.PARComposer.init({ fetchJson: api });
  // Boot providers_ui.js after auth is confirmed (avoids pre-login 401s)
  if (window.PARProvidersUI && window.PARProvidersUI.init) {
    window.PARProvidersUI.init(false).catch(() => {});
  }
  window.renderMarkdownSimple = renderMarkdown;
  if (window.PARFiles) window.PARFiles.init();
  if (window.PARWorkspacePicker) {
    window.PARWorkspacePicker.init({
      getSessionId: () => state.sessionId,
      ensureSessionId: () => {
        if (!state.sessionId) {
          state.sessionId = `s-${Date.now().toString(36)}`;
          $("#session-id-label").textContent = state.sessionId;
          rememberSession(state.sessionId);
        }
        return state.sessionId;
      },
    });
    window.PARWorkspacePicker.onWorkspaceChange((detail) => {
      if (detail.reason === "saved" || detail.reason === "reset") {
        loadSessions().catch(() => {});
      }
    });
  }
  window.PARApp = { submitPrompt, openApprovals, closeApprovals };
  if (window.PARPreview) window.PARPreview.init();
  if (window.PARPreviewApp) window.PARPreviewApp.init();
  if (window.PARBrowser) window.PARBrowser.init();
  if (window.PARTerminal) window.PARTerminal.init();
  if (window.PARTraces) window.PARTraces.init({ fetchJson: api });
  if (window.PARChannels) window.PARChannels.init({ fetchJson: api });
  if (window.PARSettingsNodes) window.PARSettingsNodes.init({ fetchJson: api });
  if (window.PARScheduler) window.PARScheduler.init({ fetchJson: api });
  if (window.PARWorkspace) window.PARWorkspace.init();

  await Promise.all([
    loadModels(),
    loadTools(),
    loadSessions(),
    loadApprovals(),
    loadVoiceSettings(),
    loadApprovalSettings(),
    voice.loadSettings(),
  ]);
  await restoreLastSession();
  autoGrow($("#prompt"));
  updateScrollHint();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
