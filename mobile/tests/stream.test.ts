import { eventsUrl, streamSessionEvents, type StreamHandlers } from '../src/lib/api/stream';
import type { SessionEvent } from '../src/lib/api/types';

const encoder = new TextEncoder();

function sseResponse(frames: string[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      controller.close();
    },
  });
  return { ok: true, status: 200, body: stream } as unknown as Response;
}

function errorResponse(status: number): Response {
  return { ok: false, status, body: null } as unknown as Response;
}

function frame(id: number, event: string, data: Record<string, unknown> = {}): string {
  return `id: ${id}\nevent: ${event}\ndata: ${JSON.stringify({ event_id: id, event, session_id: 's1', data })}\n\n`;
}

describe('eventsUrl', () => {
  it('builds the follow url with an optional cursor', () => {
    expect(eventsUrl('http://x:1/', 's:1')).toBe('http://x:1/api/shared/sessions/s%3A1/events?follow=true');
    expect(eventsUrl('http://x:1', 's1', 12)).toBe('http://x:1/api/shared/sessions/s1/events?follow=true&after=12');
    expect(eventsUrl('http://x:1', 's1', 0)).toBe('http://x:1/api/shared/sessions/s1/events?follow=true');
  });
});

describe('streamSessionEvents', () => {
  it('delivers events and stops on the server end frame without reconnecting', async () => {
    const events: SessionEvent[] = [];
    const statuses: string[] = [];
    let ended = false;
    const fetchImpl = jest.fn(async () => sseResponse([frame(1, 'turn_started'), frame(2, 'token', { text: 'hi' }), 'event: end\ndata: {}\n\n']));
    const handlers: StreamHandlers = {
      onEvent: (e) => events.push(e),
      onStatus: (s) => statuses.push(s),
      onEnd: () => {
        ended = true;
      },
    };
    const controller = new AbortController();
    await streamSessionEvents({ baseUrl: 'http://x:1', token: 't' }, 's1', handlers, {
      after: 0,
      signal: controller.signal,
      fetchImpl: fetchImpl as never,
    });
    expect(events.map((e) => e.event)).toEqual(['turn_started', 'token']);
    expect(statuses).toEqual(['connecting', 'live']);
    expect(ended).toBe(true);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it('reconnects after a network drop and resumes from the last seen event id', async () => {
    const urls: string[] = [];
    let call = 0;
    const fetchImpl = jest.fn(async (url: string) => {
      urls.push(url);
      call += 1;
      if (call === 1) return sseResponse([frame(4, 'token', { text: 'a' })]);
      if (call === 2) throw new Error('offline');
      return sseResponse(['event: end\ndata: {}\n\n']);
    });
    const events: SessionEvent[] = [];
    const controller = new AbortController();
    await streamSessionEvents(
      { baseUrl: 'http://x:1', token: '' },
      's1',
      { onEvent: (e) => events.push(e) },
      { after: 3, signal: controller.signal, fetchImpl: fetchImpl as never, retryBaseMs: 1, retryMaxMs: 2 },
    );
    expect(events.map((e) => e.event_id)).toEqual([4]);
    expect(urls[0]).toContain('after=3');
    // a stream that closes without an end frame reconnects with the new cursor
    expect(urls[1]).toContain('after=4');
    expect(urls[2]).toContain('after=4');
  });

  it('reports a terminal status and gives up without retrying', async () => {
    const fatal: string[] = [];
    const fetchImpl = jest.fn(async () => errorResponse(404));
    const controller = new AbortController();
    await streamSessionEvents(
      { baseUrl: 'http://x:1', token: '' },
      's1',
      { onEvent: () => {}, onFatal: (m) => fatal.push(m) },
      { signal: controller.signal, fetchImpl: fetchImpl as never, retryBaseMs: 1 },
    );
    expect(fatal).toEqual(['This conversation no longer exists on the server.']);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it('stops immediately when aborted', async () => {
    const controller = new AbortController();
    controller.abort();
    const fetchImpl = jest.fn();
    await streamSessionEvents({ baseUrl: 'http://x:1', token: '' }, 's1', { onEvent: () => {} }, {
      signal: controller.signal,
      fetchImpl: fetchImpl as never,
    });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});
