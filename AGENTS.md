# AGENTS.md

Rules for anyone (human or AI) changing this repo. Keep it boring and predictable.

## Overview

A small, modular agent runtime: Python + FastAPI backend, SQLite for state, a static
single-page chat UI, and an OpenAI-compatible model proxy (Bedrock Mantle) as the provider.
Each milestone added one runtime capability and has focused tests under `tests/`.

- **Backend:** `app/` — FastAPI app (`app/main.py`), settings snapshot (`app/config.py`),
  agent loop (`app/core/agent.py`), tools, channels, SQLite stores.
- **Web UI:** `web/` — plain HTML/CSS/JS, no build step, no CDN, served at `/ui/`.
- **Desktop app:** `desktop/` — Electron shell (Local loopback or Remote Server URL mode),
  see `desktop/README.md`.
- **Mobile app:** `mobile/` — Expo / React Native client; web export served at `/mobile/` when
  `mobile/dist/` exists, see `mobile/README.md`.
- **CLI:** `par/` — terminal client (`python -m par` / `par`), talks to the same
  `/api/shared/sessions` API as web, desktop and mobile.
- **WhatsApp gateway:** `whatsapp-gateway/` — separate Node/TypeScript service (Baileys).
- **Runtime data (not source):** `data/` — `memory.db`, `sessions.db`, `traces.db`,
  `approvals.db`, `prompts/`, `commands/`.

Stack: Python 3.10+, FastAPI, uvicorn, httpx, PyYAML; pytest for tests; Node ≥18 for the
gateway. `.venv` on Linux hosts; Windows development uses the system Python.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # runtime
pip install -r requirements-dev.txt      # + pytest
cp .env.example .env
set -a && source .env && set +a
```

Windows PowerShell: `python -m pip install -r requirements-dev.txt`, then `./run.ps1`.

**The app does not load `.env` itself.** `app/config.py` reads process environment
variables only (`os.getenv`). `run.ps1` exports `.env` into the environment, systemd uses
`EnvironmentFile=`, Docker/CI must do the same. Relative paths resolve from the process
working directory, so start the app from the repo root.

Settings, all read once at startup by `app.config.AppSettings` (names only):

| Group | Variables |
|---|---|
| App | `APP_NAME`, `APP_ENV`, `APP_HOST`, `APP_PORT` |
| Model proxy | `MODEL_BASE_URL`, `BEDROCK_PROXY_URL` (legacy alias, wins), `MODEL_API_KEY`, `MODEL_NAME`, `MODEL_TIMEOUT_SEC` |
| Auth | `PAR_API_TOKEN` (ADMIN), `PAR_READONLY_TOKEN` (READER), `CORS_ALLOW_ORIGINS` (optional comma-separated origins for cross-origin Expo web dev) |
| Voice | `VOICE_ENABLED`, `VOICE_GENDER` (`female`\|`male`), `VOICE_STT_PROVIDER` (`transcribe`\|`whisper`), `VOICE_STT_LANGUAGE`, `VOICE_STT_URL`/`VOICE_STT_API_KEY`/`VOICE_STT_MODEL` (whisper), `VOICE_TRANSCRIBE_BUCKET`/`VOICE_AWS_REGION` (transcribe), `VOICE_TTS_PROVIDER`, `VOICE_TTS_VOICE`, `VOICE_TTS_RATE`, `VOICE_WEB_ENGINE` (`browser`\|`server`), `VOICE_WHATSAPP_REPLY` (`text`\|`voice`) |
| State | `WORKSPACE_ROOT`, `SESSIONS_DB_PATH`, `APPROVALS_DB_PATH`, `MEMORY_DB_PATH`, `TRACES_DB_PATH`, `PROMPTS_DIR`, `MCP_SERVERS_PATH` |
| WhatsApp channel | `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_API_VERSION`, `WHATSAPP_ALLOWED_SENDERS` |
| Baileys bridge | `BAILEYS_GATEWAY_URL`, `BAILEYS_GATEWAY_TOKEN` |

Keep `.env` private (git-ignored). Never log, echo or commit its values.

Gateway: `cd whatsapp-gateway && npm ci` (Node ≥18).

## Commands

| Task | Command | Notes |
|---|---|---|
| Dev server | `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload` | Verified: `/api/health` → 200, `/ui/` → 200. UI at <http://127.0.0.1:8000/ui/> |
| Dev server (Windows) | `./run.ps1` | Same, but exports `.env` first |
| All tests | `python -m pytest -q` | `pytest.ini` sets `testpaths = tests` and ignores `test_provider.py` (live proxy smoke) |
| Cross-platform Node entry | `node scripts/run_py.js -m pytest -q` | Resolves Python from `PAR_PYTHON`, `.venv` (`PAR_VENV` override), then `py -3`/`python3`/`python`; used by root `npm run build`/`bench` |
| One test | `python -m pytest tests/test_m2_tools.py -q` | |
| Live smoke | `python scripts/smoke_e2e.py http://127.0.0.1:8000` | Needs a running server; checks UI, health, tools, memory, channels |
| Desktop check / test | `npm --prefix desktop run check && npm --prefix desktop test` | Syntax/contract check + Node unit tests |
| Mobile check / test | `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` | `tsc --noEmit` + Jest unit tests |
| Mobile web export | `cd mobile && npx expo export --platform web` | Writes `mobile/dist/` served at `/mobile/` |
| CLI | `python -m par --help` | Terminal client for `/api/shared/sessions` (`ruff check par` clean) |
| Gateway build | `cd whatsapp-gateway && npm run build` | `tsc` → `dist/`; `npm start`, `npm run dev` (tsx) |
| Deploy (Linux) | `./deploy/deploy_lightsail.sh` | Pulls `master`, refreshes `.venv`, warns on `.env` typos, runs tests, reinstalls the `noneit-agent` unit if changed, restarts, health-checks |

