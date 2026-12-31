# NoneIT Agent

A personal AI agent runtime for everyone — including people who are not IT specialists.

**Easiest start: copy one command → paste → Enter → it sets itself up.**

## Quick Start (non-IT friendly)

### Windows 10/11

**Command Prompt (CMD — built-in):**

```bat
curl -fL https://raw.githubusercontent.com/civenz-035/noneit-agent/master/install.bat -o install.bat && install.bat
```

**PowerShell:**

```powershell
iwr -Uri https://raw.githubusercontent.com/civenz-035/noneit-agent/master/install.bat -OutFile install.bat; .\install.bat
```

The installer automatically downloads the app into a `noneit-agent\` subfolder (safe even if run from your Desktop or home folder).

Or manually:

1. Download the ZIP: <https://github.com/civenz-035/noneit-agent/archive/refs/heads/master.zip>
2. Extract it and double-click `install.bat`
3. Follow the on-screen steps

### macOS / Linux

Copy this command:

```bash
curl -L https://raw.githubusercontent.com/civenz-035/noneit-agent/master/install.sh -o install.sh && chmod +x install.sh && ./install.sh
```

## What the installer does automatically

1. **Downloads the source** into `noneit-agent\` when run outside the repo folder
2. **Checks Python 3.10+** (skips the Windows Store stub; on Windows tries `winget` if missing, otherwise shows download instructions)
3. **Creates a virtual environment** (`.venv`) so the system is untouched
4. **Installs dependencies** from `requirements.txt`
5. **Auto port detection** — if port 8000 is taken, picks the next free port (8001, 8002, ...)
6. **Opens the Web UI** at `http://127.0.0.1:8000/ui/` (or the chosen port) after the server responds

## After installation

- **Start the app:** double-click `start.bat` (Windows) or run `./start.sh` (macOS/Linux)
- **Open:** `http://127.0.0.1:8000/ui/` (or the port the launcher printed)

## First-Run GUI Setup

When no model is configured yet, a non-blocking notice appears on the welcome screen with a **Set up provider** button that opens **Settings → Providers**. Setup does not auto-open the modal or block chat.

Built-in presets (all OpenAI-compatible):
- **OpenAI** (`https://api.openai.com/v1`)
- **OpenRouter** (`https://openrouter.ai/api/v1`)
- **Google Gemini** (`https://generativelanguage.googleapis.com/v1beta/openai`)
- **Groq** (`https://api.groq.com/openai/v1`)
- **DeepSeek** (`https://api.deepseek.com/v1`)
- **Ollama (Local)** (`http://127.0.0.1:11434/v1`)
- **LM Studio (Local)** (`http://127.0.0.1:1234/v1`)
- **Bedrock Proxy** (`http://127.0.0.1:4098`)
- **Custom OpenAI-Compatible** (vLLM, LiteLLM, etc.)

Click **Test & List Models** to verify connectivity and list model IDs, then **Save Provider**. Settings are stored in `data/settings.json` (git-ignored) and hot-reload without a restart.

## Standard Settings GUI

Open **Settings → Standard Settings** to configure:
- Web search provider (`duckduckgo` / `brave`) and API key
- Memory embeddings and auto-memory extraction
- Token/cost budget guards
- Step budget of 1–500 (default 100) in **Settings → Agent**; runs also stop on 5 consecutive tool-error steps, 4 identical repeated tool-call steps, timeout, or budget guards
- Scheduler options and workspace root
- Terminal tab toggle and host/port

Changes in **Standard Settings** and in **Settings → Agent → Chat Defaults** auto-save about 0.6 s after you edit (marks `(restart)` apply after restarting the app).

**Settings → Agent → Chat Defaults** sets the defaults for new chats (stored in `data/settings.json`):

| Variable | Meaning |
|---|---|
| `DEFAULT_WORK_MODE` | `plan` / `brief` / `guided` / `auto`; empty follows legacy `APPROVAL_MODE` |
| `DEFAULT_WORKER` | `auto` (router picks) or a specialist: `general`, `researcher`, `coder`, `reviewer`, `math_analyst` |
| `WORKER_ROUTER_MODEL` | Optional model used only for automatic worker routing; empty uses the main model |

## SSH / Self-Host Servers

Open **Settings → เซิร์ฟเวอร์ SSH (SSH Servers)** to manage manual SSH nodes stored in `data/nodes/manual_nodes.json`:
- Add / edit / delete custom servers (`Node ID`, `Host`, `Port`, `User`, private key path, `Platform`, `Role`)
- **Test connection** probes the target and reports `platform` + `home_dir`, or the failing stage (`[connect]`, `[auth]`, `[sftp]`)
- **Public keys** lists `~/.ssh/*.pub` and click-to-copies a key for pasting into `authorized_keys`
- Auto-discovered nodes from `.env` / `~/.ssh/config` are listed read-only (`discovered` / `env`)
- The workspace picker's left panel has a **+ Add server** shortcut that opens this form directly

### Workspace resolution and remote preview

