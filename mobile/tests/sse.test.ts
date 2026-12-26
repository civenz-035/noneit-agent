import { parseEnvelope, parseFrame, SseParser } from '../src/lib/api/sse';

describe('SseParser', () => {
  it('parses a complete frame', () => {
    const parser = new SseParser();
    const events = parser.feed('id: 7\nevent: token\ndata: {"event":"token","event_id":7}\n\n');
    expect(events).toEqual([{ id: '7', event: 'token', data: '{"event":"token","event_id":7}' }]);
  });

  it('joins chunks split in the middle of a frame and a multi-byte-safe string', () => {
    const parser = new SseParser();
    const first = parser.feed('id: 1\nevent: tok');
    const second = parser.feed('en\ndata: {"a":1}\n');
    const third = parser.feed('\n');
    expect(first).toEqual([]);
    expect(second).toEqual([]);
    expect(third).toEqual([{ id: '1', event: 'token', data: '{"a":1}' }]);
  });

  it('returns several frames from one chunk and handles CRLF', () => {
    const parser = new SseParser();
    const events = parser.feed('id: 1\nevent: a\ndata: {}\r\n\r\nid: 2\nevent: b\ndata: {}\r\n\r\n');
    expect(events.map((e) => [e.id, e.event])).toEqual([
      ['1', 'a'],
      ['2', 'b'],
    ]);
  });

  it('ignores comment lines and multi-line data', () => {
    const parser = new SseParser();
    const events = parser.feed(': connected\ndata: line one\ndata: line two\n\n');
    expect(events).toEqual([{ id: undefined, event: 'message', data: 'line one\nline two' }]);
  });

  it('flushes an unterminated final frame', () => {
    const parser = new SseParser();
    expect(parser.feed('id: 9\nevent: end\ndata: {}')).toEqual([]);
    expect(parser.flush()).toEqual([{ id: '9', event: 'end', data: '{}' }]);
  });

  it('drops frames without data', () => {
    expect(parseFrame('event: ping\n\n')).toBeNull();
    expect(parseFrame('')).toBeNull();
  });
});

describe('parseEnvelope', () => {
  it('reads the JSON envelope from the data line', () => {
    const event = parseEnvelope({
      id: '12',
      event: 'token',
      data: JSON.stringify({ event_id: 12, event: 'token', session_id: 's1', data: { text: 'hi' } }),
    });
    expect(event).toEqual({ event_id: 12, event: 'token', session_id: 's1', ts: undefined, data: { text: 'hi' } });
  });

  it('falls back to the frame id and event name when the envelope lacks them', () => {
    const event = parseEnvelope({ id: '4', event: 'turn_complete', data: JSON.stringify({ data: { answer: 'ok' } }) });
    expect(event?.event_id).toBe(4);
    expect(event?.event).toBe('turn_complete');
    expect(event?.data).toEqual({ answer: 'ok' });
  });

  it('returns null for invalid JSON', () => {
    expect(parseEnvelope({ event: 'token', data: 'not json' })).toBeNull();
  });
});
