/* Tools menu, model loading, voice preferences, and System prompt modal. */
import { $, api, closeMenus, el, setStatus, state, t } from "./core.js";
import voice from "./voice.js";

const RISK_LABEL = {
  read_only: "อ่านอย่างเดียว",
  write: "เขียนไฟล์",
  dangerous: "อันตราย",
};

// ---------------------------------------------------------------- tools

export function renderTools(payload) {
  const info =
    payload.tool_info ||
    (payload.tools || []).map((name) => ({
      name,
      description: "",
      risk_level: "read_only",
    }));

  state.tools = info;
  const list = $("#tool-list");
  list.replaceChildren();
  $("#tool-count").textContent = String(info.length);

  for (const tool of info) {
    const item = el("label", "tool-item");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = tool.name;
    // Dangerous shell access stays opt-in; everything else is on by default.
    input.checked = tool.risk_level !== "dangerous";
    item.appendChild(input);

    const meta = el("span");
    meta.appendChild(el("span", "tool-name", tool.name));
    if (tool.description) {
      meta.appendChild(el("span", "tool-desc", tool.description));
    }
    // data-i18n lets a language switch retranslate the badge without
    // re-rendering the list (which would reset the user's checkboxes).
    const riskKey = RISK_LABEL[tool.risk_level] || tool.risk_level;
    const risk = el("span", `risk ${tool.risk_level}`, t(riskKey));
    risk.dataset.i18n = riskKey;
    meta.appendChild(risk);
    item.appendChild(meta);
    list.appendChild(item);
  }
}

export async function loadTools() {
  try {
    const response = await api("/api/agent/tools");
    renderTools(await response.json());
  } catch (error) {
    $("#tool-list").replaceChildren(
      el(
        "p",
        "empty",
        t("โหลดเครื่องมือไม่ได้: {message}", { message: error.message })
      )
    );
  }
}

export async function loadModels() {
  try {
    const response = await api("/api/agent/models");
    window.PARComposer.setModels(await response.json());
  } catch {
    window.PARComposer.setModels({ default_model: "", models: [] });
  }
}

export function checkedToolNames() {
  return Array.from(
    document.querySelectorAll("#tool-list input[type=checkbox]:checked")
  ).map((input) => input.value);
}

// Send the unchecked (opted-out) tools, not the checked list: an allow-list
// goes stale when the backend registers new built-in tools, while a
// deny-list keeps newly added tools enabled by default.
export function uncheckedToolNames() {
  return Array.from(
    document.querySelectorAll("#tool-list input[type=checkbox]:not(:checked)")
  ).map((input) => input.value);
}

export function hasToolList() {
  return document.querySelector("#tool-list input[type=checkbox]") !== null;
}

// ------------------------------------------------------------ prompt files

const promptState = {
  file: null,
  content: {},
  maxChars: 8000,
  dirty: {},
};

export function promptMeta() {
  const text = $("#prompt-editor") ? $("#prompt-editor").value : "";
  const limit = promptState.maxChars || 8000;
  const mark = promptState.dirty[promptState.file] ? " · ยังไม่บันทึก" : "";
  $("#prompt-meta").textContent = t("{len} / {limit} ตัวอักษร{mark}", {
    len: text.length,
    limit,
    mark: mark ? t(mark) : "",
  });
}

export function selectPromptFile(name) {
  const editor = $("#prompt-editor");
  if (!editor) return;
  if (name === promptState.file) return;
  const previous = promptState.file;
  if (previous && editor.value !== promptState.content[previous]) {
    promptState.content[previous] = editor.value;
    promptState.dirty[previous] = true;
  }
  promptState.file = name;
  editor.value = promptState.content[name] || "";
  for (const tab of document.querySelectorAll(".prompt-tab")) {
    const active = tab.dataset.file === name;
    tab.classList.toggle("is-active", active);
    tab.setAttribute("aria-selected", String(active));
  }
  promptMeta();
}

export function closePromptModal() {
  const modal = $("#prompt-modal");
  if (!modal || modal.hidden) return;
  modal.hidden = true;
  document.body.classList.remove("modal-open");
}

export async function loadPromptFiles() {
  $("#prompt-meta").textContent = t("กำลังโหลด...");
  const response = await api("/api/agent/prompt");
  const data = await response.json();
  const keep = promptState.file || "SOUL.md";
  promptState.maxChars = data.max_chars || 8000;
  promptState.content = data.content || {};
  promptState.dirty = {};
  promptState.file = null;
  selectPromptFile(keep);
}

export async function openPromptModal() {
  closeMenus();
  closeSettingsModal();
  const modal = $("#prompt-modal");
  if (!modal) return;
  modal.hidden = false;
  document.body.classList.add("modal-open");
  try {
    await loadPromptFiles();
  } catch (error) {
    $("#prompt-meta").textContent = t("โหลดไม่ได้: {message}", {
      message: error.message,
    });
  }
}

