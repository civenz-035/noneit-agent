# AGENTS.md

Engineering handbook for contributors maintaining this repository. Keep changes simple, modular, and predictable.

## Overview

A compact, modular assistant runtime: Python + FastAPI backend, SQLite state stores, a static single-page web UI, desktop and mobile clients, and an OpenAI-compatible model endpoint. Each milestone adds a focused capability with dedicated tests under `tests/`.

- **Backend:** `app/` — FastAPI server (`app/main.py`), configuration snapshot (`app/config.py`), core loop (`app/core/agent.py`), tools, channels, and SQLite stores.
- **Web UI:** `web/` — plain HTML/CSS/JS, zero build step, zero external CDN, served at `/ui/`.
- **Desktop app:** `desktop/` — Electron shell (local backend or remote server URL mode); see `desktop/README.md`.
- **Mobile app:** `mobile/` — Expo / React Native client; static web export served at `/mobile/` when `mobile/dist/` exists; see `mobile/README.md`.
- **CLI:** `par/` — terminal client (`python -m par` / `par`), sharing `/api/shared/sessions` with web, desktop, and mobile.
- **Messaging gateway:** `whatsapp-gateway/` — standalone Node/TypeScript service (Baileys).
- **Runtime state (git-ignored):** `data/` — `memory.db`, `sessions.db`, `traces.db`, `approvals.db`, `prompts/`, `commands/`.

Stack: Python 3.10+, FastAPI, uvicorn, httpx, PyYAML; pytest for Python tests; Node >= 18 for JavaScript tooling and gateway.

## Session Start

1. Read `session-joint.md` first to sync on the latest version, active tasks, test counts, and recent changes.
2. Inspect the actual target files, configs, and `.gitignore` before proposing or editing code.
3. Run commands sequentially one by one in a single session; avoid leaving background test servers running.

## Setup

Linux / macOS:
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env
set -a && source .env && set +a
```

Windows PowerShell: `python -m pip install -r requirements-dev.txt`, then `./run.ps1`.

**Environment loading:** `app/config.py` reads process environment variables directly (`os.getenv`) without auto-loading `.env`. Startup wrappers (`run.ps1`, systemd `EnvironmentFile=`, or CI runners) export `.env` prior to launch. Start the server from the repository root so relative paths resolve properly.

Configuration groups read once at startup by `app.config.AppSettings` (variable names only):

| Group | Variables |
|:---|:---|
| App | `APP_NAME`, `APP_ENV`, `APP_HOST`, `APP_PORT` |
| Model endpoint | `MODEL_BASE_URL`, `BEDROCK_PROXY_URL` (legacy alias, takes precedence), `MODEL_API_KEY`, `MODEL_NAME`, `MODEL_TIMEOUT_SEC` |
| Access control | `PAR_API_TOKEN` (admin), `PAR_READONLY_TOKEN` (reader), `CORS_ALLOW_ORIGINS` (comma-separated origins for dev) |
| Voice | `VOICE_ENABLED`, `VOICE_GENDER`, `VOICE_STT_PROVIDER`, `VOICE_STT_LANGUAGE`, `VOICE_STT_URL`, `VOICE_STT_API_KEY`, `VOICE_STT_MODEL`, `VOICE_TRANSCRIBE_BUCKET`, `VOICE_AWS_REGION`, `VOICE_TTS_PROVIDER`, `VOICE_TTS_VOICE`, `VOICE_TTS_RATE`, `VOICE_WEB_ENGINE`, `VOICE_WHATSAPP_REPLY` |
| State paths | `WORKSPACE_ROOT`, `SESSIONS_DB_PATH`, `APPROVALS_DB_PATH`, `MEMORY_DB_PATH`, `TRACES_DB_PATH`, `PROMPTS_DIR`, `MCP_SERVERS_PATH` |
| Messaging API | `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_API_VERSION`, `WHATSAPP_ALLOWED_SENDERS` |
| Baileys bridge | `BAILEYS_GATEWAY_URL`, `BAILEYS_GATEWAY_TOKEN` |

Keep `.env` git-ignored and private. Never print or commit environment values.

Gateway dependencies: `cd whatsapp-gateway && npm ci`.

## Commands

| Task | Command | Notes |
|:---|:---|:---|
| Full ship gate | `node scripts/run_py.js scripts/git_ship_gate.py --full` | Runs tracked-file radar, `< 600` line ceiling, `version:check`, `ruff check par`, `pytest`, desktop, and mobile checks |
| Fast ship gate | `node scripts/run_py.js scripts/git_ship_gate.py --fast` | Quick pre-check for file hygiene, line budgets, and core checks |
| Update handoff | `node scripts/run_py.js scripts/handoff.py --write --tests` | Refreshes `session-joint.md` with verified status; follow with `--check` |
| Dev server | `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload` | Health check at `/api/health`, web UI at `/ui/` |
| Dev server (Windows) | `./run.ps1` | Exports `.env` and starts local server |
| Python test suite | `node scripts/run_py.js -m pytest -q` | Resolves Python via `PAR_PYTHON`, `.venv`, or system Python 3 |
| Single test file | `node scripts/run_py.js -m pytest tests/test_m2_tools.py -q` | Focused module verification |
| Live E2E check | `node scripts/run_py.js scripts/smoke_e2e.py http://127.0.0.1:8000` | Exercises running server endpoints |
| Desktop checks | `npm --prefix desktop run check && npm --prefix desktop test` | Syntax/contract check + unit tests |
| Mobile checks | `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` | TypeScript check + Jest suite |
| Mobile web export | `cd mobile && npx expo export --platform web` | Outputs static bundle to `mobile/dist/` |
| CLI check & lint | `python -m par --help && ruff check par` | Terminal client verification |
| Gateway build | `cd whatsapp-gateway && npm run build` | Compiles TypeScript to `dist/` |
| Deploy (Linux) | `./deploy/deploy_lightsail.sh` | Updates `master`, syncs `.venv`, runs checks, restarts service, verifies health |

