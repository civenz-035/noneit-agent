import { isPrivateServer, normalizeBaseUrl } from '../src/lib/config';
import { maskToken, relativeTime } from '../src/lib/format';
import { parseInline, parseMarkdownBlocks } from '../src/lib/markdown';

describe('normalizeBaseUrl', () => {
  it('keeps explicit schemes and strips trailing slashes', () => {
    expect(normalizeBaseUrl('https://agent.example.com/')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('  http://192.168.1.20:8000/  ')).toBe('http://192.168.1.20:8000');
  });

  it('defaults private and Tailscale addresses to http', () => {
    expect(normalizeBaseUrl('100.64.1.2:8000')).toBe('http://100.64.1.2:8000');
    expect(normalizeBaseUrl('192.168.1.20:8000')).toBe('http://192.168.1.20:8000');
    expect(normalizeBaseUrl('localhost:8000')).toBe('http://localhost:8000');
    expect(normalizeBaseUrl('box.tail1234.ts.net')).toBe('http://box.tail1234.ts.net');
  });

  it('defaults public host names to https and keeps sub paths', () => {
    expect(normalizeBaseUrl('agent.example.com/')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('example.com/agent/')).toBe('https://example.com/agent');
  });

  it('strips browser UI and mobile shell paths pasted from the address bar', () => {
    expect(normalizeBaseUrl('http://100.64.1.2:8000/ui/')).toBe('http://100.64.1.2:8000');
    expect(normalizeBaseUrl('https://agent.example.com/ui')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('https://agent.example.com/mobile/')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('https://agent.example.com/mobile/connect')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('https://agent.example.com/connect')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('https://example.com/agent/ui/')).toBe('https://example.com/agent');
    expect(normalizeBaseUrl('https://example.com/agent/mobile/chat/abc')).toBe('https://example.com/agent');
  });

  it('drops query strings and hashes pasted from the address bar', () => {
    expect(normalizeBaseUrl('http://100.64.1.2:8000/ui/?token=abc#top')).toBe('http://100.64.1.2:8000');
    expect(normalizeBaseUrl('https://agent.example.com/mobile/connect?foo=bar#frag')).toBe('https://agent.example.com');
    expect(normalizeBaseUrl('https://example.com/agent/?a=b#c')).toBe('https://example.com/agent');
    expect(normalizeBaseUrl('example.com/agent#section')).toBe('https://example.com/agent');
    expect(normalizeBaseUrl('100.64.1.2:8000?token=1')).toBe('http://100.64.1.2:8000');
    expect(normalizeBaseUrl('https://agent.example.com?x=1')).toBe('https://agent.example.com');
  });

  it('rejects empty or malformed input', () => {
    expect(() => normalizeBaseUrl('')).toThrow('Enter your server address.');
    expect(() => normalizeBaseUrl('not a host')).toThrow();
    expect(() => normalizeBaseUrl('ftp://example.com')).toThrow();
    expect(() => normalizeBaseUrl('http://exa mple.com')).toThrow();
  });

  it('detects private servers', () => {
    expect(isPrivateServer('http://100.64.1.2:8000')).toBe(true);
    expect(isPrivateServer('http://172.20.0.5:8000')).toBe(true);
    expect(isPrivateServer('https://agent.example.com')).toBe(false);
  });
});

describe('markdown blocks', () => {
  it('parses headings, lists, code fences, quotes and paragraphs', () => {
    const md = ['# Title', '', 'Hello **world**', '', '- one', '- two', '', '1. first', '2. second', '', '```js', 'const a = 1;', '```', '', '> quoted', '', '---'].join('\n');
    expect(parseMarkdownBlocks(md)).toEqual([
      { type: 'heading', level: 1, text: 'Title' },
      { type: 'paragraph', text: 'Hello **world**' },
      { type: 'list', ordered: false, items: ['one', 'two'] },
      { type: 'list', ordered: true, items: ['first', 'second'] },
      { type: 'code', lang: 'js', code: 'const a = 1;' },
      { type: 'quote', text: 'quoted' },
      { type: 'divider' },
    ]);
  });

  it('keeps an unclosed fence while the reply is still streaming', () => {
    expect(parseMarkdownBlocks('text\n```\nline 1\nline 2')).toEqual([
      { type: 'paragraph', text: 'text' },
      { type: 'code', lang: '', code: 'line 1\nline 2' },
    ]);
  });

  it('parses inline code, bold, italic and links', () => {
    expect(parseInline('a `b` **c** *d* [e](https://f.example)')).toEqual([
      { type: 'text', text: 'a ' },
      { type: 'code', text: 'b' },
      { type: 'text', text: ' ' },
      { type: 'bold', text: 'c' },
      { type: 'text', text: ' ' },
      { type: 'italic', text: 'd' },
      { type: 'text', text: ' ' },
      { type: 'link', text: 'e', href: 'https://f.example' },
    ]);
  });

  it('leaves plain text untouched', () => {
    expect(parseInline('plain text')).toEqual([{ type: 'text', text: 'plain text' }]);
  });
});

describe('format helpers', () => {
  const now = new Date('2026-12-26T12:00:00Z');
  it('formats relative time buckets', () => {
    expect(relativeTime('2026-12-26T11:59:40Z', now)).toBe('now');
    expect(relativeTime('2026-12-26T11:55:00Z', now)).toBe('5m');
    expect(relativeTime('2026-12-26T09:00:00Z', now)).toBe('3h');
    expect(relativeTime('2026-12-24T12:00:00Z', now)).toBe('2d');
    expect(relativeTime('2026-12-01T12:00:00Z', now)).toContain('1');
    expect(relativeTime(null, now)).toBe('');
    expect(relativeTime('not a date', now)).toBe('');
  });

  it('masks the token for display', () => {
    expect(maskToken('')).toBe('None');
    expect(maskToken('abc')).toBe('••••••');
    expect(maskToken('abcdefghij')).toBe('abc…ij');
  });
});