export async function savePromptFile() {
  const editor = $("#prompt-editor");
  const button = $("#prompt-save");
  const file = promptState.file;
  const content = editor.value;
  button.disabled = true;
  $("#prompt-meta").textContent = t("กำลังบันทึก...");
  try {
    const response = await api("/api/agent/prompt", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file, content }),
    });
    const data = await response.json();
    promptState.content[file] = content;
    promptState.dirty[file] = false;
    promptState.maxChars = data.max_chars || promptState.maxChars;
    promptMeta();
    $("#prompt-meta").textContent = t("บันทึก {file} แล้ว · มีผลกับ run ถัดไป", {
      file,
    });
  } catch (error) {
    $("#prompt-meta").textContent = t("บันทึกไม่ได้: {message}", {
      message: error.message,
    });
  } finally {
    button.disabled = false;
  }
}

// --------------------------------------------------------- voice settings

export function applyVoiceSettings(data) {
  if (!data) return;
  const enabled = $("#voice-enabled");
  const gender = $("#voice-gender");
  const engine = $("#voice-engine");
  const waReply = $("#voice-whatsapp-reply");
  const rate = $("#voice-rate");
  const pitch = $("#voice-pitch");
  const wakeEnabled = $("#voice-wake-enabled");
  const wakeWord = $("#voice-wake-word");
  if (enabled) enabled.checked = data.enabled !== false;
  if (gender && data.gender) gender.value = data.gender;
  if (engine && data.engine) engine.value = data.engine;
  if (waReply && data.whatsapp_reply) waReply.value = data.whatsapp_reply;
  if (rate && typeof data.rate === "number") rate.value = String(data.rate);
  if (pitch && typeof data.pitch === "number") pitch.value = String(data.pitch);
  if (wakeEnabled) wakeEnabled.checked = Boolean(voice.wakeEnabled);
  if (wakeWord) wakeWord.value = voice.wakeWordsRaw || "cupid, คิวปิด";
  updateVoiceLabels();
}

export function updateVoiceLabels() {
  const rate = Number($("#voice-rate")?.value || 1);
  const pitch = Number($("#voice-pitch")?.value || 1);
  const rateLabel = $("#voice-rate-val");
  const pitchLabel = $("#voice-pitch-val");
  if (rateLabel) rateLabel.textContent = `${rate.toFixed(2)}x`;
  if (pitchLabel) {
    const tone = pitch <= 0.85 ? "ทุ้มต่ำ" : pitch >= 1.15 ? "แหลมใส" : "ปกติ";
    pitchLabel.textContent = t("{pitch}x · {tone}", {
      pitch: pitch.toFixed(2),
      tone: t(tone),
    });
  }
}

function setChannelsView(view) {
  const home = $("#channels-home");
  const voiceView = $("#voice-settings-view");
  const channelView = $("#channel-settings-view");
  if (!home || !voiceView || !channelView) return;
  const showVoice = view === "voice";
  const showChannel = view === "channel";
  home.hidden = showVoice || showChannel;
  voiceView.hidden = !showVoice;
  channelView.hidden = !showChannel;
  if (!showChannel) window.PARChannels?.close?.();
}

export function openChannelModal() {
  closeMenus();
  openSettingsModal("channels");
  setChannelsView("channel");
  window.PARChannels?.open?.();
  $("#channel-back")?.focus({ preventScroll: true });
}

export function closeChannelModal() {
  setChannelsView("home");
}

export function openVoiceModal() {
  closeMenus();
  openSettingsModal("channels");
  setChannelsView("voice");
  loadVoiceSettings();
  $("#voice-back")?.focus({ preventScroll: true });
}

export function closeVoiceModal() {
  setChannelsView("home");
}

export async function loadVoiceSettings() {
  try {
    const response = await api("/api/settings/voice");
    const data = await response.json();
    applyVoiceSettings(data);
    voice.applySettings(data);
  } catch {
    // Keep existing UI state if settings endpoint is temporarily unreachable.
  }
}

