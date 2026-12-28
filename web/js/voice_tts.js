/* Voice speech synthesis (TTS) methods for VoiceController.
 * ES module, mixed into VoiceController by voice.js.
 */
import { t } from "./core.js";
import {
  VoiceState,
  stripMarkdown,
  authHeaders,
} from "./voice_text.js";

const TTS_URL = "/api/voice/tts";

export class TtsMethods {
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
        this.notify(t("เสียงจากเซิร์ฟเวอร์ใช้ไม่ได้ — ใช้เสียงเบราว์เซอร์แทน"), {
          kind: "info",
        });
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
}
