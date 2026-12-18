# Personal Agent Runtime (PAR)

A small, modular agent runtime built with Python, FastAPI, SQLite, and an OpenAI-compatible Bedrock Mantle proxy. The repository is organized as a learning project: each milestone adds one runtime capability and has focused tests under `tests/`.

## Quick start

Python 3.10+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
set -a && source .env && set +a
uvicorn app.main:app --host "$APP_HOST" --port "$APP_PORT" --reload
```

On Windows PowerShell, install `requirements-dev.txt` for tests and start the app with:

```powershell
python -m pip install -r requirements-dev.txt
./run.ps1
```

Open <http://127.0.0.1:8000/ui/> for the chat UI. `/` redirects there, and `/docs` still serves the interactive API documentation.

### Access from other Tailscale devices

Bind the app to this machine's Tailscale address so every node in the tailnet can reach it. On this machine the node is `window` at `100.69.181.45`, and `.env` sets:

```
APP_HOST=100.69.181.45
```

Restart with `./run.ps1`, then open <http://100.69.181.45:8000/ui/> from any tailnet device. With this bind address `127.0.0.1` no longer serves the app (tailnet only), which keeps it off the local LAN.

> **Security:** the app has no login. Anyone on the tailnet who can reach the port can use the agent, read/write workspace files, and approve pending tool calls. Restrict it with Tailscale ACLs, or turn Tailscale off on untrusted devices.

The provider connects to the configured model proxy. Set `MODEL_BASE_URL` to the proxy address and `MODEL_NAME` to a model exposed by that proxy. `.env` is a template; the application reads process environment variables and does not load the file itself (`run.ps1` loads it for convenience).

Health check:

```bash
curl http://127.0.0.1:8000/api/health
```

### Deploy on the Linux box (LightSail + systemd)

The host `dice-lab` keeps the repo at `/home/ubuntu/personal-agent`. One command does the whole deploy:

```bash
cd /home/ubuntu/personal-agent
./deploy/deploy_lightsail.sh
```

It pulls `master`, refreshes `.venv`, warns about duplicate keys or trailing commas in `.env`, runs the tests, installs `deploy/personal-agent.service` when it changed, restarts the unit, then health-checks it.

Before restarting it merges `.env` and `~/.env.secret` into `.runtime.env` (`deploy/make_systemd_env.sh`,
0600, git-ignored) and loads it last through the `zz-runtime-env.conf` drop-in. This is required
because systemd ignores `export KEY=value` lines, which is how the shell vault is written — without
the merge every secret in `~/.env.secret` is silently missing from the service environment.

The unit hard-codes real paths, so update it whenever the repo moves:

| Setting | Value |
| --- | --- |
| `WorkingDirectory` | `/home/ubuntu/personal-agent` |
| `EnvironmentFile` | `/home/ubuntu/personal-agent/.env` |
| `ExecStart` | `.venv/bin/python -m uvicorn app.main:app --host ${APP_HOST} --port ${APP_PORT}` |

Systemd gotchas that each cost a debug session:

- `Environment=` lines placed before `EnvironmentFile=` act as defaults; the file wins.
- Duplicate keys in `.env`: the **last** one wins. A trailing comma (`APP_HOST=100.119.5.0,`) is not stripped and becomes an invalid bind address.
- `APP_ENV=production` with an empty `PAR_API_TOKEN` fails validation at startup and crash-loops. A tailnet-only box without auth uses `APP_ENV=development`.
- `Failed to load environment files: No such file or directory` usually means the paths in the unit are wrong, not that `.env` is broken.

Logs and status:

```bash
sudo journalctl -u personal-agent -n 50 -o cat
systemctl status personal-agent
```

## Configuration

All settings are read by `app.config.AppSettings`. The process takes one settings snapshot when the application starts.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_NAME` | `Personal Agent Runtime` | FastAPI application title |
| `APP_ENV` | `development` | Environment label for deployment configuration |
| `APP_HOST` | `127.0.0.1` | Uvicorn bind address |
| `APP_PORT` | `8000` | Uvicorn port |
| `MODEL_BASE_URL` | `http://100.119.5.0:4098` | OpenAI-compatible Bedrock Mantle proxy URL |
| `BEDROCK_PROXY_URL` | unset | Legacy alias; takes precedence over `MODEL_BASE_URL` |
| `MODEL_API_KEY` | unset | Optional Bearer token for proxies that require one |
| `MODEL_NAME` | `deepseek.v3.1` | Default model identifier |
| `MODEL_TIMEOUT_SEC` | `300` | Model request timeout |
| `THINKING_MODE` | `off` | Thinking level sent as `reasoning_effort`: `off` (omit), `low`, `medium`, `high`; per-session override via `/thinking` |
| `SETTINGS_STORE_PATH` | `data/settings.json` | File holding runtime overrides written by `/set` (0600, git-ignored) |
| `VOICE_ENABLED` | `true` | Web voice chat: shows the 🎤 button in `/ui/` and speaks replies; override with `/voice on\|off` |
| `VOICE_GENDER` | `female` | Preferred TTS voice: `female` or `male` (falls back to the first Thai voice available); override with `/voice female\|male` |
| `WEB_SEARCH_URL` | `https://html.duckduckgo.com/html/` | Search endpoint used by `web_search` (DuckDuckGo mode) |
| `WEB_SEARCH_PROVIDER` | `brave` when `BRAVE_SEARCH_API_KEY` is set, else `duckduckgo` | Explicit `duckduckgo` or `brave`; Brave uses the Search API |
| `BRAVE_SEARCH_API_KEY` | unset | Brave Search API key, required when `WEB_SEARCH_PROVIDER=brave` |
| `WEB_FETCH_MAX_CHARS` | `8000` | Characters kept from a fetched page |
| `WEB_TIMEOUT_SEC` | `15` | Timeout for search and page fetches |
| `EMBEDDINGS_MODEL` | unset | Embedding model; empty uses the offline hashing embedder |
| `EMBEDDINGS_BASE_URL` | unset | OpenAI-compatible base URL for remote embeddings (defaults to `MODEL_BASE_URL`) |
| `EMBEDDINGS_TIMEOUT_SEC` | `20` | Remote embedding request timeout |
| `AUTO_MEMORY_ENABLED` | `false` | Extract durable facts after each run (costs one extra model call per turn) |
| `MODEL_PRICES_JSON` | unset | USD per 1M tokens, `{"model": {"input": 0.0, "output": 0.0}}`; unknown models cost 0 |
| `MAX_RUN_TOKENS` | `0` | Per-run token budget (`0` = unlimited) |
| `MAX_DAY_TOKENS` | `0` | Per-day token budget across all provider calls |
| `MAX_RUN_COST_USD` | `0` | Per-run cost budget |
| `MAX_DAY_COST_USD` | `0` | Per-day cost budget; requests are refused with 429 once spent |
| `SCHEDULER_ENABLED` | `false` | Run proactive jobs in the background |
| `SCHEDULER_DB_PATH` | `data/scheduler.db` | Job and run-history database |
| `SCHEDULER_UTC_OFFSET_HOURS` | `7` | Timezone used to evaluate cron expressions |
| `SCHEDULER_POLL_SEC` | `30` | How often due jobs are checked (minimum 5) |
| `WORKSPACE_ROOT` | current directory | Root accessible to file and shell tools |
| `ENABLE_TERMINAL` | `true` | Enable the workspace Terminal tab (WebSocket PTY) |
| `SESSIONS_DB_PATH` | `data/sessions.db` | Conversation history database |
| `APPROVALS_DB_PATH` | `data/approvals.db` | Pending human approvals database |
| `TRACES_DB_PATH` | `data/traces.db` | Run trace database |
| `PROMPTS_DIR` | `data/prompts` | Folder holding `SOUL.md` and `AGENTS.md` (system prompt files) |
| `PAR_API_TOKEN` | unset | Optional Admin Bearer/API-Key token (enables auth when set) |
| `PAR_READONLY_TOKEN` | unset | Optional Read-Only Bearer/API-Key token (`READER` role) |