- `GET /api/agent/workspace?session_id=<id>` (or `?target=ssh://node`) reports the workspace backend actually in use: `root`, `kind` (`local`/`ssh`), `node`, `display_uri`, and `source` (`session-bound`, `target`, `override`, `env`, `default`).
- Every turn path (legacy `/api/agent/run`, shared sessions, approval resume, channels, and scheduled jobs) resolves the session's bound workspace before building tools and injects an `Active Workspace:` note into the model context, so file/shell tools never silently fall back to the global `WORKSPACE_ROOT`.
- A session bound to `ssh://<node>` whose node is not in the node mesh fails with a clear error instead of silently trying the hostname. Add `<node>.node.env` to `NONEIT_NODES_DIR` / `SSOT_NODES_DIR` (or the repo root / `data/nodes/`; template `deploy/nodes/termux.node.env.example`) or a `Host` entry in `~/.ssh/config`.
- `WORKSPACE_ROOT="$HOME"` now expands even when the service environment has no `HOME` (systemd); an unresolved `$VAR` fails startup with a clear error.
- Preview lists projects and serves static files for SSH workspaces by reading through the SSH backend (HTML/CSS root URLs are rewritten to token preview URLs). Starting a dev server stays local-only.
- Browser/App Preview device presets render at true device CSS dimensions (desktop `1280×800`) and scale down to fit narrow panes, so the framed page keeps a desktop layout instead of collapsing to mobile breakpoints.
- The workspace terminal uses a real POSIX PTY on Linux/macOS and native Windows ConPTY on Windows (Git Bash, MSYS2, PowerShell, CMD) with optional `pywinpty`/pipe fallbacks; output is decoded incrementally as UTF-8 so box-drawing and Powerline glyphs survive chunk boundaries.

## Update Notifications & One-Click Update

The UI checks the configured git remote (`origin`, or `upstream` if `origin` is unset):
- When newer commits are available, an **Update** notification pill appears in the top bar.
- Open **Settings → Updates** to inspect the changelog and click **Update Now** (runs a safe `git pull --ff-only` and refreshes `requirements.txt` if changed).

## For Developers

Requirements: Python 3.10+ and Node ≥18 only for the optional WhatsApp gateway.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # edit values; the app does not load .env itself
python -m pytest -q         # full test suite
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

On Windows, `./run.ps1` exports `.env` and starts the same server. The live smoke test is `python scripts/smoke_e2e.py http://127.0.0.1:8000` against a running server.

Key docs: `AGENTS.md` (contributor rules and code layout), `docs/` (specs, voice, workspace, CLI), `desktop/README.md` (Electron desktop app, local and remote server mode), `mobile/README.md` (Expo mobile app, web export and EAS builds), `whatsapp-gateway/README.md` (Baileys bridge).

Brand logo: the single source is `assets/brand/logo.png`; regenerate web, desktop and mobile icons with `python scripts/make_logo_assets.py` (or `python desktop/scripts/make-icons.py`).

### Desktop app

The Electron shell lives in `desktop/`. It runs the same `web/` UI and, by default, starts the local Python backend itself. It can also connect to a remote NoneIT Agent server (**Help → ตั้งค่าการเชื่อมต่อเซิร์ฟเวอร์…**) without starting a local backend.

```bash
npm --prefix desktop ci      # install Electron dependencies
npm --prefix desktop start   # run the desktop app
npm --prefix desktop test    # desktop unit tests
npm --prefix desktop run check
```

See `desktop/README.md` for remote mode, token storage, URL rules and troubleshooting.

### Mobile app (`mobile/`)

The Expo / React Native client lives in `mobile/` and connects to the same shared-session API as the web, desktop and CLI clients.

```bash
npm --prefix mobile ci
npm --prefix mobile run typecheck
npm --prefix mobile test -- --ci
cd mobile && npx expo export --platform web   # optional: writes mobile/dist/ served at /mobile/
```

The session list updates live over the cross-session SSE stream (`GET /api/shared/events`) and pending approvals are available at `GET /api/shared/approvals`. `/connect` is always served: it opens the exported app's connect screen when `mobile/dist/` exists, or an instruction page with the export command when it does not.

See `mobile/README.md` for Expo dev commands, `/mobile/` hosting, `CORS_ALLOW_ORIGINS`, and EAS Build (APK/AAB/IPA).

### CLI (`par`)

The terminal client lives in `par/` and talks to the same shared-session API as the web, desktop and mobile clients, so a session can be watched from several places at once.

```bash
pipx install .                 # or: python -m pip install -e .
par --help
python -m par --help           # same CLI when running from the repo
python scripts/par.py --help   # launcher for a checkout without installing
```

Configuration is read from flags first, then the environment:

- Server URL: `--url`, `PAR_URL` / `NONEIT_URL`, `NONEIT_NODE_FILE` (optional path to a `.node.env` file), the local `.env`, or the neutral default `http://127.0.0.1:8000`.
- Token: `--token`, `PAR_TOKEN` / `PAR_API_TOKEN`, `~/.config/par/token`, or the local `.env`. The CLI never writes tokens to disk.
- Model: `--model` or `PAR_MODEL`.

