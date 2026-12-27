import type { GlobalEvent, SessionEvent } from './types';

export type RawSseEvent = {
  id?: string;
  event: string;
  data: string;
};

/**
 * Incremental Server-Sent Events parser. Feed it text chunks exactly as they
 * arrive from the network; it returns one item per complete frame (a blank line).
 */
export class SseParser {
  private buffer = '';

  feed(chunk: string): RawSseEvent[] {
    this.buffer += chunk;
    const events: RawSseEvent[] = [];
    let boundary = this.findBoundary();
    while (boundary !== -1) {
      const frame = this.buffer.slice(0, boundary.start);
      this.buffer = this.buffer.slice(boundary.end);
      const parsed = parseFrame(frame);
      if (parsed) events.push(parsed);
      boundary = this.findBoundary();
    }
    return events;
  }

  flush(): RawSseEvent[] {
    const frame = this.buffer;
    this.buffer = '';
    const parsed = parseFrame(frame);
    return parsed ? [parsed] : [];
  }

  private findBoundary(): { start: number; end: number } | -1 {
    const lf = this.buffer.indexOf('\n\n');
    const crlf = this.buffer.indexOf('\r\n\r\n');
    if (lf === -1 && crlf === -1) return -1;
    if (lf !== -1 && (crlf === -1 || lf < crlf)) return { start: lf, end: lf + 2 };
    return { start: crlf, end: crlf + 4 };
  }
}

export function parseFrame(frame: string): RawSseEvent | null {
  if (!frame.trim()) return null;
  let id: string | undefined;
  let event = 'message';
  const dataLines: string[] = [];
  for (const rawLine of frame.split(/\r?\n/)) {
    if (!rawLine || rawLine.startsWith(':')) continue;
    const colon = rawLine.indexOf(':');
    const field = colon === -1 ? rawLine : rawLine.slice(0, colon);
    let value = colon === -1 ? '' : rawLine.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'id') id = value;
    else if (field === 'event') event = value || 'message';
    else if (field === 'data') dataLines.push(value);
  }
  if (dataLines.length === 0) return null;
  return { id, event, data: dataLines.join('\n') };
}

/** Parses an envelope from the cross-session `/api/shared/events` stream. */
export function parseGlobalEnvelope(raw: RawSseEvent): GlobalEvent | null {
  try {
    const parsed = JSON.parse(raw.data) as Partial<GlobalEvent> & { cursor?: number };
    if (!parsed || typeof parsed !== 'object') return null;
    const eventName = typeof parsed.event === 'string' ? parsed.event : raw.event;
    const cursor = Number(parsed.cursor ?? raw.id ?? 0);
    const data =
      parsed.data && typeof parsed.data === 'object' && !Array.isArray(parsed.data)
        ? (parsed.data as Record<string, unknown>)
        : {};
    return {
      cursor: Number.isFinite(cursor) ? cursor : 0,
      event_id: Number(parsed.event_id ?? 0) || 0,
      event: eventName || 'message',
      session_id: String(parsed.session_id ?? ''),
      timestamp: typeof parsed.timestamp === 'string' ? parsed.timestamp : undefined,
      turn_id: typeof parsed.turn_id === 'string' ? parsed.turn_id : null,
      data,
    };
  } catch {
    return null;
  }
}

/** Parses the JSON envelope the agent server puts in every `data:` line. */
export function parseEnvelope(raw: RawSseEvent): SessionEvent | null {
  try {
    const parsed = JSON.parse(raw.data) as Partial<SessionEvent> & { event_id?: number };
    if (!parsed || typeof parsed !== 'object') return null;
    const eventName = typeof parsed.event === 'string' ? parsed.event : raw.event;
    const eventId = Number(parsed.event_id ?? raw.id ?? 0);
    const data =
      parsed.data && typeof parsed.data === 'object' && !Array.isArray(parsed.data)
        ? (parsed.data as Record<string, unknown>)
        : {};
    return {
      event_id: Number.isFinite(eventId) ? eventId : 0,
      event: eventName || 'message',
      session_id: String(parsed.session_id ?? ''),
      ts: typeof parsed.ts === 'string' ? parsed.ts : undefined,
      data,
    };
  } catch {
    return null;
  }
}
