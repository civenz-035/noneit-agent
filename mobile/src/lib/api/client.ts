import type {
  Connection,
  HealthResponse,
  PendingApproval,
  PostMessageBody,
  PostMessageResponse,
  SessionListResponse,
  SessionSnapshot,
  SessionSummary,
  SharedStatus,
} from './types';

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

// Statuses where the server's own detail is less useful than a plain hint.
const AUTH_STATUS_HINTS: Record<number, { message: string; code: string }> = {
  401: { message: 'The server rejected the token. Check it in Settings.', code: 'unauthorized' },
  403: { message: 'This token is not allowed to do that (read-only token?).', code: 'forbidden' },
};

function describeDetail(detail: unknown): { message: string; code?: string } | null {
  if (typeof detail === 'string' && detail.trim()) return { message: detail.trim() };
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: string } | undefined;
    if (first?.msg) return { message: first.msg };
  }
  if (detail && typeof detail === 'object') {
    const obj = detail as { message?: unknown; code?: unknown };
    if (typeof obj.message === 'string') {
      return { message: obj.message, code: typeof obj.code === 'string' ? obj.code : undefined };
    }
  }
  return null;
}

async function errorFromResponse(response: Response): Promise<ApiError> {
  let message = `Server error (${response.status})`;
  let code: string | undefined;
  try {
    const text = await response.text();
    if (text) {
      const body = JSON.parse(text) as { detail?: unknown };
      const described = describeDetail(body.detail);
      if (described) {
        message = described.message;
        code = described.code;
      }
    }
  } catch {
    // Keep the generic message when the body is not JSON.
  }
  const authHint = AUTH_STATUS_HINTS[response.status];
  if (authHint) return new ApiError(authHint.message, response.status, authHint.code);
  return new ApiError(message, response.status, code);
}

export function buildApiUrl(baseUrl: string, path: string): string {
  return `${baseUrl.replace(/\/+$/, '')}${path}`;
}

export function createApi(connection: Connection, fetchImpl: FetchLike = fetch) {
  const base = connection.baseUrl.replace(/\/+$/, '');

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
      ...(connection.token ? { Authorization: `Bearer ${connection.token}` } : {}),
    };
    if (init.body) headers['Content-Type'] = 'application/json';
    let response: Response;
    try {
      response = await fetchImpl(buildApiUrl(base, path), { ...init, headers });
    } catch {
      throw new ApiError('Cannot reach the server. Check the address and your connection.', 0, 'network');
    }
    if (!response.ok) throw await errorFromResponse(response);
    if (response.status === 204) return undefined as T;
    const text = await response.text();
    return (text ? JSON.parse(text) : undefined) as T;
  }

  const sessionPath = (id: string) => `/api/shared/sessions/${encodeURIComponent(id)}`;

  return {
    health: () => request<HealthResponse>('/api/health'),
    status: () => request<SharedStatus>('/api/shared/status'),
    listSessions: async (): Promise<SessionSummary[]> => {
      const body = await request<SessionListResponse>('/api/shared/sessions');
      return Array.isArray(body?.sessions) ? body.sessions : [];
    },
    createSession: (sessionId?: string) =>
      request<SessionSnapshot>('/api/shared/sessions', {
        method: 'POST',
        body: JSON.stringify(sessionId ? { session_id: sessionId } : {}),
      }),
    getSession: (id: string) => request<SessionSnapshot>(sessionPath(id)),
    renameSession: (id: string, title: string) =>
      request<SessionSnapshot>(sessionPath(id), { method: 'PATCH', body: JSON.stringify({ title }) }),
    deleteSession: (id: string) =>
      request<{ session_id: string; deleted: boolean }>(sessionPath(id), { method: 'DELETE' }),
    postMessage: (id: string, body: PostMessageBody) =>
      request<PostMessageResponse>(`${sessionPath(id)}/messages`, {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    cancelTurn: (id: string) =>
      request<{ session_id: string; cancelled: boolean }>(`${sessionPath(id)}/cancel`, { method: 'POST' }),
    resolveApproval: (id: string, runId: string, approved: boolean, reason?: string, clientId?: string) =>
      request<PostMessageResponse>(`${sessionPath(id)}/approvals/${encodeURIComponent(runId)}`, {
        method: 'POST',
        body: JSON.stringify({ approved, reason, client_id: clientId }),
      }),
  };
}

export type AgentApi = ReturnType<typeof createApi>;

/** Approval cards arrive in two shapes (snapshot and SSE); keep the useful fields. */
export function normalizeApproval(input: {
  run_id?: unknown;
  approval_run_id?: unknown;
  pending_tool_calls?: unknown;
}): PendingApproval | null {
  const runId = String(input.run_id ?? input.approval_run_id ?? '');
  if (!runId) return null;
  const calls = Array.isArray(input.pending_tool_calls) ? input.pending_tool_calls : [];
  return {
    run_id: runId,
    pending_tool_calls: calls
      .filter((item): item is Record<string, unknown> => !!item && typeof item === 'object')
      .map((item) => ({
        id: typeof item.id === 'string' ? item.id : undefined,
        name: String(item.name ?? 'tool'),
        arguments: item.arguments ?? item.args ?? {},
      })),
  };
}
