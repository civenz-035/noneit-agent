/* Voice text helpers: wake words, markdown stripping, sentence chunker.
 * ES module, imported by voice.js.
 */
import { t } from "./core.js";

export const DEFAULT_WAKE_WORDS = "cupid, คิวปิด";
export const MIN_CHUNK = 40;
export const MAX_CHUNK = 200;

export const VoiceState = Object.freeze({
  IDLE: "idle",
  STANDBY: "standby",
  LISTENING: "listening",
  THINKING: "thinking",
  SPEAKING: "speaking",
  ERROR: "error",
});

// Built on demand so a language switch is picked up by the next repaint.
export function labels() {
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

export function sttClass() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

export function authHeaders(extra = {}) {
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
