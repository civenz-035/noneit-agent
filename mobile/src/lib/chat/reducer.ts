import { normalizeApproval } from '../api/client';
import type { HistoryMessage, PendingApproval, SessionEvent, SessionSnapshot } from '../api/types';

export type ChatStreamStatus = 'connecting' | 'live' | 'reconnecting' | 'offline';

export type ToolActivity = {
  kind: 'tool';
  id: string;
  name: string;
  args: string;
  output?: string;
  isError?: boolean;
  running: boolean;
};

export type NoteActivity = {
  kind: 'note';
  id: string;
  text: string;
};

export type Activity = ToolActivity | NoteActivity;

export type ChatMessage = {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  streaming?: boolean;
  pending?: boolean;
  failed?: boolean;
  error?: string;
  clientMessageId?: string;
  activities?: Activity[];
  stopReason?: string;
  notice?: string;
};

export type ActiveTurn = {
  turnId: string;
  clientId?: string;
  runId?: string;
};

export type ChatState = {
  messages: ChatMessage[];
  approvals: PendingApproval[];
  activeTurn: ActiveTurn | null;
  continuationId: string | null;
  lastEventId: number;
  stream: ChatStreamStatus;
};

export const emptyChatState: ChatState = {
  messages: [],
  approvals: [],
  activeTurn: null,
  continuationId: null,
  lastEventId: 0,
  stream: 'connecting',
};

export type ChatAction =
  | { type: 'cached'; messages: ChatMessage[]; lastEventId: number }
  | { type: 'snapshot'; snapshot: SessionSnapshot }
  | { type: 'streamStatus'; status: ChatStreamStatus }
  | { type: 'optimisticSend'; messageId: string; clientId: string; text: string }
  | { type: 'retrySend'; messageId: string }
  | { type: 'sendFailed'; messageId: string; error: string }
  | { type: 'approvalResolved'; runId: string }
  | { type: 'approvalFailed'; approval: PendingApproval }
  | { type: 'event'; event: SessionEvent };

const STOP_NOTICES: Record<string, string> = {
  cancelled: 'Stopped.',
  max_steps: 'Stopped after reaching the step limit.',
  repeated_errors: 'Stopped after repeated tool errors.',
  stuck_loop: 'Stopped because the same tool call kept repeating.',
  timeout: 'Stopped: the run timed out.',
  plan_ready: 'Plan ready — approve it to let the agent run.',
};

