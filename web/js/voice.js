/* Web voice chat: speech recognition (STT) + sentence-chunked speech synthesis.
 * ES module, no build step, no CDN.
 *
 * Flow: mic button -> SpeechRecognition (th-TH) -> transcript goes to the normal
 * composer submit. While the run streams, complete sentences are queued and read
 * aloud; clicking the button during speech stops it and cancels the active run.
 */

import { actions, t } from "./core.js";
import { TtsMethods } from "./voice_tts.js";
import { RecognitionMethods } from "./voice_recognition.js";

const SETTINGS_URL = "/api/settings/voice";
const TTS_URL = "/api/voice/tts";
// Older builds hid the mic for good after a permission denial; clear that flag
// so anyone who already hit it gets the button back on the next load.
const LEGACY_MIC_HIDDEN_KEY = "par_voice_mic_hidden";
const WAKE_PREFS_KEY = "par_voice_wake";

import {
  VoiceState,
  MIN_CHUNK,
  MAX_CHUNK,
  labels,
  parseWakeWords,
  extractAfterWakeWord,
  stripMarkdown,
  Chunker,
  DEFAULT_WAKE_WORDS,
  sttClass,
  authHeaders,
} from "./voice_text.js";
export {
  VoiceState,
  parseWakeWords,
  extractAfterWakeWord,
  stripMarkdown,
  Chunker,
} from "./voice_text.js";
const NO_SPEECH_MS = 10000;
const ERROR_RESET_MS = 5000;
const LIVE_RESUME_MS = 250;
const FALLBACK_NOTICE_MS = 4500;

class VoiceController extends EventTarget {
  constructor() {
    super();
    this.state = VoiceState.IDLE;
    this.enabled = true;
    this.gender = "female";
    this.rate = 1.0;
    this.pitch = 1.0;
    this.supportedStt = Boolean(sttClass());
    this.supportedTts = "speechSynthesis" in window;
    this.engine = "browser";
    this.ttsAudio = null;
    this.ttsAbort = null;
    this.runId = null;
    this.streaming = false;
    this.sawTokens = false;
    this.mutedRun = false;
    this.chunker = new Chunker();
    this.queue = [];
    this.speaking = false;
    this.voice = null;
    this.recognition = null;
    this.listening = false;
    this.noSpeechTimer = null;
    this.errorTimer = null;
    this.liveResumeTimer = null;
    this.standbyTimer = null;
    this.voiceTurn = false;
    this.liveMode = false;
    this.wakeEnabled = false;
    this.resumeAfterCancel = false;
    this.interruptTimer = null;
    // Shared sessions broadcast every turn to every open client. Only the
    // client that started the turn may speak it, or two devices answer at once.
    this.turnIsMine = true;
    this.wakeWordsRaw = DEFAULT_WAKE_WORDS;
    this.wakeWords = parseWakeWords(DEFAULT_WAKE_WORDS);
    this.button = null;
    this.liveButton = null;
    this.label = null;
    this.onTranscript = null;
    this.onNotice = null;
    this.noticeTimer = null;
    this.noticeRestore = null;
  }

  // ------------------------------------------------------------- lifecycle

  init() {
    this.button = document.querySelector("#voice-btn");
    this.liveButton = document.querySelector("#voice-live-btn");
    if (!this.button) return;
    try {
      localStorage.removeItem(LEGACY_MIC_HIDDEN_KEY);
      const savedWake = JSON.parse(localStorage.getItem(WAKE_PREFS_KEY) || "null");
      if (savedWake) {
        this.wakeEnabled = Boolean(savedWake.enabled);
        if (savedWake.words) {
          this.wakeWordsRaw = savedWake.words;
          this.wakeWords = parseWakeWords(savedWake.words);
        }
      }
    } catch (error) {
      // Storage can be blocked; the button still works without it.
    }
    this.label = this.button.querySelector(".voice-label");
    this.button.addEventListener("click", () => this.toggle());
    if (this.liveButton) {
      this.liveButton.addEventListener("click", () => this.setLiveMode(!this.liveMode));
    }
    if (this.supportedTts && window.speechSynthesis.addEventListener) {
      window.speechSynthesis.addEventListener("voiceschanged", () => {
        this.voice = null;
      });
    }
    this.applyButton();
    window.addEventListener("focus", () => this.loadSettings());
    // Wake word is stored across reloads, but the browser only lets the
    // microphone start from a user gesture; resume standby on the first input.
    const resumeWake = () => {
      document.removeEventListener("pointerdown", resumeWake, true);
      document.removeEventListener("keydown", resumeWake, true);
      if (this.wakeEnabled && this.state === VoiceState.IDLE && !this.liveMode) {
        this.startStandby();
      }
    };
    document.addEventListener("pointerdown", resumeWake, true);
    document.addEventListener("keydown", resumeWake, true);
  }

