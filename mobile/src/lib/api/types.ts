export type Connection = {
  baseUrl: string;
  token: string;
};

export type HealthResponse = {
  status: string;
  service: string;
  version: string;
};

export type SharedStatus = {
  status: string;
  app: string;
  env: string;
  model: string;
  provider: string;
  active_turns: ActiveTurn[];
  pending_approvals: number;
};

export type ActiveTurn = {
  turn_id: string;
  run_id?: string | null;
  client_id?: string | null;
  start_event_id?: number;
  model?: string | null;
};

export type SessionSummary = {
  session_id: string;
  title: string;
  custom_title?: string;
  preview?: string;
  origin?: string;
  message_count: number;
  updated_at?: string | null;
  created_at?: string | null;
  active?: boolean;
  active_turn?: ActiveTurn | null;
  last_event_id?: number;
  workspace?: string | null;
};

export type HistoryMessage = {
  role: string;
  content?: string | null;
  tool_calls?: unknown;
  tool_call_id?: string | null;
  name?: string | null;
};

export type PendingToolCall = {
  id?: string;
  name: string;
  arguments?: unknown;
};

export type PendingApproval = {
  run_id: string;
  session_id?: string;
  created_at?: string;
  pending_tool_calls: PendingToolCall[];
};

export type SessionSnapshot = {
  session_id: string;
  exists: boolean;
  title: string;
  custom_title?: string;
  messages: HistoryMessage[];
  model?: string | null;
  mode?: string | null;
  worker?: string | null;
  active_turn?: ActiveTurn | null;
  last_event_id?: number;
  pending_approvals: PendingApproval[];
};

export type SessionEvent = {
  event_id: number;
  event: string;
  session_id: string;
  ts?: string;
  data: Record<string, unknown>;
};

export type GlobalEvent = {
  cursor: number;
  event_id: number;
  event: string;
  session_id: string;
  timestamp?: string;
  turn_id?: string | null;
  data: Record<string, unknown>;
};

export type SessionListResponse = {
  sessions: SessionSummary[];
};

export type PostMessageBody = {
  prompt: string;
  client_id: string;
  message_id: string;
  model?: string;
  mode?: string;
  worker?: string;
};

export type PostMessageResponse = {
  session_id: string;
  turn_id: string;
  run_id?: string;
  deduplicated?: boolean;
};