## Code Layout

| Layer | Path | Responsibility |
|:---|:---|:---|
| API routes | `app/api/routes/` | HTTP/SSE request validation and routing only |
| Core runtime | `app/core/` | `AgentLoop`, lifecycle, template loading (`prompt_files.py`) |
| Providers | `app/providers/` | Model client adapters |
| Tools | `app/tools/` | Tool registry, `builtin/` modules, MCP client, plugins |
| State & policy | `app/memory/`, `app/security/`, `app/observability/` | SQLite persistence, workspace boundaries, trace logs |
| Web UI | `web/` | Static HTML/CSS/JS served at `/ui/` |
| Desktop | `desktop/` | Electron main process (`src/main*.js`), chrome (`src/chrome/`), shell (`src/shell/`) |
| Mobile | `mobile/` | Expo / React Native app |
| CLI | `par/` | Terminal session & SSE client |
| UI comments | `tools/ui-comments/` | Review comment helper utilities |
| Scripts | `scripts/` | `run_py.js`, `git_ship_gate.py`, `handoff.py`, smoke helpers |
| Deploy | `deploy/` | Systemd service definitions and deployment script |

Key entry points:

- `app/main.py` — FastAPI routers (`/api/*`, `/ui/` static mount, optional `/mobile/` mount) and startup lifecycle.
- `app/config.py` — `AppSettings` and startup validation (requires `PAR_API_TOKEN` when `APP_ENV=production`).
- `web/index.html` — Ordered classic `<script>` loading (`workspace_http.js`, `files_ops*.js`, `files_path_sync.js`, `files.js`, `workspace*.js`, etc., before `channels.js` and `app.js`; `voice.js` uses `type="module"`).
- `desktop/src/shell/start.html` — Uses strict `style-src 'self' file:`; keep all CSS in external stylesheets (`start.css`, `start-panels.css`).

## Engineering Conventions

1. **One responsibility = one module.** Place new capabilities in dedicated files rather than appending unrelated blocks to large existing files.

2. **File size budget ~550 lines, hard ceiling < 600 lines.** Every `.py`, `.js`, `.ts`, `.tsx`, and `.css` file under `app/`, `par/`, `web/`, `desktop/`, `mobile/`, `scripts/`, `tests/`, or `tools/ui-comments/` must stay strictly below 600 lines (enforced by `scripts/git_ship_gate.py`; only `web/js/locales/en.js` is exempt). Extract companion modules before a file crosses ~550 lines.

   Treat the line cap as an architectural boundary, not an excuse for arbitrary micro-files. Split along clear domain responsibilities with high cohesion, clean interfaces, and low coupling.

3. **Keep routes thin.** `app/api/routes/*` handles input validation and delegates to core/service modules—no business logic or inline SQL.

4. **Decoupled tools.** Built-in tools do not import each other directly; place shared utilities in `app/tools/builtin/_shared.py` or a dedicated helper.

5. **Zero-build, zero-CDN web UI.** Do not load external scripts or fonts from third-party CDNs. Load classic helper scripts in dependency order in `web/index.html` (exposing shared namespaces cleanly) or use native ES modules deliberately.

6. **Explicit dependencies.** Justify any new runtime package in `requirements.txt` and place test-only packages in `requirements-dev.txt`.

7. **Zero-hardcode & public-repo hygiene.** Never embed personal usernames, local user directories, machine hostnames, or private network IPs in source code, tests, or `session-joint.md`. Use environment variables, capability probing, and RFC 5737 documentation addresses (`198.51.100.x`) in tests. Remove any temporary verification scripts before finishing.