Relative paths are resolved from the process working directory. Keep `.env` private; it is ignored by Git.

### System prompt files (SOUL.md / AGENTS.md)

The core prompt is built from three layers:

1. `DEFAULT_SYSTEM_PROMPT` in `app/core/agent.py` — tool and safety rules (never removed).
2. `SOUL.md` — identity, language, and tone.
3. `AGENTS.md` — working rules and conventions.

Both files live in `PROMPTS_DIR` (default `data/prompts`, git-ignored so each machine keeps its own persona) and are created from a Thai template on first start. Edit them in the UI: **ตั้งค่า → แก้ system prompt (SOUL / AGENTS)**. Saving applies to the next run without a restart; the layer is capped at 8,000 characters.

Tool guardrails: `write_file` refuses any path inside the prompt folder, and `run_command` rejects commands that mention it, so the agent cannot rewrite its own rules. That guard is best-effort for the shell; treat prompt edits as human-only.

The Bedrock Mantle proxy at `100.119.5.0:4098` currently does not validate an incoming API key, so leave `MODEL_API_KEY` empty when using it. Restrict proxy access with Tailscale ACLs: its `/shutdown` control endpoint is also unauthenticated.

## Runtime capabilities

- **Web UI:** chat-first single-page UI at `/ui/` in a dark neutral theme (OpenCode-style grays). Full-height layout with no page scroll: sidebar slides in/out, tools and settings live in dropdown menus, pending approvals slide over from the right, and only the transcript scrolls. Answers stream token by token with a typing caret, the transcript auto-follows new output until you scroll up (then a jump-to-latest button appears), and the work log stays collapsed per message. No build step and no CDN, so it works offline.
- **Agent loop:** bounded tool-use cycle, configurable step limit, provider abstraction, run-level timeout, active run cancellation, and event streaming over Server-Sent Events.
- **Auth & RBAC:** optional `PAR_API_TOKEN` (`ADMIN`) and `PAR_READONLY_TOKEN` (`READER`) via `Authorization: Bearer` or `X-API-Key`. Open in local dev mode when unset.
- **Model catalog:** `GET /api/agent/models` queries the proxy `/v1/models` with safe fallback; the Web UI composer has a persistent model picker (next to `+`).
- **Composer attachments:** `+` attaches a workspace file as context. It is sent as `workspace_context` with the next message, then cleared (max 5 files, 64KB each).
- **Tools:** calculator, current time, workspace file read/write/list/search, and shell command execution. File and shell tools are rooted at `WORKSPACE_ROOT`.
- **Tool access:** `enabled_tools` limits both the schemas shown to the model and the tools the runtime will execute. Unknown tool names are rejected.
- **Human approval:** write and dangerous tools pause for approval. Pending runs retain their tool allowlist and mesh setting when resumed.
- **Memory:** optional multi-turn sessions stored in SQLite; context history and tool output are capped.
- **Observability:** retry policy and SQLite traces record run timing, token usage, tool names, and errors. The UI has a Traces drawer (Settings menu) listing recent runs with per-step latency, tokens, tool calls, and errors.
- **Web tools:** `web_search` (DuckDuckGo HTML endpoint by default; `WEB_SEARCH_PROVIDER=brave` with `BRAVE_SEARCH_API_KEY` switches to the Brave Search API) and `fetch_page` (HTML to text, 2 MB download cap, `WEB_FETCH_MAX_CHARS` truncation, 5-minute cache). Page content is wrapped in untrusted-content markers, instruction-like lines are stripped, and internal/loopback addresses are refused. PDFs are not parsed.
- **Memory search:** `GET /api/memory?q=...` blends FTS5 keyword results with embedding similarity (RRF, 0.6/0.4); the same hybrid recall feeds the agent's memory context. Embeddings live in a `memory_embeddings` table in the memory DB and are backfilled on first search; `EMBEDDINGS_MODEL` empty keeps everything offline.
- **Auto-memory:** with `AUTO_MEMORY_ENABLED=true`, one extra model call after each turn proposes durable facts, which are deduplicated and stored with the `auto` tag. Off by default to keep cost predictable.
- **Cost guard:** token and USD caps per run and per day (`MAX_*`), a `costs` ledger in the traces DB, `GET /api/agent/costs` for today's spend and recent runs, and HTTP 429 before a run that would exceed the day budget. A run that hits its own cap stops with `budget_exceeded`.
- **Scheduler:** cron or interval jobs (`/api/scheduler/jobs`) run the agent in the background, optionally deliver the answer to a channel, fire once per slot (idempotent), and record each run under `/api/scheduler/jobs/{id}/runs`. Cron expressions are evaluated in `SCHEDULER_UTC_OFFSET_HOURS`.
- **Evals:** `evals/smoke.yaml` holds 24 offline cases (expected answer text, required/forbidden tool calls, regex checks). Run them with `python scripts/eval_run.py evals/smoke.yaml --limit 3 --json report.json`; flags are `--model`, `--limit`, `--case` (repeatable), `--tag`, `--timeout`, `--json`, and `--min-pass-rate` (non-zero exit below the threshold). The report gives pass rate, latency, tokens, and estimated USD per case.
- **Agent mesh:** optional coordinator delegation to read-only researcher and math specialist profiles.
- **Editable persona:** `SOUL.md` (identity, language, tone) and `AGENTS.md` (working rules) are appended to the system prompt and edited from Settings > "แก้ system prompt" in the UI.
- **Web voice:** the 🎤 button in the composer listens with SpeechRecognition (`th-TH`) and reads replies aloud with sentence-chunked `speechSynthesis` (voice from `VOICE_GENDER`, toggled with `/voice`). Voice runs send `voice_mode` on the run request and the server appends a spoken-delivery layer to the system prompt (`app/core/voice_persona.py`: short answers, no markdown or URLs) while keeping the base prompt plus `SOUL.md`/`AGENTS.md`. Tapping the mic while it speaks barges in and cancels the run; tapping it while the agent is thinking also cancels and starts listening again. **Live** keeps the mic open between turns, and the **Wake word** setting (`cupid, คิวปิด`) keeps a continuous recognition session in standby until a wake word is heard; the wake session restarts itself when the browser ends it and resumes on the first click/keypress after a reload (browsers only start a mic from a user gesture). Shared sessions broadcast every turn to every open tab/device, so only the client that started the turn speaks the answer (`voice.setTurnOwner`); a second tab or phone stays silent instead of reading it aloud in a different voice. Mic errors (`no-speech`, `not-allowed`, `audio-capture`, `network`) show a short label plus a status message, reset to idle after five seconds, and never hide the button, so permission can be granted and retried without reloading.
- **Server voice (Phase 3):** WhatsApp voice notes are downloaded by the channel (Cloud API media URL, or the Baileys gateway forwards the bytes), transcribed by `app/voice/` (`VOICE_STT_PROVIDER=transcribe|whisper`, 10 MB / 2 minute caps, private S3 object deleted after the job), and run through the normal agent pipeline with the transcript as the user's text. With `VOICE_WHATSAPP_REPLY=voice` the answer goes back as an Ogg/Opus voice note (ffmpeg converts); a provider failure falls back to a short text reply instead of crashing the channel. The web UI can play spoken replies from the server instead of the browser voice with `VOICE_WEB_ENGINE=server` (`POST /api/voice/tts`, browser voice as fallback). `VOICE_TTS_PROVIDER=edge` uses the neural `th-TH-PremwadeeNeural`/`th-TH-NiwatNeural` voices and honours `VOICE_GENDER`; `gtts` is a single Google voice that ignores gender, so keep `edge` when a male voice matters (edge failures fall back to gTTS on their own). Endpoints: `POST /api/voice/stt` (multipart `file`), `POST /api/voice/tts` (`{text, gender}`). `/voice` also switches `browser|server`, `transcribe|whisper` and `text|voice`.
- **Shared runtime + `par` CLI:** one session, many clients. The Web UI and `par` CLI share history and watch the same canonical SSE event stream (`/api/shared/*`); one turn per session (`409 session_busy`), cancel, idempotent `message_id`, and approval pause/resume from any client. CLI: `python -m par` (REPL), `python -m par --resume`, `python -m par send --session work "hello"`, `python -m par sessions|status`; env `PAR_URL`/`PAR_TOKEN`/`PAR_MODEL`/`PAR_STYLE` (CLI layout: `auto` status bar on a TTY, `inline`, or `status`; flag `--style`). See `docs/SHARED_API.md`.
- **Channel Gateway:** receive and send messages via WhatsApp (Cloud API or Baileys). See below.

