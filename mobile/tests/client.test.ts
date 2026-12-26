import { ApiError, buildApiUrl, createApi, normalizeApproval } from '../src/lib/api/client';

function jsonResponse(status: number, body: unknown, ok = status >= 200 && status < 300): Response {
  return {
    ok,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  } as unknown as Response;
}

function textResponse(status: number, body: string): Response {
  return { ok: status >= 200 && status < 300, status, text: async () => body } as unknown as Response;
}

describe('buildApiUrl', () => {
  it('strips trailing slashes from the base url', () => {
    expect(buildApiUrl('http://agent.local:8000/', '/api/health')).toBe('http://agent.local:8000/api/health');
    expect(buildApiUrl('http://agent.local:8000', '/api/health')).toBe('http://agent.local:8000/api/health');
  });
});

describe('createApi', () => {
  it('sends the bearer token and parses the JSON body', async () => {
    const fetchImpl = jest.fn(async () => jsonResponse(200, { sessions: [{ session_id: 'a', title: 'A', message_count: 1 }] }));
    const api = createApi({ baseUrl: 'http://x:1', token: 'tok' }, fetchImpl as never);
    const sessions = await api.listSessions();
    expect(sessions).toHaveLength(1);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('http://x:1/api/shared/sessions');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok');
    expect((init.headers as Record<string, string>)['Content-Type']).toBeUndefined();
  });

  it('omits the Authorization header when no token is saved', async () => {
    const fetchImpl = jest.fn(async () => jsonResponse(200, { status: 'ok', service: 'noneit-agent', version: '0.1.0' }));
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    await api.health();
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it('posts a JSON body with a content type and encodes the session id in the path', async () => {
    const fetchImpl = jest.fn(async () => jsonResponse(202, { session_id: 'par:1', turn_id: 't1' }));
    const api = createApi({ baseUrl: 'http://x:1', token: 'tok' }, fetchImpl as never);
    await api.postMessage('par:1', { prompt: 'hi', client_id: 'dev', message_id: 'm_1' });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('http://x:1/api/shared/sessions/par%3A1/messages');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(JSON.parse(init.body as string)).toEqual({ prompt: 'hi', client_id: 'dev', message_id: 'm_1' });
  });

  it('turns a network failure into an ApiError with status 0', async () => {
    const fetchImpl = jest.fn(async () => {
      throw new TypeError('Network request failed');
    });
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    await expect(api.listSessions()).rejects.toMatchObject({ status: 0, code: 'network' });
  });

  it('uses the server detail string for a failing status', async () => {
    const fetchImpl = jest.fn(async () => jsonResponse(400, { detail: 'prompt must not be empty' }));
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    await expect(api.createSession()).rejects.toMatchObject({ status: 400, message: 'prompt must not be empty' });
  });

  it('reads a structured detail object with code (session busy)', async () => {
    const fetchImpl = jest.fn(async () =>
      jsonResponse(409, { detail: { message: 'This session is already running a turn.', code: 'session_busy' } }),
    );
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    const error = await api.cancelTurn('s1').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: 'session_busy' });
  });

  it('reads the first validation message from a list detail', async () => {
    const fetchImpl = jest.fn(async () => jsonResponse(422, { detail: [{ msg: 'field required' }] }));
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    await expect(api.status()).rejects.toMatchObject({ status: 422, message: 'field required' });
  });

  it('falls back to a generic message when the error body is not JSON', async () => {
    const fetchImpl = jest.fn(async () => textResponse(502, '<html>bad gateway</html>'));
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    await expect(api.status()).rejects.toMatchObject({ status: 502, message: 'Server error (502)' });
  });

  it('returns undefined for an empty 204 body', async () => {
    const fetchImpl = jest.fn(async () => ({ ok: true, status: 204, text: async () => '' }) as unknown as Response);
    const api = createApi({ baseUrl: 'http://x:1', token: '' }, fetchImpl as never);
    await expect(api.deleteSession('s1')).resolves.toBeUndefined();
  });
});

describe('normalizeApproval', () => {
  it('keeps run id and tool calls, accepting either arguments field', () => {
    const approval = normalizeApproval({
      run_id: 'r1',
      pending_tool_calls: [{ id: 'c1', name: 'run_command', arguments: '{"command":"ls"}' }, { name: 'write_file', args: { path: 'a' } }],
    });
    expect(approval).toEqual({
      run_id: 'r1',
      pending_tool_calls: [
        { id: 'c1', name: 'run_command', arguments: '{"command":"ls"}' },
        { id: undefined, name: 'write_file', arguments: { path: 'a' } },
      ],
    });
  });

  it('returns null without a run id', () => {
    expect(normalizeApproval({ pending_tool_calls: [] })).toBeNull();
  });
});