export async function saveVoiceSetting(patch) {
  try {
    const response = await api("/api/settings/voice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    const data = await response.json();
    applyVoiceSettings(data);
    voice.applySettings(data);
  } catch (error) {
    setStatus(t("บันทึกค่าเสียงไม่ได้: {message}", { message: error.message }), "error");
    loadVoiceSettings();
  }
}

// ------------------------------------------------------ approval mode

const APPROVAL_MODE_NOTES = {
  ask: "ถามยืนยันก่อนแก้ไขไฟล์หรือรันคำสั่ง",
  auto_write: "เขียนไฟล์อัตโนมัติ · ยังถามก่อนรันคำสั่ง shell/remote",
  autopilot: "Auto-pilot: รันคำสั่งและแก้ไฟล์ทั้งหมดโดยไม่ถามยืนยัน",
};

export function applyApprovalSettings(data) {
  if (!data || !data.mode) return;
  state.approvalMode = data.mode;
  const select = $("#approval-mode");
  if (select) select.value = data.mode;
  for (const card of document.querySelectorAll("[data-approval-mode]")) {
    const active = card.dataset.approvalMode === data.mode;
    card.classList.toggle("is-active", active);
    card.setAttribute("aria-checked", String(active));
  }
  const note = $("#approval-mode-note");
  if (note) {
    const key = APPROVAL_MODE_NOTES[data.mode] || APPROVAL_MODE_NOTES.ask;
    note.dataset.i18n = key;
    note.textContent = t(key);
    note.classList.toggle("is-warn", data.mode === "autopilot");
  }
}

let lastSettingsTrigger = null;

function loadSkillsStudio() {
  const start = () => {
    if (window.PARSkills && typeof window.PARSkills.load === "function") {
      window.PARSkills.load();
    }
  };
  if (window.PARSkills) {
    start();
    return;
  }
  const existing = document.querySelector("script[data-par-skills-js]");
  if (existing) {
    existing.addEventListener("load", start, { once: true });
    return;
  }
  const script = document.createElement("script");
  script.src = "/ui/js/skills.js";
  script.dataset.parSkillsJs = "1";
  script.addEventListener("load", start, { once: true });
  document.body.appendChild(script);
}

function loadCommandsPanel() {
  if (window.PARCommands && typeof window.PARCommands.load === "function") {
    window.PARCommands.load();
  }
}

export function selectSettingsTab(tabId, { showDetail = true } = {}) {
  for (const tab of document.querySelectorAll("[data-settings-tab]")) {
    const active = tab.dataset.settingsTab === tabId;
    tab.classList.toggle("is-active", active);
    tab.setAttribute("aria-selected", String(active));
  }
  for (const pane of document.querySelectorAll("[data-settings-pane]")) {
    pane.hidden = pane.dataset.settingsPane !== tabId;
  }
  if (tabId === "channels") setChannelsView("home");
  document.querySelector(".settings-modal-card")?.classList.toggle("is-detail", showDetail);
  if (tabId === "skills") {
    loadSkillsStudio();
    return;
  }
  if (tabId === "commands") {
    loadCommandsPanel();
    return;
  }
  document.dispatchEvent(new CustomEvent("par:settingstab", { detail: { tabId, tab: tabId } }));
  if (window.PARSettingsExtra && typeof window.PARSettingsExtra.load === "function") {
    window.PARSettingsExtra.load(tabId);
  }
}

function setBackgroundInert(modal, on) {
  for (const el of modal.parentElement.children) {
    if (el === modal) continue;
    if (on) {
      el.setAttribute("inert", "");
      el.setAttribute("aria-hidden", "true");
    } else {
      el.removeAttribute("inert");
      el.removeAttribute("aria-hidden");
    }
  }
}

export function openSettingsModal(tabId = null) {
  closeMenus();
  const modal = $("#settings-modal");
  if (!modal) return;
  const active = document.activeElement;
  if (active && typeof active.blur === "function" && !modal.contains(active)) {
    lastSettingsTrigger = active;
    active.blur();
  }
  const effectiveTabId =
    tabId ||
    modal.querySelector("[data-settings-tab].is-active")?.dataset.settingsTab ||
    "general";
  selectSettingsTab(effectiveTabId, { showDetail: Boolean(tabId) });
  modal.hidden = false;
  setBackgroundInert(modal, true);
  $("#settings-btn")?.setAttribute("aria-expanded", "true");
  document.body.classList.add("modal-open");
  const focusTarget =
    modal.querySelector(".settings-tab.is-active") || $("#settings-close");
  if (focusTarget && typeof focusTarget.focus === "function") {
    focusTarget.focus({ preventScroll: true });
  }
  loadVoiceSettings();
  loadApprovalSettings();
}

export function closeSettingsModal() {
  const modal = $("#settings-modal");
  if (!modal || modal.hidden) return;
  setBackgroundInert(modal, false);
  modal.hidden = true;
  $("#settings-btn")?.setAttribute("aria-expanded", "false");
  document.body.classList.remove("modal-open");
  if (
    lastSettingsTrigger &&
    lastSettingsTrigger.isConnected &&
    typeof lastSettingsTrigger.focus === "function"
  ) {
    lastSettingsTrigger.focus({ preventScroll: true });
  }
  lastSettingsTrigger = null;
}

export async function loadApprovalSettings() {
  try {
    const response = await api("/api/settings/approval");
    applyApprovalSettings(await response.json());
  } catch {
    // Keep existing UI state if endpoint is temporarily unreachable.
  }
}

export async function saveApprovalSetting(mode) {
  try {
    const response = await api("/api/settings/approval", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const data = await response.json();
    applyApprovalSettings(data);
    return data;
  } catch (error) {
    setStatus(t("บันทึกโหมดอนุมัติไม่ได้: {message}", { message: error.message }), "error");
    loadApprovalSettings();
    return null;
  }
}
