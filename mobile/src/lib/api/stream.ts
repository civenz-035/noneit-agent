import { fetch as streamingFetch } from 'expo/fetch';

import { parseEnvelope, parseGlobalEnvelope, SseParser, type RawSseEvent } from './sse';
import type { Connection, GlobalEvent, SessionEvent } from './types';

export type StreamStatus = 'connecting' | 'live' | 'reconnecting' | 'offline';

export type StreamHandlers = {
  onEvent: (event: SessionEvent) => void;
  onStatus?: (status: StreamStatus) => void;
  onFatal?: (message: string) => void;
  onEnd?: () => void;
};

export type GlobalStreamHandlers = {
  onEvent: (event: GlobalEvent) => void;
  onStatus?: (status: StreamStatus) => void;
  onFatal?: (message: string) => void;
  onEnd?: () => void;
};

export type GlobalStreamOptions = {
  after?: number;
  signal: AbortSignal;
  fetchImpl?: typeof streamingFetch;
  retryBaseMs?: number;
  retryMaxMs?: number;
  /** Test hook: stop after this many failed attempts. Real use never sets it. */
  maxRetries?: number;
};

export type StreamOptions = {
  after?: number;
  signal: AbortSignal;
  fetchImpl?: typeof streamingFetch;
  retryBaseMs?: number;
  retryMaxMs?: number;
  /** Test hook: stop after this many failed attempts. Real use never sets it. */
  maxRetries?: number;
};

// HTTP statuses that mean "retrying will not help" for the event stream.
const TERMINAL_STREAM_STATUS: Record<number, string> = {
  401: 'The server rejected the token. Check it in Settings.',
  403: 'This token is not allowed to read conversations.',
  404: 'This conversation no longer exists on the server.',
};

export function eventsUrl(baseUrl: string, sessionId: string, after?: number): string {
  const base = baseUrl.replace(/\/+$/, '');
  const cursor = after && after > 0 ? `&after=${after}` : '';
  return `${base}/api/shared/sessions/${encodeURIComponent(sessionId)}/events?follow=true${cursor}`;
}

export function globalEventsUrl(baseUrl: string, after?: number): string {
  const base = baseUrl.replace(/\/+$/, '');
  const cursor = typeof after === 'number' && after > 0 ? `&after=${after}` : '';
  return `${base}/api/shared/events?follow=true${cursor}`;
}

function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve();
    const timer = setTimeout(done, ms);
    function done() {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      resolve();
    }
    signal.addEventListener('abort', done);
  });
}

function handleRaw(raw: RawSseEvent): { event: SessionEvent | null; end: boolean } {
  if (raw.event === 'end' && !raw.id) return { event: null, end: true };
  const event = parseEnvelope(raw);
  if (event && event.event === 'end') return { event: null, end: true };
  return { event, end: false };
}

/**
 * Subscribes to the cross-session SSE stream (session list, activity and
 * approval changes) and resumes from the last cursor after a reconnect.
 */