  setWakeConfig({ enabled, words } = {}) {
    if (typeof enabled === "boolean") this.wakeEnabled = enabled;
    if (typeof words === "string") {
      this.wakeWordsRaw = words.trim() || DEFAULT_WAKE_WORDS;
      this.wakeWords = parseWakeWords(this.wakeWordsRaw);
    }
    try {
      localStorage.setItem(
        WAKE_PREFS_KEY,
        JSON.stringify({ enabled: this.wakeEnabled, words: this.wakeWordsRaw })
      );
    } catch {
      // Ignore storage errors.
    }
    if (!this.wakeEnabled && this.state === VoiceState.STANDBY) {
      this.stopListening();
      this.setState(VoiceState.IDLE);
    } else if (this.wakeEnabled && this.state === VoiceState.IDLE && !this.liveMode) {
      this.startStandby();
    }
  }

  setLiveMode(active) {
    const next = Boolean(active);
    if (next === this.liveMode) return;
    this.liveMode = next;
    window.clearTimeout(this.liveResumeTimer);
    this.liveResumeTimer = null;
    this.applyButton();
    if (this.liveMode) {
      this.startListening();
      return;
    }
    this.stopListening();
    this.stopSpeech();
    if (this.wakeEnabled) this.startStandby();
    else this.setState(VoiceState.IDLE);
  }

  scheduleLiveListen() {
    window.clearTimeout(this.liveResumeTimer);
    this.liveResumeTimer = window.setTimeout(() => {
      this.liveResumeTimer = null;
      if (this.liveMode && this.enabled && !this.streaming && !this.speaking) {
        this.startListening();
      }
    }, LIVE_RESUME_MS);
  }

  applySettings(data) {
    if (!data) return;
    this.enabled = data.enabled !== false;
    const nextGender = data.gender === "male" ? "male" : "female";
    if (nextGender !== this.gender) this.voice = null;
    this.gender = nextGender;
    this.engine = data.engine === "server" ? "server" : "browser";
    if (typeof data.rate === "number" && Number.isFinite(data.rate)) {
      this.rate = Math.max(0.6, Math.min(1.6, data.rate));
    }
    if (typeof data.pitch === "number" && Number.isFinite(data.pitch)) {
      this.pitch = Math.max(0.65, Math.min(1.35, data.pitch));
    }
    if (!this.enabled) {
      this.stopListening();
      this.stopSpeech();
    }
    this.applyButton();
  }

  async loadSettings() {
    const authModal = document.querySelector("#auth-modal");
    if (authModal && !authModal.hidden) return;
    try {
      const response = await fetch(SETTINGS_URL, {
        credentials: "same-origin",
        headers: authHeaders(),
      });
      if (response.ok) {
        this.applySettings(await response.json());
        return;
      }
    } catch (error) {
      // Keep the defaults; voice simply stays on.
    }
    this.applyButton();
  }

  setState(state, detail) {
    this.state = state;
    this.stateDetail = state === VoiceState.ERROR ? detail || null : null;
    window.clearTimeout(this.errorTimer);
    this.errorTimer = null;
    if (state === VoiceState.ERROR) {
      // Let the mic drop back to idle so one failure does not strand the loop.
      this.errorTimer = window.setTimeout(() => {
        if (this.state === VoiceState.ERROR) this.setState(VoiceState.IDLE);
      }, ERROR_RESET_MS);
    }
    this.applyButton();
  }

