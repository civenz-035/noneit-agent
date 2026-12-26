import type { SessionEvent, SessionSnapshot } from '../src/lib/api/types';
import { chatReducer, emptyChatState, resumeAfter, type ChatState } from '../src/lib/chat/reducer';

function ev(event: string, event_id: number, data: Record<string, unknown> = {}): SessionEvent {
  return { event, event_id, session_id: 's1', data };
}

function run(state: ChatState, ...events: SessionEvent[]): ChatState {
  return events.reduce((acc, e) => chatReducer(acc, { type: 'event', event: e }), state);
}

function snapshot(partial: Partial<SessionSnapshot> = {}): SessionSnapshot {
  return {
    session_id: 's1',
    exists: true,
    title: 'Chat',
    messages: [],
    pending_approvals: [],
    last_event_id: 0,
    ...partial,
  };
}

describe('chatReducer', () => {
  it('streams a full turn: optimistic send, tokens, tool steps, completion', () => {
    let state = chatReducer(emptyChatState, { type: 'optimisticSend', messageId: 'm_1', clientId: 'dev', text: 'hi' });
    expect(state.messages[0]).toMatchObject({ id: 'm_1', role: 'user', pending: true });

    state = run(
      state,
      ev('user_message', 1, { message_id: 'm_1', client_id: 'dev', content: 'hi' }),
      ev('turn_started', 2, { turn_id: 't1', client_id: 'dev' }),
      ev('token', 3, { text: 'Hel' }),
      ev('token', 4, { text: 'lo' }),
      ev('tool_start', 5, { tool_call_id: 'c1', name: 'calculator', arguments: '{"expression":"1+1"}' }),
      ev('tool_end', 6, { tool_call_id: 'c1', name: 'calculator', output: '2' }),
      ev('token', 7, { text: ' done' }),
      ev('turn_complete', 8, { stop_reason: 'complete', answer: 'Hello done' }),
    );

    expect(state.messages).toHaveLength(2);
    expect(state.messages[0]).toMatchObject({ id: 'm_1', pending: false, failed: false });
    const assistant = state.messages[1];
    expect(assistant.text).toBe('Hello done');
    expect(assistant.streaming).toBe(false);
    expect(assistant.stopReason).toBe('complete');
    expect(assistant.activities).toEqual([
      { kind: 'tool', id: 'c1', name: 'calculator', args: '{\n  "expression": "1+1"\n}', output: '2', isError: false, running: false },
    ]);
    expect(state.lastEventId).toBe(8);
    expect(state.activeTurn).toBeNull();
  });

  it('does not duplicate a user message that arrives from the event log', () => {
    let state = chatReducer(emptyChatState, { type: 'optimisticSend', messageId: 'm_1', clientId: 'dev', text: 'hi' });
    state = run(
      state,
      ev('user_message', 1, { message_id: 'm_1', client_id: 'dev', content: 'hi' }),
      ev('user_message', 2, { message_id: 'm_1', client_id: 'dev', content: 'hi' }),
    );
    expect(state.messages.filter((m) => m.role === 'user')).toHaveLength(1);
  });

  it('skips a replayed user_message already present in snapshot history', () => {
    let state = chatReducer(emptyChatState, {
      type: 'snapshot',
      snapshot: snapshot({ messages: [{ role: 'user', content: 'hi' }], last_event_id: 2 }),
    });
    state = run(state, ev('user_message', 1, { message_id: 'other', client_id: 'other-device', content: 'hi' }));
    expect(state.messages).toHaveLength(1);
  });

  it('adds another device\'s message as a user bubble', () => {
    let state = chatReducer(emptyChatState, { type: 'snapshot', snapshot: snapshot() });
    state = run(state, ev('user_message', 1, { message_id: 'm_9', client_id: 'phone', content: 'from phone' }));
    expect(state.messages).toEqual([
      { id: 'm_9', role: 'user', text: 'from phone', clientMessageId: 'phone' },
    ]);
  });

  it('marks a failed send and clears the flag on retry', () => {
    let state = chatReducer(emptyChatState, { type: 'optimisticSend', messageId: 'm_1', clientId: 'dev', text: 'hi' });
    state = chatReducer(state, { type: 'sendFailed', messageId: 'm_1', error: 'Not sent' });
    expect(state.messages[0]).toMatchObject({ failed: true, pending: false, error: 'Not sent' });
    state = chatReducer(state, { type: 'retrySend', messageId: 'm_1' });
    expect(state.messages[0]).toMatchObject({ failed: false, pending: true, error: undefined });
    expect(state.messages).toHaveLength(1);
  });

  it('pauses on approval, then continues in the same bubble after approval', () => {
    let state = chatReducer(emptyChatState, { type: 'optimisticSend', messageId: 'm_1', clientId: 'dev', text: 'write file' });
    state = run(
      state,
      ev('user_message', 1, { message_id: 'm_1', content: 'write file' }),
      ev('turn_started', 2, { turn_id: 't1' }),
      ev('token', 3, { text: 'Let me write it. ' }),
      ev('tool_start', 4, { tool_call_id: 'c1', name: 'write_file', arguments: { path: 'a.txt' } }),
      ev('approval_required', 5, {
        run_id: 'run_1',
        pending_tool_calls: [{ id: 'c1', name: 'write_file', arguments: { path: 'a.txt' } }],
      }),
      ev('turn_complete', 6, { stop_reason: 'awaiting_approval' }),
    );

    expect(state.approvals).toHaveLength(1);
    expect(state.approvals[0].run_id).toBe('run_1');
    expect(state.approvals[0].pending_tool_calls[0].name).toBe('write_file');
    const bubbleId = state.messages[1].id;
    expect(state.messages[1].streaming).toBe(false);
    expect(state.messages[1].stopReason).toBe('awaiting_approval');
    expect(state.continuationId).toBe(bubbleId);

    state = chatReducer(state, { type: 'approvalResolved', runId: 'run_1' });
    expect(state.approvals).toHaveLength(0);

    state = run(
      state,
      ev('turn_started', 7, { turn_id: 't2' }),
      ev('token', 8, { text: 'Done.' }),
      ev('turn_complete', 9, { stop_reason: 'complete', answer: 'Let me write it. Done.' }),
    );
    expect(state.messages).toHaveLength(2);
    expect(state.messages[1].id).toBe(bubbleId);
    expect(state.messages[1].text).toBe('Let me write it. Done.');
    expect(state.continuationId).toBeNull();
  });

  it('restores a pending approval from the snapshot', () => {
    const state = chatReducer(emptyChatState, {
      type: 'snapshot',
      snapshot: snapshot({
        messages: [{ role: 'assistant', content: 'Waiting' }],
        pending_approvals: [{ run_id: 'run_1', pending_tool_calls: [{ name: 'run_command', arguments: '{"command":"ls"}' }] }],
      }),
    });
    expect(state.approvals[0].pending_tool_calls[0].arguments).toBe('{"command":"ls"}');
    // the same event arriving twice keeps one approval
    const again = run(state, ev('approval_required', 5, { run_id: 'run_1', pending_tool_calls: [] }));
    expect(again.approvals).toHaveLength(1);
    expect(again.approvals[0].pending_tool_calls).toHaveLength(1);
  });

  it('shows run errors and notices on the assistant bubble', () => {
    let state = chatReducer(emptyChatState, { type: 'snapshot', snapshot: snapshot() });
    state = run(state, ev('turn_error', 1, { detail: 'All connection attempts failed' }));
    expect(state.messages[0].error).toBe('All connection attempts failed');
    expect(state.messages[0].streaming).toBe(false);

    state = run(state, ev('turn_started', 2, { turn_id: 't2' }), ev('token', 3, { text: 'partial' }), ev('turn_cancelled', 4, {}));
    expect(state.messages[1]).toMatchObject({ text: 'partial', stopReason: 'cancelled', notice: 'Stopped.', streaming: false });
  });

  it('drops an empty assistant bubble when a turn fails before any text', () => {
    let state = chatReducer(emptyChatState, { type: 'snapshot', snapshot: snapshot() });
    state = run(state, ev('turn_started', 1, { turn_id: 't1' }), ev('turn_complete', 2, { stop_reason: 'complete', answer: '' }));
    expect(state.messages).toHaveLength(0);
  });

  it('uses the answer for command replies that never stream tokens', () => {
    let state = chatReducer(emptyChatState, { type: 'snapshot', snapshot: snapshot() });
    state = run(state, ev('turn_complete', 1, { stop_reason: 'complete', answer: '/help output' }));
    expect(state.messages[0].text).toBe('/help output');
  });

  it('adds worker and notice events as notes', () => {
    let state = chatReducer(emptyChatState, { type: 'snapshot', snapshot: snapshot() });
    state = run(
      state,
      ev('turn_started', 1, { turn_id: 't1' }),
      ev('worker_selected', 2, { worker: 'researcher' }),
      ev('notice', 3, { message: 'Using vision model' }),
    );
    expect(state.messages[0].activities).toEqual([
      { kind: 'note', id: 'worker:2', text: 'Worker: researcher' },
      { kind: 'note', id: 'note:3', text: 'Using vision model' },
    ]);
  });

  it('keeps failed local messages across a snapshot refresh', () => {
    let state = chatReducer(emptyChatState, { type: 'snapshot', snapshot: snapshot() });
    state = chatReducer(state, { type: 'optimisticSend', messageId: 'm_1', clientId: 'dev', text: 'lost?' });
    state = chatReducer(state, { type: 'sendFailed', messageId: 'm_1', error: 'offline' });
    state = chatReducer(state, { type: 'snapshot', snapshot: snapshot({ messages: [{ role: 'user', content: 'older' }] }) });
    expect(state.messages.map((m) => m.text)).toEqual(['older', 'lost?']);
  });

  it('restores a cached transcript only into an empty state', () => {
    let state = chatReducer(emptyChatState, {
      type: 'cached',
      messages: [{ id: 'hist:0', role: 'user', text: 'saved' }],
      lastEventId: 5,
    });
    expect(state.messages).toHaveLength(1);
    expect(state.lastEventId).toBe(5);
    state = chatReducer(state, { type: 'cached', messages: [], lastEventId: 1 });
    expect(state.messages).toHaveLength(1);
    expect(state.lastEventId).toBe(5);
  });

  it('resumes an active turn from its first event', () => {
    expect(resumeAfter(snapshot({ last_event_id: 40 }))).toBe(40);
    expect(resumeAfter(snapshot({ last_event_id: 40, active_turn: { turn_id: 't1', start_event_id: 31 } }))).toBe(30);
  });
});
