import { useCallback, useEffect, useReducer, useRef, useState } from 'react';

import { ApiError } from '../api/client';
import { streamSessionEvents } from '../api/stream';
import type { PendingApproval, SessionSnapshot } from '../api/types';
import { useConnection } from '../connection';
import { loadChatCache, randomHex, saveChatCache } from '../storage/cache';
import { chatReducer, emptyChatState, resumeAfter } from './reducer';

function friendlySendError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return 'Another reply is still running. Stop it first, then send again.';
    if (error.status === 0) return 'Not sent — no connection to the server. Tap to retry.';
    return error.message;
  }
  return error instanceof Error ? error.message : 'Could not send the message.';
}

export function useChat(sessionId: string) {
  const { connection, api, clientId } = useConnection();
  const [state, dispatch] = useReducer(chatReducer, emptyChatState);
  const [title, setTitle] = useState('');
  const [snapshotLoaded, setSnapshotLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  // Load cached transcript first so the conversation is readable offline,
  // then fetch the real snapshot and attach the live event stream.
  useEffect(() => {
    if (!connection || !sessionId) return;
    let cancelled = false;
    loadChatCache(connection.baseUrl, sessionId).then((cached) => {
      if (!cancelled && cached) {
        dispatch({ type: 'cached', messages: cached.messages, lastEventId: cached.lastEventId });
      }
    });
    return () => {
      cancelled = true;
    };
  }, [connection, sessionId]);

  useEffect(() => {
    if (!api || !connection || !sessionId) return;
    let cancelled = false;
    const controller = new AbortController();
    setFatal(null);

    const start = async () => {
      let snapshot: SessionSnapshot | null = null;
      let lastError: unknown = null;
      for (let attempt = 0; attempt < 3 && !cancelled; attempt += 1) {
        try {
          snapshot = await api.getSession(sessionId);
          break;
        } catch (error) {
          lastError = error;
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) break;
          await new Promise((resolve) => setTimeout(resolve, 1500 * (attempt + 1)));
          if (controller.signal.aborted) return;
        }
      }
      if (cancelled || controller.signal.aborted) return;
      if (!snapshot) {
        dispatch({ type: 'streamStatus', status: 'offline' });
        setLoadError(
          lastError instanceof ApiError && lastError.status >= 400 && lastError.status < 500
            ? lastError.message
            : 'Showing the saved copy — cannot reach the server right now.',
        );
        return;
      }
      setLoadError(null);
      setSnapshotLoaded(true);
      setTitle(snapshot.title || '');
      dispatch({ type: 'snapshot', snapshot });

      await streamSessionEvents(
        connection,
        sessionId,
        {
          onEvent: (event) => dispatch({ type: 'event', event }),
          onStatus: (status) => dispatch({ type: 'streamStatus', status }),
          onFatal: (message) => {
            setFatal(message);
            dispatch({ type: 'streamStatus', status: 'offline' });
          },
          onEnd: () => setFatal('This conversation was closed on the server.'),
        },
        { after: resumeAfter(snapshot), signal: controller.signal },
      );
    };

    start().catch((error) => {
      if (!cancelled) {
        setLoadError(error instanceof Error ? error.message : 'Could not open the conversation.');
        dispatch({ type: 'streamStatus', status: 'offline' });
      }
    });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [api, connection, sessionId, reloadKey]);

  // Persist the transcript (debounced) so reopening offline works.
  useEffect(() => {
    if (!connection || !sessionId || state.messages.length === 0) return;
    const timer = setTimeout(() => {
      saveChatCache(connection.baseUrl, sessionId, state.messages, state.lastEventId).catch(() => {});
    }, 500);
    return () => clearTimeout(timer);
  }, [connection, sessionId, state.messages, state.lastEventId]);

  const postMessage = useCallback(
    async (messageId: string, text: string) => {
      if (!api || !clientId) return;
      setActionError(null);
      try {
        await api.postMessage(sessionId, {
          prompt: text,
          client_id: clientId,
          message_id: messageId,
        });
      } catch (error) {
        dispatch({ type: 'sendFailed', messageId, error: friendlySendError(error) });
      }
    },
    [api, clientId, sessionId],
  );

  const send = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || !clientId) return false;
      const messageId = `m_${randomHex(8)}`;
      dispatch({ type: 'optimisticSend', messageId, clientId, text: trimmed });
      void postMessage(messageId, trimmed);
      return true;
    },
    [clientId, postMessage],
  );

  const retry = useCallback(
    (messageId: string, text: string) => {
      if (!clientId) return;
      dispatch({ type: 'retrySend', messageId });
      void postMessage(messageId, text);
    },
    [clientId, postMessage],
  );

  const cancel = useCallback(async () => {
    if (!api) return;
    setActionError(null);
    try {
      await api.cancelTurn(sessionId);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not stop the run.');
    }
  }, [api, sessionId]);

  const approve = useCallback(
    async (approval: PendingApproval, approved: boolean) => {
      if (!api) return;
      setActionError(null);
      dispatch({ type: 'approvalResolved', runId: approval.run_id });
      try {
        await api.resolveApproval(sessionId, approval.run_id, approved, undefined, clientId);
      } catch (error) {
        dispatch({ type: 'approvalFailed', approval });
        setActionError(error instanceof Error ? error.message : 'Could not send your decision.');
      }
    },
    [api, clientId, sessionId],
  );

  const reload = useCallback(() => setReloadKey((k) => k + 1), []);

  const awaitingApproval = state.approvals.length > 0;
  const busy = Boolean(state.activeTurn) || awaitingApproval || state.messages.some((m) => m.pending && !m.failed);

  return {
    state,
    busy,
    awaitingApproval,
    title,
    snapshotLoaded,
    loadError,
    fatal,
    actionError,
    reload,
    send,
    retry,
    cancel,
    approve,
  };
}
