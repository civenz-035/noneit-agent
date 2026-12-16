/* Web voice chat: speech recognition (STT) + sentence-chunked speech synthesis.
 * ES module, no build step, no CDN.
 *
 * Flow: mic button -> SpeechRecognition (th-TH) -> transcript goes to the normal
 * composer submit. While the run streams, complete sentences are queued and read
 * aloud; clicking the button during speech stops it and cancels the active run.
 */

import { t } from "./core.js";

const SETTINGS_URL = "/api/settings/voice";
const TTS_URL = "/api/voice/tts";
// Older builds hid the mic for good after a permission denial; clear that flag
// so anyone who already hit it gets the button back on the next load.
const LEGACY_MIC_HIDDEN_KEY = "par_voice_mic_hidden";
const WAKE_PREFS_KEY = "par_voice_wake";
const DEFAULT_WAKE_WORDS = "cupid, คิวปิด";
const MIN_CHUNK = 40;
const MAX_CHUNK = 200;
const NO_SPEECH_MS = 10000;
const ERROR_RESET_MS = 5000;
const LIVE_RESUME_MS = 250;

export const VoiceState = Object.freeze({
  IDLE: "idle",
  STANDBY: "standby",
  LISTENING: "listening",
  THINKING: "thinking",
  SPEAKING: "speaking",
  ERROR: "error",
});

// Built on demand so a language switch is picked up by the next repaint.
function labels() {
  return {
    [VoiceState.IDLE]: {
      icon: "🎤",
      text: "",
      hint: t("พูดกับ agent (กดแล้วพูดได้เลย)"),
    },
    [VoiceState.STANDBY]: {
      icon: "👂",
      text: t("รอคำเรียก"),
      hint: t("รอคำเรียก (cupid / คิวปิด) — กดเพื่อพูดเลย"),
    },
    [VoiceState.LISTENING]: {
      icon: "🔴",
      text: t("กำลังฟัง…"),
      hint: t("กำลังฟัง — กดอีกครั้งเพื่อหยุด"),
    },
    [VoiceState.THINKING]: {
      icon: "💭",
      text: t("กำลังคิด…"),
      hint: t("agent กำลังทำงาน — กดเพื่อหยุดและพูดใหม่"),
    },
    [VoiceState.SPEAKING]: {
      icon: "🔊",
      text: t("กำลังพูด…"),
      hint: t("กดเพื่อหยุดเสียงและยกเลิก run"),
    },
    [VoiceState.ERROR]: {
      icon: "⚠️",
      text: t("ลองใหม่"),
      hint: t("ฟังไม่สำเร็จ — กดเพื่อลองอีกครั้ง"),
    },
  };
}

