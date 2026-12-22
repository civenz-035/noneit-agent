/* Voice speech recognition (STT) methods for VoiceController.
 * ES module, mixed into VoiceController by voice.js.
 */
import { t } from "./core.js";
import {
  VoiceState,
  sttClass,
  extractAfterWakeWord,
} from "./voice_text.js";

const NO_SPEECH_MS = 10000;

export class RecognitionMethods {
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
}