Common commands:

```bash
par --session work                         # interactive REPL
par --resume                               # pick an existing session, including one mid-turn
par --new scratch                          # new session in the REPL
par send --session work "hello"            # send one message and stream the answer
par run --session work "hello"             # alias for send
par attach work                            # live-follow a shared session (Ctrl-C detaches)
par attach work --no-follow --after 0      # replay history/events and exit
par sessions                               # list shared sessions
par status                                 # runtime status and pending approvals
par approve --session work RUN_ID           # approve a paused tool run (add --reject to deny)
```

Inside the REPL: `/sessions`, `/resume [id]`, `/new [id]`, `/history`, `/status`, `/cancel`, `/approvals`, `/approve [run_id] [reason]`, `/reject [run_id] [reason]`, `/model [name]`, `/help`, and `/exit`. Other slash commands such as `/clear` are sent to the server. Attach files with `@path/to/file`; missing files stay in the prompt and print a warning. Tool runs that need approval prompt with `y/n/a/q` in a terminal; when stdin is not a terminal the CLI prints the pending run id and exits so another client (or `par approve`) can resolve it.

Use `--plain` or `NO_COLOR=1` for ANSI-free output (automatic when piped), `--verbose` for full tool output and extra status, and `--json` for JSON/NDJSON output suitable for scripts. SSE streams reconnect with `Last-Event-ID` and replay from the last event id.

Exit codes: `0` complete, `1` error, busy, or approval pending, `130` cancelled/interrupted or attach detached, `2` usage/config error.

### Maintainer: Building and Releasing

**`noneit-agent` is the single consolidated repo** for backend, web UI, desktop app, mobile app, CLI (`par/`), and deployment (`deploy/deploy_lightsail.sh` targeting `noneit-agent.service`, default port `8100`). Private env/data files remain git-ignored and backed up outside git.

Rules:

- Never commit `.env`, `data/`, tokens, or private operational secrets into this repo.
- Keep `desktop/`, `mobile/`, `par/`, and `app/` pointing at the same `/api/shared/sessions` contract so all clients share sessions cleanly.
- On the Lightsail server, deploy with:

```bash
cd ~/noneit-agent && bash deploy/deploy_lightsail.sh
```

```bash
# Run the full test suite before every release
python -m pytest -q
npm --prefix desktop run check && npm --prefix desktop test
npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci

# Publish changes
git push origin master
```

The one-line installers bootstrap an empty folder: they download the repository ZIP/tarball from `master`, extract it into the current directory, and then run the bundled `install.bat` / `install.sh`.

## Standalone Modules

| File | Purpose |
|---|---|
| `VERSION` | Single source of truth for the release version (SemVer) |
| `scripts/version_sync.js` | Propagates `VERSION` to every manifest; `npm run version:sync` / `version:check` / `version:bump <patch\|minor\|major\|x.y.z>` |
| `app/api/routes/settings_providers.py` | Provider presets, masked reads, test connection and standard settings API |
| `app/core/updater.py` | Version checker and safe fast-forward updater |
| `app/api/routes/updates.py` | `/api/updates/status` and `/api/updates/apply` |
| `web/js/providers_ui.js`, `web/css/providers_ui.css` | GUI tabs and top-bar update notification |
| `install.bat` / `start.bat` / `install.sh` / `start.sh` | One-click installers and launchers (self-bootstrapping from `master`) |

## Troubleshooting

- **`install.bat` fails in an empty folder:** download the repository first, or use the one-line command above (it fetches the ZIP and extracts it before installing).
- **Port 8000 is in use:** the launcher scans for the next free port (8001, 8002, ...) and prints the URL it chose.
- **Page opens before the server is ready:** the launcher waits a few seconds before opening the browser; refresh the tab if you still see a connection error.
- **No model configured:** a non-blocking notice on the welcome screen has a **Set up provider** button that opens Settings → Providers. Pick a preset, enter the API key, click **Test & List Models**, then **Save Provider**.
- **Update button does nothing:** the updater needs a git checkout with the `origin` remote and a clean working tree.
- **Preview shows the wrong project:** Preview follows the active session's workspace (the workspace pill in the top bar), not the global `WORKSPACE_ROOT`. Use the **Project / โปรเจกต์** selector above the preview bar to choose the workspace root or a detected app folder (for example `frontend/`). The choice is remembered per workspace in `data/preview_projects.json`. Auto-fix (`select_subdir`) changes only this preview selection and never rewrites the global workspace root.
- **Preview shows an error (app won't start):** click **🔧 แก้ให้อัตโนมัติ** in the Preview panel — it selects the right project subfolder (e.g. `frontend/`), runs `npm install` / `npm run build` / `pip install -r requirements.txt` when needed, and retries. If the error is unknown, **🤖 ให้ AI ช่วยแก้** sends the error and workspace context to the agent.