## WhatsApp Gateway

Personal-Agent supports WhatsApp integration through two channels:

### Option 1: WhatsApp Cloud API (Official)

Uses Meta's official Business API. Requires:
- Meta Business account
- Verified phone number
- WhatsApp Business app

See `docs/WHATSAPP_SETUP.md` for setup instructions.

### Option 2: Baileys Gateway (Unofficial, Free)

Self-hosted WhatsApp Web connection using [@whiskeysockets/baileys](https://github.com/WhiskeySockets/Baileys).

**Features:**
- Free - No API costs
- No Meta Business account required
- Works with personal WhatsApp number
- QR code authentication

**Setup:**

```bash
# 1. Install and start the Node.js gateway
cd whatsapp-gateway
npm install
npm run dev

# 2. Scan QR code with WhatsApp (Settings → Linked Devices)

# 3. Configure Personal-Agent
# Add to .env:
BAILEYS_GATEWAY_URL=http://localhost:3001
```

**How it works:**

```
WhatsApp → Baileys Gateway (Node.js) → Personal-Agent (Python) → AI Response → Baileys → WhatsApp
```

**Endpoints:**

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/channels/baileys/webhook` | Receive messages from Baileys gateway |
| `POST` | `/api/channels/baileys/send` | Send message via Baileys gateway |
| `GET` | `/api/channels/status` | Check all channel configurations |

**Environment variables:**

| Variable | Default | Purpose |
| --- | --- | --- |
| `BAILEYS_GATEWAY_URL` | `http://localhost:3001` | URL of the Node.js Baileys gateway |
| `BAILEYS_GATEWAY_TOKEN` | unset | Optional auth token for gateway |
| `LOG_LEVEL` | `warn` | Baileys/pino log level (journald) |

**Operations (Linux / dice-lab):**

```bash
./deploy/deploy_whatsapp_gateway.sh   # pull + tsc build + install unit + restart + health check
journalctl -u whatsapp-gateway -f     # logs (journald rotates automatically)
curl -s localhost:3001/health         # {"status":"ok","connected":true,...}
```

| Behaviour | Detail |
| --- | --- |
| Restart is safe | Shutdown calls `socket.end()`, never `socket.logout()` — restarting no longer unlinks the phone |
| Auth state | `whatsapp-gateway/auth_info_baileys/`; survives restarts |
| Re-pair / "สร้าง QR ใหม่" | Old creds are renamed to `auth_info_baileys.bak.<reason>.<ts>` (last 3 kept), never deleted |
| Session unlinked on the phone (401) | Gateway backs up the dead creds, shows a fresh QR, and stops after 3 cycles until you press reset |
| Reconnect | Single-flight with backoff 5s → 60s; QR rotation no longer restarts the process |
| Crash guards | `uncaughtException`/`unhandledRejection` are logged instead of exiting (Baileys throws `Boom('Connection Closed')` after a socket dies) |

**Warning:** Using unofficial WhatsApp API may violate WhatsApp ToS. Use at your own risk.

## HTTP endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Service health (public) |
| `GET` | `/api/auth/status` | Auth status check (public) |
| `POST` | `/api/chat` | Direct model chat (`ADMIN`) |
| `POST` | `/api/agent/run` | Run the agent (`ADMIN`) |
| `POST` | `/api/agent/run/stream` | Stream agent events as SSE (`ADMIN`) |
| `GET` | `/api/agent/runs` | List active in-flight runs (`READER`) |
| `POST` | `/api/agent/runs/{run_id}/cancel` | Cancel an active run (`ADMIN`) |
| `GET` | `/api/agent/models` | List available models with fallback (`READER`) |
| `GET` | `/api/agent/workspace/file` | Read one workspace file for attachment (`READER`, max 64KB) |
| `GET` / `PUT` | `/api/agent/prompt` | Read (`READER`) or save (`ADMIN`) SOUL.md / AGENTS.md |
| `GET` | `/api/agent/tools` | List built-in tool schemas (`READER`) |
| `GET` | `/api/agent/mesh` | List specialist profiles (`READER`) |
| `GET` | `/api/agent/sessions` | List saved sessions (`READER`) |
| `GET` / `DELETE` | `/api/agent/sessions/{session_id}` | Read (`READER`) or delete (`ADMIN`) a session |
| `GET` | `/api/agent/approvals` | List pending approvals (`READER`) |
| `POST` | `/api/agent/approvals/{run_id}` | Approve or reject a pending run (`ADMIN`) |
| `POST` | `/api/agent/approvals/{run_id}/stream` | Approve or reject with SSE resume stream (`ADMIN`) |
| `GET` | `/api/agent/traces` | List recent traces (`READER`) |
| `GET` | `/api/agent/traces/{trace_id}` | Inspect one trace (`READER`) |
| `GET` | `/api/shared/status` | Shared runtime status, active turns, pending approvals (`READER`) |
| `GET` / `POST` | `/api/shared/sessions` | List (`READER`) or create (`ADMIN`) shared sessions |
| `GET` / `PATCH` / `DELETE` | `/api/shared/sessions/{session_id}` | Snapshot (`READER`), set model (`ADMIN`), delete (`ADMIN`) |
| `POST` | `/api/shared/sessions/{session_id}/messages` | Submit a turn; `202`, or `409 session_busy` (`ADMIN`) |
| `POST` | `/api/shared/sessions/{session_id}/cancel` | Cancel the active turn (`ADMIN`) |
| `POST` | `/api/shared/sessions/{session_id}/approvals/{run_id}` | Approve/reject and resume (`ADMIN`) |
| `GET` | `/api/shared/sessions/{session_id}/events` | SSE event stream with replay (`after` / `Last-Event-ID`, `follow=false`) (`READER`) |

Interactive API documentation is available at `/docs` while the server is running.

## Project status

`session_joint.md` is the working handoff: what is finished, what is known to be rough, and what to pick up next. Read it before changing behavior that the UI depends on (streaming, scrolling, approvals).

## Tests

Install the test dependency and run the project suite with:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

`pytest.ini` limits collection to `tests/` and ignores `test_provider.py`, which is a manual live-proxy smoke script. The suite uses scripted providers for deterministic runtime behavior and does not require a live model proxy.