8. **Disciplined test engineering.** Every new or modified behavior requires automated tests verifying meaningful edge cases and failure paths:
   - **Classification:** Apply registered pytest markers (`unit`, `integration`, `e2e`) on new tests where configured rather than guessing from filenames.
   - **Isolation & determinism:** Tests must run independently in any order using temporary directories, controlled fixtures, and explicit synchronization—no real user data, uncontrolled network calls, or arbitrary `sleep` delays.
   - **Regression coverage:** Bug fixes should include a focused test reproducing the original issue.
   - **Suite integrity:** Never delete, weaken, or silently skip existing assertions just to make checks pass. Keep test helpers outside `app/` runtime modules.

### UI Invariants

- Viewport stays locked at `100dvh`; only `#chat` (and inner workspace panes) scroll.
- Respect `autoFollow`: scrolling up in chat must not yank the scroll position back down.
- Stream assistant responses smoothly via `requestAnimationFrame` while preserving the caret.
- Verify layout parity across desktop (`1280x800`), narrow/split (`820x800`), and mobile (`390x844`) viewports with zero console errors.

### Data & Boundary Invariants

- `data/prompts/` is reserved for manual user editing in the UI; automated file/command tools must never modify it.
- State-changing or sensitive tools always require user confirmation through the approvals flow.
- Never log, echo, or serialize `.env` values, tokens, or conversation contents into test reports or tracked files.

## Test Quality & CI Reporting Guidelines

When extending test reporting or CI metrics:

- Keep collection, aggregation, and presentation decoupled from `app/` runtime code, reusing existing `pytest` infrastructure without adding external databases.
- Report accurate pytest outcomes (passed, failed, skipped, errors, xfailed/xpassed) and execution durations without letting report-generation errors mask test failures.
- If retry tracking is enabled in CI, record initial failures transparently rather than treating flaky retries as clean passes.
- Establish a measured baseline before enforcing any coverage gate; coverage highlights untested critical paths rather than proving correctness.

## Definition of Done

1. Automated checks pass via `node scripts/run_py.js scripts/git_ship_gate.py --full`.
2. Every touched code and stylesheet file sits strictly below 600 lines, and `git status --short` shows zero untracked temporary files.
3. UI changes are verified in a real or headless browser across desktop and mobile widths (`console errors = 0`).
4. `README.md` and `.env.example` (variable names + comments only) are updated whenever user-facing behavior or configuration changes.
5. `session-joint.md` is refreshed and validated via `scripts/handoff.py --write --tests` and `scripts/handoff.py --check`.

## Adding a Feature (Checklist)

- [ ] Dedicated module with cohesive responsibility (`< 550` lines target, `< 600` hard cap).
- [ ] Reuse existing SQLite stores and shared HTTP/workspace helpers rather than duplicating boilerplate.
- [ ] UI controls placed cleanly in Settings, sidebar, or workspace tabs without crowding the top bar.
- [ ] Isolated, deterministic tests added under `tests/test_*.py` covering happy path, edge cases, and regressions.
- [ ] Zero hardcoded local paths, usernames, or private IPs (`198.51.100.x` only in tests).
- [ ] `README.md` updated and full ship gate + handoff check green.

## Operational Notes (Gotchas)

- **Two `AGENTS.md` locations:** This root `AGENTS.md` documents engineering standards for contributors. `data/prompts/AGENTS.md` is the runtime persona file (git-ignored, managed in UI)—keep them separate.
- **Port collisions:** Port `8000` may already be in use locally; bind temporary manual/browser checks to an ephemeral `127.0.0.1` port and clean up processes in a `finally` block without stopping unrelated services.
- **Python interpreter resolution on Windows:** `.venv` may not exist or system `python` may point to an older version; `node scripts/run_py.js` (with `PAR_PYTHON` when needed) locates a working interpreter cleanly without hardcoding paths in tracked files.
- **`.env` formatting:** Duplicate keys let the last entry win; trailing commas in `APP_HOST` break socket binding; `APP_ENV=production` requires a non-empty `PAR_API_TOKEN`.
- **Network binding:** Binding `APP_HOST` to a private VPN/Tailscale interface stops serving `127.0.0.1`; protect network-exposed instances with `PAR_API_TOKEN` and network ACLs.
- **Separate gateway lifecycle:** Restarting the FastAPI service does not restart `deploy/whatsapp-gateway.service`; an HTTP 401 from Baileys indicates the linked device session expired and needs a fresh QR scan.

## Session Close

1. Run `node scripts/run_py.js scripts/git_ship_gate.py --full`.
2. Run `node scripts/run_py.js scripts/handoff.py --write --tests` followed by `node scripts/run_py.js scripts/handoff.py --check`.
3. When ready to release or commit, use `/verify-ship` (or `/session-summary` for context notes) after confirming `git status --short` is clean.
