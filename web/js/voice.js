/* Web voice chat: speech recognition (STT) + sentence-chunked speech synthesis.
 * ES module, no build step, no CDN.
 *
 * Flow: mic button -> SpeechRecognition (th-TH) -> transcript goes to the normal
 * composer submit. While the run streams, complete sentences are queued and read
 * aloud; clicking the button during speech stops it and cancels the active run.
 */

const SETTINGS_URL = "/api/settings/voice";
const MIC_HIDDEN_KEY = "par_voice_mic_hidden";
const MIN_CHUNK = 40;
const MAX_CHUNK = 200;
const NO_SPEECH_MS = 10000;

export const VoiceState = Object.freeze({
  IDLE: "idle",
  LISTENING: "listening",
  THINKING: "thinking",
  SPEAKING: "speaking",
  ERROR: "error",
});

const LABELS = {
  [VoiceState.IDLE]: { icon: "🎤", text: "Voice", hint: "พูดกับ agent (กดแล้วพูดได้เลย)" },
  [VoiceState.LISTENING]: { icon: "🔴", text: "กำลังฟัง…", hint: "กำลังฟัง — กดอีกครั้งเพื่อหยุด" },
  [VoiceState.THINKING]: { icon: "💭", text: "กำลังคิด…", hint: "agent กำลังทำงาน" },
  [VoiceState.SPEAKING]: { icon: "🔊", text: "กำลังพูด…", hint: "กดเพื่อหยุดเสียงและยกเลิก run" },
  [VoiceState.ERROR]: { icon: "⚠️", text: "ลองใหม่", hint: "ฟังไม่สำเร็จ — กดเพื่อลองอีกครั้ง" },
};

const SENTENCE_END = /[.!?…](?=\s|$)|\n/g;

