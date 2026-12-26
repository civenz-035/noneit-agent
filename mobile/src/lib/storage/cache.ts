import AsyncStorage from '@react-native-async-storage/async-storage';

import type { ChatMessage } from '../chat/reducer';
import type { SessionSummary } from '../api/types';

const CLIENT_ID_STORAGE = 'noneit.clientId.v1';

function sessionsStorageName(baseUrl: string) {
  return `noneit.cache.sessions.v1:${baseUrl}`;
}

function chatStorageName(baseUrl: string, sessionId: string) {
  return `noneit.cache.chat.v1:${baseUrl}:${sessionId}`;
}

export type SessionsCache = { sessions: SessionSummary[]; savedAt: string };
export type ChatCache = { messages: ChatMessage[]; lastEventId: number; savedAt: string };

async function readJson<T>(name: string): Promise<T | null> {
  try {
    const raw = await AsyncStorage.getItem(name);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

async function writeJson(name: string, value: unknown): Promise<void> {
  try {
    await AsyncStorage.setItem(name, JSON.stringify(value));
  } catch {
    // A full disk or unavailable storage must never break the chat.
  }
}

export async function loadSessionsCache(baseUrl: string): Promise<SessionsCache | null> {
  return readJson<SessionsCache>(sessionsStorageName(baseUrl));
}

export async function saveSessionsCache(baseUrl: string, sessions: SessionSummary[]): Promise<void> {
  await writeJson(sessionsStorageName(baseUrl), { sessions, savedAt: new Date().toISOString() });
}

export async function loadChatCache(baseUrl: string, sessionId: string): Promise<ChatCache | null> {
  return readJson<ChatCache>(chatStorageName(baseUrl, sessionId));
}

export async function saveChatCache(
  baseUrl: string,
  sessionId: string,
  messages: ChatMessage[],
  lastEventId: number,
): Promise<void> {
  await writeJson(chatStorageName(baseUrl, sessionId), {
    messages,
    lastEventId,
    savedAt: new Date().toISOString(),
  });
}

export function randomHex(bytes = 12): string {
  const out: string[] = [];
  const cryptoObj = (globalThis as { crypto?: { getRandomValues?: (arr: Uint8Array) => Uint8Array } }).crypto;
  if (cryptoObj?.getRandomValues) {
    const arr = new Uint8Array(bytes);
    cryptoObj.getRandomValues(arr);
    arr.forEach((b) => out.push(b.toString(16).padStart(2, '0')));
    return out.join('');
  }
  for (let i = 0; i < bytes; i += 1) {
    out.push(Math.floor(Math.random() * 256).toString(16).padStart(2, '0'));
  }
  return out.join('');
}

/** Stable per-install id so the server can tell which device sent a message. */
export async function loadClientId(): Promise<string> {
  try {
    const existing = await AsyncStorage.getItem(CLIENT_ID_STORAGE);
    if (existing) return existing;
    const created = `mob-${randomHex(8)}`;
    await AsyncStorage.setItem(CLIENT_ID_STORAGE, created);
    return created;
  } catch {
    return `mob-temp-${randomHex(4)}`;
  }
}
