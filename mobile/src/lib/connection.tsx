import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { createApi, type AgentApi } from './api/client';
import type { Connection } from './api/types';
import { normalizeBaseUrl } from './config';
import { loadClientId } from './storage/cache';
import { clearConnection, loadConnection, saveConnection } from './storage/secure';

export type ProbeResult = {
  service: string;
  version: string;
  app?: string;
  env?: string;
  model?: string;
};

const ConnectionContext = createContext<ConnectionContextValue | null>(null);

type ConnectionContextValue = {
  ready: boolean;
  connection: Connection | null;
  api: AgentApi | null;
  clientId: string;
  connect: (rawBaseUrl: string, token: string) => Promise<Connection>;
  disconnect: () => Promise<void>;
};

export async function probeServer(rawBaseUrl: string, token: string): Promise<ProbeResult> {
  const baseUrl = normalizeBaseUrl(rawBaseUrl);
  const api = createApi({ baseUrl, token: token.trim() });
  const health = await api.health();
  if (health?.status !== 'ok') throw new Error('That address answered, but it is not the NoneIT agent server.');
  const status = await api.status();
  return {
    service: health.service ?? 'noneit-agent',
    version: health.version ?? '',
    app: status.app,
    env: status.env,
    model: status.model,
  };
}

export function ConnectionProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [connection, setConnection] = useState<Connection | null>(null);
  const [clientId, setClientId] = useState('');
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    Promise.all([loadConnection(), loadClientId()])
      .then(([saved, id]) => {
        if (!mounted.current) return;
        setClientId(id);
        if (saved) setConnection(saved);
      })
      .finally(() => {
        if (mounted.current) setReady(true);
      });
    return () => {
      mounted.current = false;
    };
  }, []);

  const connect = useCallback(async (rawBaseUrl: string, token: string) => {
    const baseUrl = normalizeBaseUrl(rawBaseUrl);
    const next: Connection = { baseUrl, token: token.trim() };
    await probeServer(baseUrl, next.token);
    await saveConnection(next);
    setConnection(next);
    return next;
  }, []);

  const disconnect = useCallback(async () => {
    await clearConnection();
    setConnection(null);
  }, []);

  const api = useMemo(() => (connection ? createApi(connection) : null), [connection]);

  const value = useMemo<ConnectionContextValue>(
    () => ({ ready, connection, api, clientId, connect, disconnect }),
    [ready, connection, api, clientId, connect, disconnect],
  );

  return <ConnectionContext.Provider value={value}>{children}</ConnectionContext.Provider>;
}

export function useConnection(): ConnectionContextValue {
  const value = useContext(ConnectionContext);
  if (!value) throw new Error('useConnection must be used inside ConnectionProvider');
  return value;
}