There is **no lint, format or build command for the Python app**: no `pyproject.toml`,
`setup.cfg`, ruff/black/flake8/mypy config and no pre-commit. `ruff` happens to be installed
on the dev machine and `ruff check app` is clean today, but nothing enforces it, so treat a new
ruff finding as yours to fix rather than as a gate that blocks the change.
The UI has no build step; the gateway's build is `npm run build`.

## Session start

A new chat opened on this folder loads this file automatically.

For deployment, run `./deploy/deploy_lightsail.sh` on your target server.
Ensure `PAR_API_TOKEN` is set in `.env` for production.

## Code layout

| Layer | Path | Owns |
|---|---|---|
| API | `app/api/routes/` | HTTP/SSE endpoints only |
| Agent | `app/core/` | `AgentLoop`, lifecycle, prompt files |
| Providers | `app/providers/` | model proxy clients |
| Tools | `app/tools/` | registry + `builtin/` sandboxed tools |
| State | `app/memory/`, `app/security/`, `app/observability/` | SQLite stores, policy, traces |
| Web UI | `web/` | static HTML/CSS/JS served at `/ui/` |
| Desktop | `desktop/` | Electron shell (local backend + remote server URL mode) |
| Mobile | `mobile/` | Expo / React Native client (optional static export at `/mobile/`) |
| CLI | `par/` | terminal client for shared sessions & SSE |
| UI comments | `tools/ui-comments/` | helper tooling for reviewing UI comment threads |
| Scripts | `scripts/` | `run_py.js` (cross-platform Python runner) plus smoke/setup helpers |
| Deploy | `deploy/` | systemd units (`noneit-agent.service`) + `deploy_lightsail.sh` |

Files worth knowing first:

- `app/main.py` — routers (`/api/*`, `/ui/` static mount, optional `/mobile/` SPA when `mobile/dist/` exists), startup.
- `app/config.py` — `AppSettings`, validation (fails fast when `APP_ENV=production` without `PAR_API_TOKEN`).
- `app/core/agent.py` — loop, `DEFAULT_SYSTEM_PROMPT`; `app/core/prompt_files.py` — `SOUL.md`/`AGENTS.md` layers.
- `app/api/routes/agent.py` — all agent HTTP + SSE (large, next to split); `chat.py`, `commands.py`, `workspace.py`, `channels*.py`, `health.py` are the thinner ones.
- `app/tools/registry.py`, `app/tools/builtin/*` (calculator, file, shell, memory, time, skill, remote, whatsapp), `app/tools/mcp_client.py`, `plugins.py`.
- `app/channels/` — registry, policies, WhatsApp Cloud API and Baileys adapters; `data/channel_policies.yaml`.
- `app/commands/` — slash commands backed by `data/commands/`.
- `app/mesh/` — coordinator → researcher/math specialist delegation.
- `web/index.html` + `web/js/{composer,channels,app}.js` + `web/css/app.css`.
- Desktop main process: `desktop/src/main.js` (bootstrap, IPC, window creation) with
  `main-connection.js` (local/remote mode controller), `main-windows.js` (work windows,
  session restore, deep links) and `main-menu.js` (application menu + About).
- Desktop renderer chrome: `desktop/src/chrome/desktop-chrome.js` (status bar, palette)
  with `connection-dialog.js` and `chrome-actions.js`.
