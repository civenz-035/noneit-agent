# AGENTS.md

Rules for anyone (human or AI) changing this repo. Keep it boring and predictable.

## Overview

A small, modular agent runtime: Python + FastAPI backend, SQLite for state, a static
single-page chat UI, and an OpenAI-compatible model proxy (Bedrock Mantle) as the provider.
Each milestone added one runtime capability and has focused tests under `tests/`.

- **Backend:** `app/` — FastAPI app (`app/main.py`), settings snapshot (`app/config.py`),
  agent loop (`app/core/agent.py`), tools, channels, SQLite stores.
- **UI:** `web/` — plain HTML/CSS/JS, no build step, no CDN, served at `/ui/`.
- **WhatsApp gateway:** `whatsapp-gateway/` — separate Node/TypeScript service (Baileys).
- **Runtime data (not source):** `data/` — `memory.db`, `sessions.db`, `traces.db`,
  `approvals.db`, `prompts/`, `commands/`.
- **CLI:** `scripts/pa.py` (`pa`) talks to a running instance over HTTP.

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
| Auth | `PAR_API_TOKEN` (ADMIN), `PAR_READONLY_TOKEN` (READER) |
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
| One test | `python -m pytest tests/test_m2_tools.py -q` | |
| Live smoke | `python scripts/smoke_e2e.py http://127.0.0.1:8000` | Needs a running server; checks UI, health, tools, memory, channels |
| Gateway build | `cd whatsapp-gateway && npm run build` | `tsc` → `dist/`; `npm start`, `npm run dev` (tsx) |
| Deploy (Linux) | `./deploy/deploy_lightsail.sh` | Pulls `master`, refreshes `.venv`, warns on `.env` typos, runs tests, reinstalls the unit if changed, restarts, health-checks |
| Handoff check | `python scripts/handoff.py --check` | Fails when the facts block in `session_joint.md` is stale |
| Handoff write | `python scripts/handoff.py --write --tests` | Rewrites that block with a pytest count |

There is **no lint, format or build command for the Python app**: no `pyproject.toml`,
`setup.cfg`, ruff/black/flake8/mypy config and no pre-commit. `ruff` happens to be installed
on the dev machine and `ruff check app` is clean today, but nothing enforces it, so treat a new
ruff finding as yours to fix rather than as a gate that blocks the change.
The UI has no build step; the gateway's build is `npm run build`.

## Session start and remote deploy

A new chat opened on this folder loads this file automatically; the live state of the
last session is in `session_joint.md` (facts block at the top). Read it, then run
`python scripts/handoff.py --check` before changing anything.

The Lightsail box is `ssh dice-lab` (Tailscale MagicDNS → Ubuntu 24.04; key
`~/.ssh/id_ed25519_node`; passwordless. node v24, git, tmux; no docker). Deploy runs on
the box, never from the Windows checkout, and the script pulls `master`, so push first:

```bash
ssh dice-lab 'cd /home/ubuntu/personal-agent && ./deploy/deploy_lightsail.sh'
```

`sudo` on dice-lab is passwordless for `ubuntu`; anything that prompts interactively will
hang a non-interactive ssh call.

## Code layout

| Layer | Path | Owns |
|---|---|---|
| API | `app/api/routes/` | HTTP/SSE endpoints only |
| Agent | `app/core/` | `AgentLoop`, lifecycle, prompt files |
| Providers | `app/providers/` | model proxy clients |
| Tools | `app/tools/` | registry + `builtin/` sandboxed tools |
| State | `app/memory/`, `app/security/`, `app/observability/` | SQLite stores, policy, traces |
| UI | `web/` | static HTML/CSS/JS served at `/ui/` |
| Deploy | `deploy/` | systemd unit + deploy script |

Files worth knowing first:

- `app/main.py` — routers (`/api/*`, `/ui/` static mount), startup.
- `app/config.py` — `AppSettings`, validation (fails fast when `APP_ENV=production` without `PAR_API_TOKEN`).
- `app/core/agent.py` — loop, `DEFAULT_SYSTEM_PROMPT`; `app/core/prompt_files.py` — `SOUL.md`/`AGENTS.md` layers.
- `app/api/routes/agent.py` — all agent HTTP + SSE (large, next to split); `chat.py`, `commands.py`, `workspace.py`, `channels*.py`, `health.py` are the thinner ones.
- `app/tools/registry.py`, `app/tools/builtin/*` (calculator, file, shell, memory, time, skill, remote, whatsapp), `app/tools/mcp_client.py`, `plugins.py`.
- `app/channels/` — registry, policies, WhatsApp Cloud API and Baileys adapters; `data/channel_policies.yaml`.
- `app/commands/` — slash commands backed by `data/commands/`.
- `app/mesh/` — coordinator → researcher/math specialist delegation.
- `web/index.html` + `web/js/{composer,channels,app}.js` + `web/css/app.css`.
- `tests/test_mN_*.py` — one file per milestone, plus channel/CLI/provider tests.

## Conventions

1. **One feature = one module.** A new capability gets its own file, not another block inside an existing one.
2. **File budget ~600 lines.** Past that, split by domain before adding more.
   Current watchlist: `web/js/app.js` (~1,260) and `app/api/routes/agent.py` (~1,270). They are the next two to split.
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

1. `python -m pytest -q` passes on Windows **and** on `dice-lab` (Linux).
2. The changed behaviour is checked in a real browser (console errors = 0).
3. Docs updated when behaviour or config changes: `README.md`, `session_joint.md`.
4. Deploy with `./deploy/deploy_lightsail.sh` (it pulls, tests, reinstalls the unit, health-checks).
5. Close the session with `/session-summary` (or `python scripts/handoff.py --write --tests`) so `session_joint.md` matches reality.

## Adding a feature (checklist)

- [ ] New file/module, not a bigger blob
- [ ] Test next to the existing suite (`tests/test_*.py`)
- [ ] UI: new section in Settings or sidebar, not another top-bar button
- [ ] Read/write through existing stores, no duplicate SQLite code
- [ ] Update `session_joint.md` so the next session starts oriented

## Gotchas

- **Two AGENTS.md files.** This one ships rules to human/AI maintainers. `data/prompts/AGENTS.md`
  is the running agent's own persona layer (git-ignored, edited in the UI). Do not confuse them,
  and never write into `data/prompts/` from a tool.
- **Windows test baseline is not green.** `python -m pytest -q` on a Windows dev box gives
  `3 failed, 147 passed`: `test_m14_dynamic_tools.py::test_mcp_stdio_client_and_manager_end_to_end`
  and two `run_command` tests in `test_m2_general_tools.py` fail with `PermissionError: [WinError 5]`
  because the sandbox refuses the shell child. They are environment failures, not regressions;
  do not weaken those tests to go green. Treat a new failure anywhere else as yours.
- **pytest lives outside `.venv` on Windows.** The checked-in `.venv` has the runtime packages but
  no pytest; `python -m pytest` (system Python 3.9) is the working command here, while Linux hosts
  use `.venv/bin/python -m pytest`. Install nothing globally without asking.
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
- **`test_provider.py` needs the live proxy** and is excluded by `pytest.ini`; run it deliberately.
- **Handoff block is stale today.** `python scripts/handoff.py --check` fails until
  `--write --tests` is run; do that at the end of a session rather than editing the block by hand.
- **`web/index.html` loads classic `<script>` tags in order** (`composer.js`, `channels.js`, `app.js`),
  not modules; keep that order when adding a file, or switch to `type="module"` deliberately.
- **Gateways run as separate services** (`deploy/whatsapp-gateway.service`); restarting the app does
  not restart the gateway, and a Baileys 401 means the WhatsApp session was revoked (re-scan the QR).