export async function streamGlobalEvents(
  connection: Connection,
  handlers: GlobalStreamHandlers,
  options: GlobalStreamOptions,
): Promise<void> {
  const fetchImpl = options.fetchImpl ?? streamingFetch;
  const retryBase = options.retryBaseMs ?? 1000;
  const retryMax = options.retryMaxMs ?? 15000;
  const { signal } = options;
  let cursor = options.after;
  let failures = 0;

  while (!signal.aborted) {
    handlers.onStatus?.(failures === 0 ? 'connecting' : 'reconnecting');
    let ended = false;
    try {
      const headers: Record<string, string> = { Accept: 'text/event-stream' };
      if (connection.token) headers.Authorization = `Bearer ${connection.token}`;
      const response = await fetchImpl(globalEventsUrl(connection.baseUrl, cursor), {
        headers,
        signal,
      });
      const terminalMessage =
        response.status === 404
          ? 'This server does not support live updates.'
          : TERMINAL_STREAM_STATUS[response.status];
      if (terminalMessage) {
        handlers.onFatal?.(terminalMessage);
        return;
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const body = response.body;
      if (!body) throw new Error('Streaming is not available in this environment');

      failures = 0;
      handlers.onStatus?.('live');
      const reader = body.getReader();
      const decoder = new TextDecoder();
      const parser = new SseParser();
      try {
        while (!signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          const chunk = decoder.decode(value, { stream: true });
          for (const raw of parser.feed(chunk)) {
            if (raw.event === 'end' && !raw.id) {
              ended = true;
              continue;
            }
            const event = parseGlobalEnvelope(raw);
            if (!event) continue;
            if (event.event === 'end') {
              ended = true;
              continue;
            }
            if (event.cursor > (cursor ?? 0)) cursor = event.cursor;
            handlers.onEvent(event);
          }
        }
      } finally {
        reader.cancel().catch(() => {});
      }
    } catch (error) {
      if (signal.aborted) return;
      failures += 1;
      if (failures === 1) handlers.onStatus?.('offline');
      if (options.maxRetries !== undefined && failures > options.maxRetries) {
        handlers.onFatal?.(
          error instanceof Error ? error.message : 'Lost connection to the server.',
        );
        return;
      }
      const wait = Math.min(retryMax, retryBase * 2 ** Math.min(failures - 1, 5));
      await delay(wait, signal);
      continue;
    }
    if (signal.aborted) return;
    if (ended) {
      handlers.onEnd?.();
      return;
    }
    failures += 1;
    if (failures === 1) handlers.onStatus?.('reconnecting');
    const wait = Math.min(retryMax, retryBase * 2 ** Math.min(failures - 1, 5));
    await delay(wait, signal);
  }
}

/**
 * Subscribes to a session's SSE stream and keeps it alive across network
 * drops: every reconnect resumes after the last event id we saw, so nothing
 * is lost while the phone was offline.
 */
export async function streamSessionEvents(
  connection: Connection,
  sessionId: string,
  handlers: StreamHandlers,
  options: StreamOptions,
): Promise<void> {
  const fetchImpl = options.fetchImpl ?? streamingFetch;
  const retryBase = options.retryBaseMs ?? 1000;
  const retryMax = options.retryMaxMs ?? 15000;
  const { signal } = options;
  let cursor = options.after;
  let failures = 0;

  while (!signal.aborted) {
    handlers.onStatus?.(failures === 0 ? 'connecting' : 'reconnecting');
    let ended = false;
    try {
      const headers: Record<string, string> = { Accept: 'text/event-stream' };
      if (connection.token) headers.Authorization = `Bearer ${connection.token}`;
      const response = await fetchImpl(eventsUrl(connection.baseUrl, sessionId, cursor), {
        headers,
        signal,
      });
      const terminalMessage = TERMINAL_STREAM_STATUS[response.status];
      if (terminalMessage) {
        handlers.onFatal?.(terminalMessage);
        return;
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const body = response.body;
      if (!body) throw new Error('Streaming is not available in this environment');

      failures = 0;
      handlers.onStatus?.('live');
      const reader = body.getReader();
      const decoder = new TextDecoder();
      const parser = new SseParser();
      try {
        while (!signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          const chunk = decoder.decode(value, { stream: true });
          for (const raw of parser.feed(chunk)) {
            const { event, end } = handleRaw(raw);
            if (end) ended = true;
            if (event) {
              if (event.event_id > (cursor ?? 0)) cursor = event.event_id;
              handlers.onEvent(event);
            }
          }
        }
      } finally {
        reader.cancel().catch(() => {});
      }
    } catch (error) {
      if (signal.aborted) return;
      failures += 1;
      if (failures === 1) handlers.onStatus?.('offline');
      if (options.maxRetries !== undefined && failures > options.maxRetries) {
        handlers.onFatal?.(
          error instanceof Error ? error.message : 'Lost connection to the server.',
        );
        return;
      }
      const wait = Math.min(retryMax, retryBase * 2 ** Math.min(failures - 1, 5));
      await delay(wait, signal);
      continue;
    }
    if (signal.aborted) return;
    if (ended) {
      handlers.onEnd?.();
      return;
    }
    // The server closed the stream without an explicit end: reconnect.
    failures += 1;
    if (failures === 1) handlers.onStatus?.('reconnecting');
    const wait = Math.min(retryMax, retryBase * 2 ** Math.min(failures - 1, 5));
    await delay(wait, signal);
  }
}