  applyButton() {
    const button = this.button;
    const hidden = !this.enabled || !this.supportedStt;
    if (this.liveButton) {
      this.liveButton.hidden = hidden;
      this.liveButton.classList.toggle("is-live", this.liveMode);
      this.liveButton.setAttribute("aria-pressed", String(this.liveMode));
      const dotText = this.liveButton.querySelector(".live-label");
      if (dotText) dotText.textContent = this.liveMode ? "Live ON" : "Live";
    }
    if (!button) return;
    button.hidden = hidden;
    if (hidden) return;

    const all = labels();
    const info = all[this.state] || all[VoiceState.IDLE];
    const label = info.text ? `${info.icon} ${info.text}` : info.icon;
    button.dataset.state = this.state;
    button.disabled = false;
    button.setAttribute("aria-label", label);
    button.setAttribute(
      "aria-pressed",
      String(this.state === VoiceState.LISTENING || this.state === VoiceState.STANDBY)
    );
    button.title = this.stateDetail || info.hint;
    if (this.label) this.label.textContent = label;
  }

  notify(message, options = {}) {
    if (options && options.kind === "info") {
      this.showFallbackNotice(message, options.autoDismissMs || FALLBACK_NOTICE_MS);
      return;
    }
    if (typeof this.onNotice === "function") this.onNotice(message);
  }

  /** Calm, auto-dismissing pill for graceful switches such as browser voice. */
  showFallbackNotice(fullMessage, duration) {
    const status = document.querySelector("#status");
    if (!status) return;
    if (!this.noticeRestore) {
      this.noticeRestore = {
        textContent: status.textContent,
        className: status.className,
        title: status.getAttribute("title"),
      };
    }
    const lang =
      window.PARI18n && typeof window.PARI18n.getLang === "function"
        ? window.PARI18n.getLang()
        : document.documentElement.lang || "th";
    const isEnglish = String(lang).toLowerCase().startsWith("en");
    const label = isEnglish ? "Using browser voice" : "ใช้เสียงเบราว์เซอร์";
    const tooltip = isEnglish
      ? "Server audio unavailable — switched to browser voice automatically"
      : "สลับมาใช้ระบบเสียงของเบราว์เซอร์อัตโนมัติ";
    window.clearTimeout(this.noticeTimer);
    status.textContent = label;
    status.classList.add("info");
    status.title = tooltip;
    status.setAttribute("aria-live", "polite");
    this.noticeTimer = window.setTimeout(() => {
      this.noticeTimer = null;
      const restore = this.noticeRestore;
      this.noticeRestore = null;
      if (!status.classList.contains("info") || status.textContent !== label) return;
      if (restore) {
        status.textContent = restore.textContent;
        status.className = restore.className;
        if (restore.title === null) status.removeAttribute("title");
        else status.title = restore.title;
      } else {
        status.classList.remove("info");
      }
    }, duration);
  }

  isActive() {
    return (
      this.state === VoiceState.LISTENING ||
      this.state === VoiceState.THINKING ||
      this.state === VoiceState.SPEAKING
    );
  }

  canInterrupt() {
    return this.state === VoiceState.THINKING || this.state === VoiceState.SPEAKING;
  }

  /** True once per spoken transcript: marks the next run as a voice turn. */
  takeVoiceTurn() {
    const wasVoice = this.voiceTurn;
    this.voiceTurn = false;
    return wasVoice;
  }

  toggle() {
    if (this.state === VoiceState.LISTENING) {
      this.stopListening();
      if (this.liveMode) this.setLiveMode(false);
      else if (this.wakeEnabled) this.startStandby();
      else this.setState(VoiceState.IDLE);
      return;
    }
    if (this.state === VoiceState.SPEAKING) {
      this.mutedRun = true;
      this.stopSpeech();
      this.cancelRun();
      if (this.liveMode) {
        this.startListening();
      } else if (this.wakeEnabled) {
        this.startStandby();
      } else {
        this.setState(VoiceState.IDLE);
      }
      return;
    }
    if (this.state === VoiceState.THINKING) {
      this.interruptRun();
      return;
    }
    this.startListening();
  }


  // ------------------------------------------------------------- run hooks