export function parseWakeWords(raw) {
  const list = String(raw || DEFAULT_WAKE_WORDS)
    .split(/[,|\n]+/)
    .map((item) => item.trim().toLowerCase())
    .filter(Boolean);
  return list.length ? list : ["cupid", "คิวปิด"];
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/* Thai speech recognition often inserts a space inside a word ("คิว ปิด"),
 * so match the wake word with optional whitespace between its characters. */
function wakePattern(word) {
  const chars = Array.from(String(word).replace(/\s+/g, ""));
  if (!chars.length) return null;
  return new RegExp(chars.map(escapeRegExp).join("\\s*"), "i");
}

export function extractAfterWakeWord(transcript, words) {
  const text = String(transcript || "").trim();
  if (!text) return { matched: false, command: "" };
  for (const word of words) {
    const pattern = wakePattern(word);
    if (!pattern) continue;
    const match = pattern.exec(text);
    if (match) {
      const rest = text
        .slice(match.index + match[0].length)
        .replace(/^[\s,.:!?-]+/, "")
        .replace(/^(ครับ|ค่ะ|คะ|นะ|นะครับ|นะคะ)\s*/u, "")
        .trim();
      return { matched: true, command: rest };
    }
  }
  return { matched: false, command: "" };
}

const SENTENCE_END = /[.!?…](?=\s|$)|\n/g;

export function stripMarkdown(text) {
  if (!text) return "";
  return String(text)
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(?:https?:\/\/|www\.)[^\s\u0E00-\u0E7F]+/gi, " ")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s{0,3}>\s?/gm, "")
    .replace(/^\s{0,3}[-*+]\s+/gm, "")
    .replace(/^\s{0,3}\d+[.)]\s+/gm, "")
    .replace(/^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/gm, " ")
    .replace(/(\*\*|__)(.*?)\1/g, "$2")
    .replace(/(\*|_)(.*?)\1/g, "$2")
    .replace(/~~(.*?)~~/g, "$1")
    .replace(/^\s*[-*_]{3,}\s*$/gm, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function sttClass() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function authHeaders(extra = {}) {
  const token = localStorage.getItem("par_api_token") || "";
  return token ? { ...extra, Authorization: `Bearer ${token}` } : { ...extra };
}

/* Splits a streaming token feed into speakable sentences. */
export class Chunker {
  constructor({ min = MIN_CHUNK, max = MAX_CHUNK } = {}) {
    this.min = min;
    this.max = max;
    this.buffer = "";
  }

  reset() {
    this.buffer = "";
  }

  push(text) {
    if (text) this.buffer += text;
    return this.drain(false);
  }

  flush() {
    return this.drain(true);
  }

  drain(all) {
    const out = [];
    for (;;) {
      const rest = this.buffer;
      if (!rest.trim()) {
        this.buffer = "";
        break;
      }
      const cut = this.findCut(rest, all);
      if (!cut) break;
      const piece = stripMarkdown(rest.slice(0, cut));
      this.buffer = rest.slice(cut);
      if (piece) out.push(piece);
    }
    return out;
  }

  findCut(text, all) {
    if (all) return text.length;
    const windowText = text.slice(0, this.max);
    let cut = 0;
    let match;
    SENTENCE_END.lastIndex = 0;
    while ((match = SENTENCE_END.exec(windowText)) !== null) {
      const end = match.index + 1;
      if (end >= this.min) cut = end;
      if (match[0] === "\n" && cut) break;
    }
    if (cut) return cut;
    if (text.length >= this.max) {
      const space = windowText.lastIndexOf(" ");
      return space > this.min ? space : this.max;
    }
    return 0;
  }
}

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

  notify(message) {
    if (typeof this.onNotice === "function") this.onNotice(message);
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

  // ---------------------------------------------------------------- speech

  pickVoice(gender = this.gender) {
    if (!this.supportedTts) return null;
    const voices =
      (window.speechSynthesis.getVoices && window.speechSynthesis.getVoices()) || [];
    if (!voices.length) return null;
    const thai = voices.filter(
      (v) => /^th([-_]|$)/i.test(v.lang || "") || /thai/i.test(v.name || "")
    );
    if (!thai.length) return null;
    const male = /\b(male|man)\b|ชาย|thomas|niwat|krit/i;
    const female = /female|woman|หญิง|kanya|premwadee|achara|somying|narisa/i;
    for (const voice of thai) {
      const name = voice.name || "";
      if (gender === "male" && male.test(name) && !female.test(name)) return voice;
      if (gender === "female" && female.test(name)) return voice;
    }
    return thai[0];
  }

  /** Server TTS needs no browser voice; browser TTS needs speechSynthesis. */
  canSpeak() {
    return this.engine === "server" || this.supportedTts;
  }

  enqueue(text) {
    if (!this.enabled || !this.canSpeak() || this.mutedRun) return;
    if (!this.turnIsMine) return;
    const clean = stripMarkdown(text);
    if (!clean) return;
    this.queue.push(clean);
    this.speakNext();
  }

  speakNext() {
    if (this.speaking || !this.queue.length || !this.canSpeak()) return;
    const text = this.queue.shift();
    this.speaking = true;
    this.setState(VoiceState.SPEAKING);
    this.dispatchEvent(new CustomEvent("speech_started", { detail: { text } }));
    if (this.engine === "server") {
      this.speakServer(text).catch(() => {
        // Barge-in (mutedRun) or a real failure: never speak over a new run.
        if (this.mutedRun) {
          this.finishSpeech(text);
          return;
        }
        this.notify(t("เสียงจากเซิร์ฟเวอร์ใช้ไม่ได้ — ใช้เสียงเบราว์เซอร์แทน"));
        if (this.supportedTts) this.speakBrowser(text);
        else this.finishSpeech(text);
      });
      return;
    }
    this.speakBrowser(text);
  }

  speakBrowser(text) {
    if (!this.supportedTts) {
      this.finishSpeech(text);
      return;
    }
    if (!this.voice) this.voice = this.pickVoice();

    const utterance = new SpeechSynthesisUtterance(text);
    if (this.voice) {
      utterance.voice = this.voice;
      utterance.lang = this.voice.lang || "th-TH";
    } else {
      utterance.lang = "th-TH";
    }
    utterance.rate = this.rate || 1;
    utterance.pitch =
      this.pitch && this.pitch !== 1
        ? this.pitch
        : this.gender === "male"
          ? 0.9
          : 1.1;
    utterance.onend = () => this.finishSpeech(text);
    utterance.onerror = () => this.finishSpeech(text);
    try {
      if (window.speechSynthesis.paused && window.speechSynthesis.resume) {
        window.speechSynthesis.resume();
      }
      window.speechSynthesis.speak(utterance);
    } catch (error) {
      this.finishSpeech(text);
    }
  }

  /** Ask the server for spoken audio and play it (VOICE_WEB_ENGINE=server). */
  async speakServer(text) {
    this.ttsAbort = new AbortController();
    const response = await fetch(TTS_URL, {
      method: "POST",
      credentials: "same-origin",
      headers: { ...authHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        gender: this.gender,
        rate: this.rate,
        pitch: this.pitch,
      }),
      signal: this.ttsAbort.signal,
    });
    if (!response.ok) throw new Error(`tts ${response.status}`);
    const blob = await response.blob();
    const audio = new Audio(URL.createObjectURL(blob));
    this.ttsAudio = audio;
    audio.onended = () => this.finishSpeech(text);
    audio.onerror = () => this.finishSpeech(text);
    await audio.play();
  }

  finishSpeech(text) {
    if (!this.speaking) return;
    this.speaking = false;
    this.releaseAudio();
    this.dispatchEvent(new CustomEvent("speech_ended", { detail: { text } }));
    if (this.queue.length) {
      this.speakNext();
    } else if (
      this.state !== VoiceState.LISTENING &&
      this.state !== VoiceState.STANDBY
    ) {
      this.setState(this.streaming ? VoiceState.THINKING : VoiceState.IDLE);
      if (!this.streaming) {
        if (this.liveMode && !this.mutedRun && this.enabled) {
          this.scheduleLiveListen();
        } else if (this.wakeEnabled && this.enabled) {
          this.startStandby();
        }
      }
    }
  }

  releaseAudio() {
    this.ttsAbort = null;
    if (!this.ttsAudio) return;
    const audio = this.ttsAudio;
    this.ttsAudio = null;
    try {
      audio.pause();
    } catch (error) {
      // Nothing was playing.
    }
    if (audio.src && audio.src.startsWith("blob:")) {
      URL.revokeObjectURL(audio.src);
    }
  }

  stopSpeech() {
    this.queue = [];
    this.speaking = false;
    if (this.ttsAbort) {
      try {
        this.ttsAbort.abort();
      } catch (error) {
        // The request already finished.
      }
    }
    this.releaseAudio();
    if (this.supportedTts) {
      try {
        window.speechSynthesis.cancel();
      } catch (error) {
        // Nothing was playing.
      }
    }
  }

  // ------------------------------------------------------------------- stt

  createRecognition(standby = false) {
    const Recognition = sttClass();
    if (!Recognition) return null;
    const recognition = new Recognition();
    recognition.lang = "th-TH";
    recognition.continuous = standby;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    // Only the recognition currently owned by the controller may change state.
    // A stopped recognizer still fires onend/onerror asynchronously; without
    // this guard those stale events restart or kill the session that replaced
    // it (mic presses bounced back to standby, Live mode looped forever).
    const isCurrent = () => this.recognition === recognition;

    recognition.onresult = (event) => {
      if (!isCurrent()) return;
      if (!standby) this.armNoSpeechTimer();
      let interim = "";
      let finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const text = result[0] ? result[0].transcript : "";
        if (result.isFinal) finalText += text;
        else interim += text;
      }
      if (!standby && interim && this.label) {
        this.label.textContent = `🔴 ${interim.trim()}`;
      }
      const text = finalText.trim();
      if (!text) return;

      if (standby) {
        const { matched, command } = extractAfterWakeWord(text, this.wakeWords);
        if (!matched) return;
        this.stopListening();
        if (!command) {
          this.startListening();
          return;
        }
        this.voiceTurn = true;
        this.setState(VoiceState.THINKING);
        if (typeof this.onTranscript === "function") this.onTranscript(command);
        return;
      }

      this.stopListening();
      this.voiceTurn = true;
      this.setState(VoiceState.THINKING);
      if (typeof this.onTranscript === "function") this.onTranscript(text);
    };

    recognition.onerror = (event) => {
      if (!isCurrent()) return;
      const code = (event && event.error) || "unknown";
      this.finishListening();
      if (code === "aborted") {
        // A self-abort in wake/Live mode should resume, not silently stop.
        if (standby && this.wakeEnabled && !this.liveMode) {
          this.scheduleStandbyRestart(300);
        } else if (this.liveMode) {
          this.scheduleLiveListen();
        } else if (this.state !== VoiceState.THINKING) {
          this.setState(VoiceState.IDLE);
        }
        return;
      }
      if (code === "no-speech" && (this.liveMode || standby)) {
        if (this.liveMode) this.scheduleLiveListen();
        else if (this.wakeEnabled) this.startStandby();
        return;
      }
      if (code === "network" && (this.liveMode || standby)) {
        // The recognition backend drops out now and then; keep the session.
        this.notify(t("เครือข่ายขัดข้องตอนฟัง — กำลังลองใหม่"));
        if (this.liveMode) this.scheduleLiveListen();
        else this.scheduleStandbyRestart(1200);
        return;
      }
      if (code === "not-allowed" || code === "service-not-allowed") {
        this.liveMode = false;
        this.setWakeConfig({ enabled: false });
        this.setState(VoiceState.ERROR, `⚠️ ${t("ยังไม่ได้อนุญาตไมโครโฟน")}`);
        this.notify(
          t("เบราว์เซอร์ไม่อนุญาตไมโครโฟน — เปิดสิทธิ์จากไอคอนไมค์ของเบราว์เซอร์ แล้วกดปุ่มอีกครั้ง")
        );
        return;
      }
      const message =
        code === "no-speech"
          ? t("ไม่ได้ยินเสียง ลองอีกครั้ง")
          : code === "audio-capture"
            ? t("ไม่พบไมโครโฟน")
            : code === "network"
              ? t("เครือข่ายขัดข้องตอนฟัง")
              : t("ฟังไม่สำเร็จ ({code})", { code });
      this.setState(VoiceState.ERROR, `⚠️ ${message}`);
      this.notify(message);
    };

    recognition.onend = () => {
      if (!isCurrent()) return;
      const wasStandby = this.state === VoiceState.STANDBY;
      this.finishListening();
      if (wasStandby && this.wakeEnabled && !this.liveMode && this.enabled) {
        this.scheduleStandbyRestart();
        return;
      }
      if (this.state === VoiceState.LISTENING) {
        if (this.liveMode) this.scheduleLiveListen();
        else if (this.wakeEnabled) this.scheduleStandbyRestart();
        else this.setState(VoiceState.IDLE);
      }
    };

    return recognition;
  }

  /** Restart wake-word standby after the browser ends a long session. */
  scheduleStandbyRestart(delay = 200) {
    window.clearTimeout(this.standbyTimer);
    this.standbyTimer = window.setTimeout(() => {
      this.standbyTimer = null;
      if (
        this.wakeEnabled &&
        this.enabled &&
        !this.liveMode &&
        (this.state === VoiceState.STANDBY || this.state === VoiceState.IDLE)
      ) {
        this.startStandby();
      }
    }, delay);
  }

  armNoSpeechTimer() {
    window.clearTimeout(this.noSpeechTimer);
    this.noSpeechTimer = window.setTimeout(() => {
      if (this.state === VoiceState.LISTENING) {
        this.stopListening();
        this.setState(VoiceState.IDLE);
        this.notify(t("ไม่ได้ยินเสียง — กดไมค์แล้วพูดอีกครั้ง"));
      }
    }, NO_SPEECH_MS);
  }

  startStandby() {
    if (!this.enabled || !this.supportedStt || !this.wakeEnabled || this.liveMode) return;
    if (this.state === VoiceState.THINKING || this.state === VoiceState.SPEAKING) return;
    window.clearTimeout(this.standbyTimer);
    this.standbyTimer = null;
    this.stopListening();
    const recognition = this.createRecognition(true);
    if (!recognition) return;
    this.recognition = recognition;
    this.listening = true;
    this.setState(VoiceState.STANDBY);
    try {
      recognition.start();
    } catch (error) {
      this.finishListening();
      this.setState(VoiceState.IDLE);
    }
  }

  startListening() {
    if (!this.enabled || !this.supportedStt) return;
    window.clearTimeout(this.liveResumeTimer);
    this.liveResumeTimer = null;
    window.clearTimeout(this.standbyTimer);
    this.standbyTimer = null;
    window.clearTimeout(this.interruptTimer);
    this.interruptTimer = null;
    this.resumeAfterCancel = false;
    this.stopListening();
    this.stopSpeech();
    this.cancelRun();
    this.mutedRun = false;
    this.chunker.reset();
    this.streaming = false;
    this.sawTokens = false;

    const recognition = this.createRecognition(false);
    if (!recognition) return;
    this.recognition = recognition;
    this.listening = true;
    this.setState(VoiceState.LISTENING);
    this.armNoSpeechTimer();

    try {
      recognition.start();
    } catch (error) {
      this.finishListening();
      this.setState(VoiceState.IDLE);
    }
  }

  stopListening() {
    this.listening = false;
    window.clearTimeout(this.noSpeechTimer);
    this.noSpeechTimer = null;
    window.clearTimeout(this.standbyTimer);
    this.standbyTimer = null;
    const recognition = this.recognition;
    this.recognition = null;
    if (recognition) {
      // Detach first: a stopped recognizer still fires onend asynchronously,
      // and that event belongs to the session that was just replaced.
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      try {
        recognition.stop();
      } catch (error) {
        // Already stopped.
      }
    }
  }

  finishListening() {
    this.listening = false;
    window.clearTimeout(this.noSpeechTimer);
    this.noSpeechTimer = null;
    this.recognition = null;
  }

  // ------------------------------------------------------------- run hooks

  async cancelRun(runId = this.runId) {
    if (runId && this.runId === runId) this.runId = null;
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
