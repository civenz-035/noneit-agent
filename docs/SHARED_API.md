# Shared Runtime API and `par` CLI

One session, many clients. The Web UI, the `par` CLI, WhatsApp and other channels
all run inside the same runtime, share the same session history, and watch the same
event stream.

## Components

| Module | Role |
| --- | --- |
| `app/core/event_broker.py` | In-memory per-session pub/sub. Assigns monotonic `event_id`, keeps the last 500 events for replay, fans out to every subscriber. |
| `app/core/session_coordinator.py` | One active turn per session. Starts turns, publishes canonical events, enforces `session_busy`, handles cancel and shutdown. |
| `app/core/shared_turn.py` | Runs a prompt or an approval resume inside a coordinated turn, translating `AgentLoop` events into canonical events. |
| `app/api/routes/shared_sessions.py` | `/api/shared/*` endpoints: status, sessions CRUD, message submit, cancel, approvals, SSE stream. |
| `app/channels/base.py` | Channel replies run through the same coordinator, so WhatsApp and Web UI cannot run two turns in one session at once. |
| `web/js/sync.js`, `web/js/stream.js` | Browser client: SSE connection with reconnect, per-tab `client_id`, submits messages and approvals through `/api/shared/*`. |
| `par/` | Python CLI (`python -m par`, shim `scripts/par.py`). |

## Concurrency rules

- A session has at most one active turn. A second submit while a turn is active returns
  `409` with `detail.code = "session_busy"` and `detail.active_turn` (`turn_id`, `run_id`,
  `source`, `client_id`, `model`, `start_event_id`).
- While a turn is paused on an approval, the session is not busy: other clients can send
  the next message or resolve the approval.
- `POST /messages` is idempotent on `message_id`: the same id twice returns the original
  `turn_id` / `run_id` with `deduplicated: true`.
- Cancel publishes `turn_cancelled` and frees the session immediately.

## Canonical events

Every event is published as an envelope (SSE `data:` is this JSON):

```json
{
  "event_id": 7,
  "event": "token",
  "session_id": "web-1a2b3c4d",
  "turn_id": "t-...",
  "run_id": "r-...",
  "data": {"text": "Hello"},
  "timestamp": 1765000000.0
}
```

SSE frames use `event: <event>`, `id: <event_id>`, `data: <envelope>`. A follow stream
ends with `event: end`.

| Event | `data` fields |
| --- | --- |
| `user_message` | `content`, `source` (`shared`\|`web`\|`cli`\|`voice`\|channel), `client_id`, `message_id` |
| `turn_started` | `source`, `client_id`, `model` |
| `token` | `text` |
| `tool_start` | `id`, `name`, `args` |
| `tool_end` | `id`, `name`, `ok`, `output`, `error` |
| `approval_required` | `run_id`, `pending_tool_calls`, `current_step`, `max_steps` |
| `approval_resolved` | `approval_run_id`, `approved`, `reason`, `client_id` |
| `turn_complete` | `stop_reason`, `steps`, `tokens`, `model`, `answer`, `awaiting_approval` |
| `turn_cancelled` | `reason` |
| `turn_error` | `error` |

## HTTP endpoints

All under `/api/shared`. Reads need `READER`, writes need `ADMIN`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/status` | App/env/model, `active_turns`, `pending_approvals` |
| `GET` | `/sessions` | Sessions with origin, preview, `message_count`, `active_turn` |
| `POST` | `/sessions` | Create or ensure a session (`201`). Id must match `^[A-Za-z0-9._:\-]{1,128}$` |
| `GET` | `/sessions/{id}` | Snapshot: `exists`, `messages`, `model`, `active_turn`, `last_event_id`, `pending_approvals` |
| `PATCH` | `/sessions/{id}` | Update `model` |
| `DELETE` | `/sessions/{id}` | Cancel active turn, clear history, close broker state |
| `POST` | `/sessions/{id}/messages` | Submit a turn (`202 {session_id, turn_id, run_id}`; `409` when busy) |
| `POST` | `/sessions/{id}/cancel` | Cancel active turn (`{session_id, cancelled}`) |
| `POST` | `/sessions/{id}/approvals/{run_id}` | Approve/reject pending run (`202`), resumes as a new turn |
| `GET` | `/sessions/{id}/events?after=<id>&follow=true` | SSE event stream |

SSE details: `after` (or `Last-Event-ID` header) replays missed events first, then follows
live events. `follow=false` replays and closes with `event: end`. A stale `after` larger
than the last id restarts from 0 so the client never sees an empty stream.

## `par` CLI

```bash
python -m par                                  # interactive REPL
python -m par --resume                         # pick a session to join mid-turn
python -m par --session work                   # attach or create
python -m par --new scratch                    # force a fresh session
python -m par send --session work "hello"      # one-shot, streams, exit code = turn result
python -m par sessions                         # list shared sessions
python -m par status                           # runtime status
```

REPL commands: `/sessions`, `/resume [id]`, `/new [id]`, `/status`, `/history`, `/cancel`,
`/approvals`, `/approve [run_id] [reason]`, `/reject [run_id] [reason]`, `/model [name]`,
`/help`, `/exit`.

Exit codes: `0` complete, `1` error or busy, `130` cancelled/interrupted, `2` usage.

Environment / resolution order:

- URL: `--url` → `PAR_URL` / `PA_URL` → SSOT `dice-lab.node.env` → `http://100.119.5.0:8000`
- Token: `--token` → `PAR_TOKEN` / `PAR_API_TOKEN` / `PA_TOKEN` → `~/.config/par/token` → local `.env`
- Model: `--model` → `PAR_MODEL`

SSE reconnect uses `Last-Event-ID` and backs off up to 5 seconds; 400/401/403/404 stop the watcher.

## Persistence and limitations

- Session history lives in SQLite (`SESSIONS_DB_PATH`); pending approvals in `APPROVALS_DB_PATH`.
- The event ring buffer and active-turn state are in process memory. Run **one** uvicorn
  worker; multiple workers would need a shared bus (Redis/pub-sub).
- An attached client mid-turn replays from `active_turn.start_event_id - 1`, so it sees the
  `user_message` that started the turn and everything after it.

## Tests

```bash
python -m pytest tests/test_shared_sessions.py tests/test_par_cli.py -q
```
