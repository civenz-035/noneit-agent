import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';

const CONNECTION_KEY = 'noneit.connection.v1';

// Web has no keychain; localStorage is the platform's only persistent store.
// The token never leaves the origin the page is served from.
async function readRaw(key: string): Promise<string | null> {
  if (Platform.OS === 'web') {
    try {
      return globalThis.localStorage?.getItem(key) ?? null;
    } catch {
      return null;
    }
  }
  try {
    return await SecureStore.getItemAsync(key);
  } catch {
    return null;
  }
}

async function writeRaw(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web') {
    try {
      globalThis.localStorage?.setItem(key, value);
    } catch {
      // Private browsing can refuse writes; the app still works for this session.
    }
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function removeRaw(key: string): Promise<void> {
  if (Platform.OS === 'web') {
    try {
      globalThis.localStorage?.removeItem(key);
    } catch {
      // ignore
    }
    return;
  }
  try {
    await SecureStore.deleteItemAsync(key);
  } catch {
    // ignore
  }
}

export function parseSavedConnection(raw: string | null): { baseUrl: string; token: string } | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as { baseUrl?: unknown; token?: unknown };
    if (typeof parsed.baseUrl !== 'string' || !parsed.baseUrl) return null;
    return { baseUrl: parsed.baseUrl, token: typeof parsed.token === 'string' ? parsed.token : '' };
  } catch {
    return null;
  }
}

export async function loadConnection(): Promise<{ baseUrl: string; token: string } | null> {
  return parseSavedConnection(await readRaw(CONNECTION_KEY));
}

export async function saveConnection(connection: { baseUrl: string; token: string }): Promise<void> {
  await writeRaw(CONNECTION_KEY, JSON.stringify(connection));
}

export async function clearConnection(): Promise<void> {
  await removeRaw(CONNECTION_KEY);
}