  async cancelRun(runId = this.runId) {
    if (runId && this.runId === runId) this.runId = null;
    if (typeof actions.cancelActiveTurn === "function") {
      try {
        await actions.cancelActiveTurn();
      } catch {
        /* the shared turn reports its own error path */
      }
      return;
    }
    if (!runId) return;
    try {
      await fetch(`/api/agent/runs/${encodeURIComponent(runId)}/cancel`, {
        method: "POST",
        credentials: "same-origin",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: "{}",
      });
    } catch (error) {
      // The run may already have finished - cancellation is best effort.
    }
  }

  /** Mic pressed while the agent is working: stop it and listen again. */
  async interruptRun() {
    if (this.state !== VoiceState.THINKING) return;
    const runId = this.runId;
    this.stopSpeech();
    this.mutedRun = true;
    this.resumeAfterCancel = true;
    this.streaming = false;
    this.sawTokens = false;
    this.chunker.reset();
    this.setState(VoiceState.IDLE);
    await this.cancelRun(runId);
    // The cancelled event normally resumes us; this is the safety net when
    // the run already ended and no event will arrive.
    window.clearTimeout(this.interruptTimer);
    this.interruptTimer = window.setTimeout(
      () => this.resumeAfterInterrupt(),
      600
    );
  }

  resumeAfterInterrupt() {
    if (!this.resumeAfterCancel) return;
    this.resumeAfterCancel = false;
    window.clearTimeout(this.interruptTimer);
    this.interruptTimer = null;
    if (!this.enabled || !this.supportedStt) {
      this.setState(VoiceState.IDLE);
      return;
    }
    if (this.liveMode) this.startListening();
    else if (this.wakeEnabled) this.startStandby();
    else this.startListening();
  }

  beginThinking() {
    window.clearTimeout(this.interruptTimer);
    this.interruptTimer = null;
    this.resumeAfterCancel = false;
    this.turnIsMine = true;
    this.stopListening();
    this.stopSpeech();
    this.streaming = true;
    this.sawTokens = false;
    this.mutedRun = false;
    this.runId = null;
    this.chunker.reset();
    this.setState(VoiceState.THINKING);
  }

  setRunId(runId) {
    if (runId) this.runId = runId;
  }

  /** Shared turn ownership: a turn started elsewhere must stay silent here. */
  setTurnOwner(isMine) {
    const next = Boolean(isMine);
    if (next === this.turnIsMine) return;
    this.turnIsMine = next;
    if (!next) {
      this.queue = [];
      this.stopSpeech();
    }
  }

  feedToken(text) {
    if (!this.streaming || !text) return;
    this.sawTokens = true;
    for (const sentence of this.chunker.push(text)) this.enqueue(sentence);
  }

  finish(answer) {
    this.streaming = false;
    this.runId = null;
    if (!this.sawTokens && answer) this.chunker.push(answer);
    this.sawTokens = false;
    for (const sentence of this.chunker.flush()) this.enqueue(sentence);
    this.chunker.reset();
    if (!this.speaking && !this.queue.length) {
      // A newer listening session (barge-in) owns the state now.
      if (
        this.state === VoiceState.LISTENING ||
        this.state === VoiceState.STANDBY
      ) {
        return;
      }
      this.setState(VoiceState.IDLE);
      if (this.liveMode && !this.mutedRun && this.enabled) {
        this.scheduleLiveListen();
      } else if (this.wakeEnabled && this.enabled) {
        this.startStandby();
      }
    }
  }

  pauseForTool() {
    this.stopSpeech();
    if (this.state === VoiceState.SPEAKING) this.setState(VoiceState.THINKING);
  }

  abort() {
    this.streaming = false;
    this.runId = null;
    this.sawTokens = false;
    this.chunker.reset();
    this.stopSpeech();
    this.stopListening();
    this.setState(VoiceState.IDLE);
    if (this.resumeAfterCancel) this.resumeAfterInterrupt();
  }
}

const mixin = (target, source) => {
  for (const name of Object.getOwnPropertyNames(source.prototype)) {
    if (name !== "constructor") target.prototype[name] = source.prototype[name];
  }
};
mixin(VoiceController, TtsMethods);
mixin(VoiceController, RecognitionMethods);

export const voice = new VoiceController();

// Exposed for the classic scripts and for debugging from the console.
window.PARVoice = voice;

// Repaint the mic label/hint in the new language.
document.addEventListener("par:langchange", () => voice.applyButton());

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => voice.init());
} else {
  voice.init();
}

export default voice;