function prettyJson(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return '';
    try {
      return JSON.stringify(JSON.parse(trimmed), null, 2);
    } catch {
      return value;
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function textFromHistory(content: unknown): string {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) {
    return content
      .map((part) => (part && typeof part === 'object' && typeof (part as { text?: unknown }).text === 'string' ? (part as { text: string }).text : ''))
      .filter(Boolean)
      .join('\n');
  }
  return '';
}

export function historyToMessages(history: HistoryMessage[] | undefined): ChatMessage[] {
  const out: ChatMessage[] = [];
  (history ?? []).forEach((item, index) => {
    if (item.role !== 'user' && item.role !== 'assistant') return;
    const text = textFromHistory(item.content);
    if (!text.trim()) return;
    out.push({ id: `hist:${index}`, role: item.role, text });
  });
  return out;
}

function applySnapshot(state: ChatState, snapshot: SessionSnapshot): ChatState {
  const messages = historyToMessages(snapshot.messages);
  for (const local of state.messages) {
    if (local.role !== 'user' || (!local.failed && !local.pending)) continue;
    if (!messages.some((m) => m.role === 'user' && m.text === local.text)) messages.push(local);
  }
  const seen = new Set<string>();
  const approvals: PendingApproval[] = [];
  for (const raw of snapshot.pending_approvals ?? []) {
    const norm = normalizeApproval(raw as unknown as Record<string, unknown>);
    if (norm && !seen.has(norm.run_id)) {
      seen.add(norm.run_id);
      approvals.push(norm);
    }
  }
  const activeTurn: ActiveTurn | null = snapshot.active_turn
    ? {
        turnId: snapshot.active_turn.turn_id ?? '',
        clientId: snapshot.active_turn.client_id ?? undefined,
        runId: snapshot.active_turn.run_id ?? undefined,
      }
    : null;
  return {
    ...state,
    messages,
    approvals,
    activeTurn,
    lastEventId: snapshot.last_event_id ?? state.lastEventId,
  };
}

function updateMessage(
  state: ChatState,
  index: number,
  patch: Partial<ChatMessage> | ((message: ChatMessage) => Partial<ChatMessage>),
): ChatState {
  const current = state.messages[index];
  if (!current) return state;
  const next = { ...current, ...(typeof patch === 'function' ? patch(current) : patch) };
  const messages = state.messages.slice();
  messages[index] = next;
  return { ...state, messages };
}

type EnsureResult = { state: ChatState; index: number };

function ensureAssistant(state: ChatState): EnsureResult {
  const turnId = state.activeTurn?.turnId ?? '';
  const candidates = [turnId ? `turn:${turnId}` : '', state.continuationId ?? ''].filter(Boolean);
  for (const id of candidates) {
    const index = state.messages.findIndex((m) => m.id === id);
    if (index !== -1) {
      const message = state.messages[index];
      if (!message.streaming) {
        return { state: updateMessage(state, index, { streaming: true }), index };
      }
      return { state, index };
    }
  }
  if (candidates.length === 0) {
    for (let i = state.messages.length - 1; i >= 0; i -= 1) {
      const message = state.messages[i];
      if (message.role === 'assistant' && (message.streaming || message.stopReason === 'awaiting_approval')) {
        return { state: message.streaming ? state : updateMessage(state, i, { streaming: true }), index: i };
      }
    }
  }
  const id = candidates[0] ?? `turn:live`;
  const message: ChatMessage = { id, role: 'assistant', text: '', streaming: true, activities: [] };
  return { state: { ...state, messages: [...state.messages, message] }, index: state.messages.length };
}

function appendActivity(state: ChatState, index: number, activity: Activity): ChatState {
  return updateMessage(state, index, (message) => ({
    activities: [...(message.activities ?? []), activity],
  }));
}

function finalizeAssistant(
  state: ChatState,
  opts: { stopReason?: string; error?: string; notice?: string; answer?: string },
): ChatState {
  let next: EnsureResult = ensureAssistant(state);
  let working = next.state;
  const current = working.messages[next.index];
  const patch: Partial<ChatMessage> = { streaming: false };
  if (opts.stopReason) patch.stopReason = opts.stopReason;
  if (opts.error) patch.error = opts.error;
  if (opts.notice) patch.notice = opts.notice;
  if (opts.answer && !current.text.trim()) patch.text = opts.answer;
  working = updateMessage(working, next.index, patch);
  // Drop an assistant bubble that stayed completely empty.
  const updated = working.messages[next.index];
  if (!updated.text.trim() && (updated.activities ?? []).length === 0 && !updated.error) {
    working = { ...working, messages: working.messages.filter((_, i) => i !== next.index) };
  }
  return { ...working, activeTurn: null, continuationId: opts.stopReason === 'awaiting_approval' ? working.continuationId ?? updated.id : null };
}

function applyEvent(state: ChatState, event: SessionEvent): ChatState {
  const data = event.data ?? {};
  const base: ChatState = {
    ...state,
    lastEventId: Math.max(state.lastEventId, event.event_id),
  };

  switch (event.event) {
    case 'user_message': {
      const messageId = typeof data.message_id === 'string' ? data.message_id : '';
      const content = typeof data.content === 'string' ? data.content : '';
      const clientId = typeof data.client_id === 'string' ? data.client_id : '';
      const index = messageId
        ? state.messages.findIndex((m) => m.id === messageId || m.clientMessageId === messageId)
        : -1;
      if (index !== -1) {
        return updateMessage(base, index, (m) => ({
          text: content || m.text,
          pending: false,
          failed: false,
          error: undefined,
          clientMessageId: clientId || m.clientMessageId,
        }));
      }
      const lastUser = [...state.messages].reverse().find((m) => m.role === 'user');
      if (lastUser && lastUser.text === content && !lastUser.failed) return base;
      return {
        ...base,
        messages: [
          ...state.messages,
          {
            id: messageId || `user:${event.event_id}`,
            role: 'user',
            text: content,
            clientMessageId: clientId || undefined,
          },
        ],
      };
    }

    case 'turn_started': {
      const turnId = typeof data.turn_id === 'string' ? data.turn_id : '';
      return {
        ...base,
        activeTurn: {
          turnId,
          clientId: typeof data.client_id === 'string' ? data.client_id : undefined,
          runId: typeof data.run_id === 'string' ? data.run_id : undefined,
        },
      };
    }

    case 'token': {
      const text = typeof data.text === 'string' ? data.text : '';
      if (!text) return base;
      const ensured = ensureAssistant(base);
      return updateMessage(ensured.state, ensured.index, (m) => ({ text: m.text + text }));
    }

    case 'tool_start': {
      const name = typeof data.name === 'string' ? data.name : 'tool';
      const id = String(data.tool_call_id ?? `${name}:${event.event_id}`);
      const ensured = ensureAssistant(base);
      if ((ensured.state.messages[ensured.index].activities ?? []).some((a) => a.id === id)) {
        return ensured.state;
      }
      return appendActivity(ensured.state, ensured.index, {
        kind: 'tool',
        id,
        name,
        args: prettyJson(data.arguments),
        running: true,
      });
    }

    case 'tool_end': {
      const name = typeof data.name === 'string' ? data.name : 'tool';
      const id = String(data.tool_call_id ?? '');
      const output = typeof data.output === 'string' ? data.output : prettyJson(data.output);
      const isError = Boolean(data.is_error);
      const ensured = ensureAssistant(base);
      const activities = ensured.state.messages[ensured.index].activities ?? [];
      let match = id ? activities.findIndex((a) => a.kind === 'tool' && a.id === id) : -1;
      if (match === -1) {
        for (let i = activities.length - 1; i >= 0; i -= 1) {
          const a = activities[i];
          if (a.kind === 'tool' && a.name === name && a.running) {
            match = i;
            break;
          }
        }
      }
      if (match === -1) {
        return appendActivity(ensured.state, ensured.index, {
          kind: 'tool',
          id: id || `${name}:${event.event_id}`,
          name,
          args: '',
          output,
          isError,
          running: false,
        });
      }
      return updateMessage(ensured.state, ensured.index, (m) => {
        const next = (m.activities ?? []).slice();
        const current = next[match] as ToolActivity;
        next[match] = { ...current, running: false, output, isError };
        return { activities: next };
      });
    }

    case 'notice': {
      const text = typeof data.message === 'string' ? data.message : '';
      if (!text) return base;
      const ensured = ensureAssistant(base);
      return appendActivity(ensured.state, ensured.index, {
        kind: 'note',
        id: `note:${event.event_id}`,
        text,
      });
    }

    case 'worker_selected': {
      const worker = data.worker ?? data.name ?? data.label;
      if (typeof worker !== 'string' || !worker) return base;
      const ensured = ensureAssistant(base);
      return appendActivity(ensured.state, ensured.index, {
        kind: 'note',
        id: `worker:${event.event_id}`,
        text: `Worker: ${worker}`,
      });
    }

    case 'approval_required': {
      const approval = normalizeApproval(data);
      const ensured = ensureAssistant(base);
      const paused = updateMessage(ensured.state, ensured.index, { streaming: false });
      let approvals = paused.approvals;
      if (approval) {
        const existing = approvals.find((a) => a.run_id === approval.run_id);
        const merged =
          approval.pending_tool_calls.length === 0 && existing ? { ...approval, pending_tool_calls: existing.pending_tool_calls } : approval;
        approvals = [...approvals.filter((a) => a.run_id !== approval.run_id), merged];
      }
      return { ...paused, approvals, continuationId: paused.messages[ensured.index]?.id ?? paused.continuationId };
    }

    case 'approval_resolved': {
      const runId = String(data.run_id ?? data.approval_run_id ?? '');
      if (!runId) return base;
      return { ...base, approvals: base.approvals.filter((a) => a.run_id !== runId) };
    }

    case 'turn_complete': {
      const stopReason = typeof data.stop_reason === 'string' ? data.stop_reason : 'complete';
      const answer = typeof data.answer === 'string' ? data.answer : '';
      if (stopReason === 'awaiting_approval') {
        const ensured = ensureAssistant(base);
        const paused = updateMessage(ensured.state, ensured.index, { streaming: false, stopReason });
        return {
          ...paused,
          activeTurn: null,
          continuationId: paused.messages[ensured.index]?.id ?? paused.continuationId,
        };
      }
      return finalizeAssistant(base, {
        stopReason,
        answer,
        notice: STOP_NOTICES[stopReason],
      });
    }

    case 'turn_cancelled':
      return finalizeAssistant(base, { stopReason: 'cancelled', notice: STOP_NOTICES.cancelled });

    case 'turn_error': {
      const detail =
        (typeof data.detail === 'string' && data.detail) ||
        (typeof data.message === 'string' && data.message) ||
        'The run failed.';
      return finalizeAssistant(base, { stopReason: 'error', error: detail });
    }

    default:
      return base;
  }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'cached':
      if (state.messages.length > 0 || state.lastEventId > 0) return state;
      return { ...state, messages: action.messages, lastEventId: action.lastEventId };
    case 'snapshot':
      return applySnapshot(state, action.snapshot);
    case 'streamStatus':
      return state.stream === action.status ? state : { ...state, stream: action.status };
    case 'optimisticSend': {
      const existing = state.messages.findIndex((m) => m.id === action.messageId);
      if (existing !== -1) {
        return updateMessage(state, existing, { pending: true, failed: false, error: undefined, text: action.text });
      }
      return {
        ...state,
        messages: [
          ...state.messages,
          {
            id: action.messageId,
            role: 'user',
            text: action.text,
            pending: true,
            clientMessageId: action.clientId,
          },
        ],
      };
    }
    case 'retrySend': {
      const index = state.messages.findIndex((m) => m.id === action.messageId);
      if (index === -1) return state;
      return updateMessage(state, index, { pending: true, failed: false, error: undefined });
    }
    case 'sendFailed': {
      const index = state.messages.findIndex((m) => m.id === action.messageId);
      if (index === -1) return state;
      return updateMessage(state, index, { pending: false, failed: true, error: action.error });
    }
    case 'approvalResolved':
      return { ...state, approvals: state.approvals.filter((a) => a.run_id !== action.runId) };
    case 'approvalFailed': {
      const exists = state.approvals.some((a) => a.run_id === action.approval.run_id);
      return {
        ...state,
        approvals: exists ? state.approvals : [...state.approvals, action.approval],
      };
    }
    case 'event':
      return applyEvent(state, action.event);
    default:
      return state;
  }
}

/** The event cursor to resume from: during an active turn, replay from its first event. */
export function resumeAfter(snapshot: SessionSnapshot): number {
  const start = snapshot.active_turn?.start_event_id;
  if (typeof start === 'number' && start > 0) return start - 1;
  return snapshot.last_event_id ?? 0;
}