- Desktop start page: `desktop/src/shell/start.html` loads `start.css` and `start-panels.css`
  through a CSP (`style-src 'self' file:`); keep styles out of the HTML.
- `tests/test_mN_*.py` — one file per milestone, plus channel/CLI/provider tests.

## Conventions

1. **One feature = one module.** A new capability gets its own file, not another block inside an existing one.
2. **File budget ~550 lines, hard cap < 600 lines.** No code or style module under `app/`,
   `par/`, `web/`, `desktop/`, `mobile/` or `tools/ui-comments/` may reach 600 lines (the only
   exception is the flat i18n dictionary `web/js/locales/en.js`). Split by domain, bridging
   shared helpers through a single `window.PAR*Core` namespace and keeping helper
   sub-modules loaded before their consumer; extract a companion module before a file
   crosses ~550 lines.
3. **Routes stay thin.** `app/api/routes/*` validates input and calls core/services; no business logic, no SQL.
4. **Tools never reach into each other.** Shared helpers live in `app/tools/builtin/_shared.py` or a dedicated module.
5. **UI has no build step and no CDN.** Split JS with native ES modules when needed, not a bundler.
6. **No new dependency** without a line in `requirements.txt` and a reason in the commit message.

### UI invariants (do not break)

- Page never scrolls: `100dvh`, only `#chat` scrolls.
- `autoFollow` flag: scrolling up must not be yanked back.
- Static assets served from `/ui/`; no framework.
- Stream text via `requestAnimationFrame`, keep the caret.

### Security invariants

- `data/prompts/` is human-only: `write_file` and `run_command` must refuse it.
- Write/dangerous tools always pause for approval.
- Never log or echo `.env`, tokens, or secrets.

## Definition of done

1. `python -m pytest -q` passes on Windows and Linux.
2. The changed behaviour is checked in a real browser (console errors = 0).
3. Docs updated when behaviour or config changes: `README.md`.
4. Deploy with `./deploy/deploy_lightsail.sh` (it pulls, tests, reinstalls the unit, health-checks).

## Adding a feature (checklist)

- [ ] New file/module, not a bigger blob
- [ ] Test next to the existing suite (`tests/test_*.py`)
- [ ] UI: new section in Settings or sidebar, not another top-bar button
- [ ] Read/write through existing stores, no duplicate SQLite code
- [ ] Update `README.md` so the next contributor stays oriented

## Gotchas

- **Two AGENTS.md files.** This one ships rules to human/AI maintainers. `data/prompts/AGENTS.md`
  is the running agent's own persona layer (git-ignored, edited in the UI). Do not confuse them,
  and never write into `data/prompts/` from a tool.
- **Port 8000 may be taken.** Another service answers on it; prefer a free port such as 8137 when
  testing by hand, and never stop a process you did not start.
- **Start from the repo root.** Store paths and `PROMPTS_DIR` are relative to the working directory.
- **`.env` typos crash-loop the unit.** Duplicate keys: the last wins. A trailing comma in
  `APP_HOST` becomes an invalid bind address. `APP_ENV=production` with empty `PAR_API_TOKEN`
  raises at startup — use `APP_ENV=development` for a tailnet-only box.
- **Bind address hides the app.** With `APP_HOST` set to the Tailscale address, `127.0.0.1` no longer
  serves it. The app has no built-in login; whoever can reach the port can use the agent.
- **The model proxy does not check API keys.** Leave `MODEL_API_KEY` empty against the Bedrock Mantle
  proxy; restrict access with Tailscale ACLs.
- **No dotenv magic.** A new variable needs a line in `app/config.py`, `.env.example` (name +
  comment, never a value), and the README table if it is user-facing.
- **`web/index.html` loads classic `<script>` tags in order** (helper sub-modules such as
  `composer_attachments.js`, `files_ops.js`, `inspector_dom.js`, `workspace.js` +
  `workspace_controls.js`, `workspace_picker_helpers.js`, `providers_updates.js` before their
  consumers, with `channels.js` and `app.js` last), not modules; keep that order when adding
  a file, or switch to `type="module"` deliberately. `voice.js` is an ES module importing
  `voice_text.js`, `voice_tts.js` and `voice_recognition.js`.
- **Gateways run as separate services** (`deploy/whatsapp-gateway.service`); restarting the app does
  not restart the gateway, and a Baileys 401 means the WhatsApp session was revoked (re-scan the QR).

# Session close 
- **Use this skill** `/session-summary` every successfully turn or session use this to handle the context to fresh new session agent 