export function stripMarkdown(text) {
  if (!text) return "";
  return String(text)
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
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
    this.supportedStt = Boolean(sttClass());
    this.supportedTts = "speechSynthesis" in window;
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
    this.button = null;
    this.label = null;
    this.onTranscript = null;
    this.onNotice = null;
  }

  // ------------------------------------------------------------- lifecycle

  init() {
    this.button = document.querySelector("#voice-btn");
    if (!this.button) return;
    this.label = this.button.querySelector(".voice-label");
    this.button.addEventListener("click", () => this.toggle());
    if (this.supportedTts && window.speechSynthesis.addEventListener) {
      window.speechSynthesis.addEventListener("voiceschanged", () => {
        this.voice = null;
      });
    }
    this.applyButton();
    this.loadSettings();
  }

  async loadSettings() {
    try {
      const response = await fetch(SETTINGS_URL, {
        credentials: "same-origin",
        headers: authHeaders(),
      });
      if (response.ok) {
        const data = await response.json();
        this.enabled = data.enabled !== false;
        this.gender = data.gender === "male" ? "male" : "female";
      }
    } catch (error) {
      // Keep the defaults; voice simply stays on.
    }
    this.applyButton();
  }

  setState(state, detail) {
    this.state = state;
    this.stateDetail = state === VoiceState.ERROR ? detail || null : null;
    this.applyButton();
  }

  applyButton() {
    const button = this.button;
    if (!button) return;
    const hidden =
      !this.enabled ||
      !this.supportedStt ||
      localStorage.getItem(MIC_HIDDEN_KEY) === "1";
    button.hidden = hidden;
    if (hidden) return;

    const info = LABELS[this.state] || LABELS[VoiceState.IDLE];
    const label = this.stateDetail || `${info.icon} ${info.text}`;
    button.dataset.state = this.state;
    button.disabled = this.state === VoiceState.THINKING;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(this.state === VoiceState.LISTENING));
    button.title = info.hint;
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

  toggle() {
    if (this.state === VoiceState.LISTENING) {
      this.stopListening();
      this.setState(VoiceState.IDLE);
      return;
    }
    if (this.state === VoiceState.SPEAKING) {
      this.mutedRun = true;
      this.stopSpeech();
      this.cancelRun();
      this.setState(VoiceState.IDLE);
      return;
    }
    if (this.state === VoiceState.THINKING) return;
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
    const pool = thai.length ? thai : voices;
    const male = /\b(male|man)\b|ชาย|thomas|niwat|krit/i;
    const female = /female|woman|หญิง|kanya|premwadee|achara|somying|narisa/i;
    for (const voice of pool) {
      const name = voice.name || "";
      if (gender === "male" && male.test(name) && !female.test(name)) return voice;
      if (gender === "female" && female.test(name)) return voice;
    }
    return pool[0];
  }

  enqueue(text) {
    if (!this.enabled || !this.supportedTts || this.mutedRun) return;
    const clean = stripMarkdown(text);
    if (!clean) return;
    this.queue.push(clean);
    this.speakNext();
  }

  speakNext() {
    if (this.speaking || !this.queue.length || !this.supportedTts) return;
    const text = this.queue.shift();
    if (!this.voice) this.voice = this.pickVoice();

    const utterance = new SpeechSynthesisUtterance(text);
    if (this.voice) {
      utterance.voice = this.voice;
      utterance.lang = this.voice.lang || "th-TH";
    } else {
      utterance.lang = "th-TH";
    }
    utterance.rate = 1;
    utterance.pitch = this.gender === "male" ? 0.9 : 1.1;

    const done = () => {
      if (!this.speaking) return;
      this.speaking = false;
      this.dispatchEvent(new CustomEvent("speech_ended", { detail: { text } }));
      if (this.queue.length) {
        this.speakNext();
      } else if (this.state !== VoiceState.LISTENING) {
        this.setState(this.streaming ? VoiceState.THINKING : VoiceState.IDLE);
      }
    };

    this.speaking = true;
    this.setState(VoiceState.SPEAKING);
    this.dispatchEvent(new CustomEvent("speech_started", { detail: { text } }));
    utterance.onend = done;
    utterance.onerror = done;
    try {
      window.speechSynthesis.speak(utterance);
    } catch (error) {
      this.speaking = false;
      this.setState(this.streaming ? VoiceState.THINKING : VoiceState.IDLE);
    }
  }

  stopSpeech() {
    this.queue = [];
    this.speaking = false;
    if (this.supportedTts) {
      try {
        window.speechSynthesis.cancel();
      } catch (error) {
        // Nothing was playing.
      }
    }
  }

  // ------------------------------------------------------------------- stt

  createRecognition() {
    const Recognition = sttClass();
    if (!Recognition) return null;
    const recognition = new Recognition();
    recognition.lang = "th-TH";
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    recognition.onresult = (event) => {
      let interim = "";
      let finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const text = result[0] ? result[0].transcript : "";
        if (result.isFinal) finalText += text;
        else interim += text;
      }
      if (interim && this.label) {
        this.label.textContent = `🔴 ${interim.trim()}`;
      }
      const text = finalText.trim();
      if (text) {
        this.stopListening();
        this.setState(VoiceState.THINKING);
        if (typeof this.onTranscript === "function") this.onTranscript(text);
      }
    };

    recognition.onerror = (event) => {
      const code = (event && event.error) || "unknown";
      this.finishListening();
      if (code === "aborted") {
        this.setState(VoiceState.IDLE);
        return;
      }
      if (code === "not-allowed" || code === "service-not-allowed") {
        localStorage.setItem(MIC_HIDDEN_KEY, "1");
        this.setState(VoiceState.ERROR);
        this.notify("ซ่อนปุ่มไมค์แล้ว: เบราว์เซอร์ไม่อนุญาตไมโครโฟน — เปิดสิทธิ์แล้วรีเฟรชหน้า");
        return;
      }
      const message =
        code === "no-speech"
          ? "ไม่ได้ยินเสียง ลองอีกครั้ง"
          : code === "audio-capture"
            ? "ไม่พบไมโครโฟน"
            : code === "network"
              ? "เครือข่ายขัดข้องตอนฟัง"
              : `ฟังไม่สำเร็จ (${code})`;
      this.setState(VoiceState.ERROR, `⚠️ ${message}`);
      this.notify(message);
    };

    recognition.onend = () => {
      this.finishListening();
      if (this.state === VoiceState.LISTENING) this.setState(VoiceState.IDLE);
    };

    return recognition;
  }

  startListening() {
    if (!this.enabled || !this.supportedStt) return;
    this.stopSpeech();
    this.cancelRun();
    this.mutedRun = false;
    this.chunker.reset();
    this.streaming = false;
    this.sawTokens = false;

    const recognition = this.createRecognition();
    if (!recognition) return;
    this.recognition = recognition;
    this.listening = true;
    this.setState(VoiceState.LISTENING);
    window.clearTimeout(this.noSpeechTimer);
    this.noSpeechTimer = window.setTimeout(() => {
      if (this.state === VoiceState.LISTENING) {
        this.stopListening();
        this.setState(VoiceState.IDLE);
        this.notify("ไม่ได้ยินเสียง — กดไมค์แล้วพูดอีกครั้ง");
      }
    }, NO_SPEECH_MS);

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
    const recognition = this.recognition;
    this.recognition = null;
    if (recognition) {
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

  async cancelRun() {
    const runId = this.runId;
    this.runId = null;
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

  beginThinking() {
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
    if (!this.speaking && !this.queue.length) this.setState(VoiceState.IDLE);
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
  }
}

export const voice = new VoiceController();

// Exposed for the classic scripts and for debugging from the console.
window.PARVoice = voice;

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => voice.init());
} else {
  voice.init();
}

export default voice;
