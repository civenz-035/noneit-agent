# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-28 16:57 · commit `1935142` (master)
> **Dirty files:** 1 · **Last commit:** fix(mobile): strip /ui|/mobile|/connect from remote URL and allow iOS ATS HTTP
> **Tests:** (run `python scripts/handoff.py --write --tests` to update)
<!-- HANDOFF:FACTS:END -->

## Current Status

**UX Phase 2A** (`feat/mlai-ux-phase2`, branched from `master` `cd41643`) adds:
- Backend `app/api/routes/settings_agent.py` — `GET/POST /api/settings/agent` for default work mode, default worker and worker-router model (validated, normalized, clears overrides on empty, hot-reload via settings overlay). Fallbacks live in `app/core/work_modes.default_mode()`, `app/core/workers.default_worker()`; `/api/shared/options` and session defaults now use them.
- Config/docs: `DEFAULT_WORK_MODE`, `DEFAULT_WORKER`, `WORKER_ROUTER_MODEL` in `app/config.py`, `app/settings_store.py` catalog, overview allowlist, `.env.example`, `README.md`.
- Frontend: `web/js/settings_agent_ux.js` shared renderer + 600 ms debounced `createAutoSaver`; `web/js/providers_standard.js` extracted from `providers_ui.js` with auto-save (no manual Save button); `web/css/agent_settings.css`. The shared renderer mounts inside the existing Settings → Agent pane as "Chat Defaults" (the modal already had an `agent` tab).
- Tests: `tests/test_ux_pack2_agent.py` (10 tests, temp settings store isolation, Node debounce check).

Previous status: `feat/par-cli-ux` (`554574b`) is merged into `master` (`v0.6.0`), along with the mobile remote-URL connection fix.

- **par CLI Phase 1–3 TUI** (`par/render.py`, `par/spinner.py`, `par/slash_commands.py`, `par/cli.py`, `par/tui/*`, `par/stream_clean.py`) — UTF-8 streams, Thai combining clusters, TTY markdown, `/cost`, pickers, piped stdin, full-screen Textual TUI (session tabs, approvals, output cards, markdown, autocomplete, local shell, DSML stripping); `--no-tui` / `--legacy-repl` keep the old REPL; `pyproject.toml` adds `textual>=0.80.0`.
- **Mobile remote URL fix** (`mobile/src/lib/config.ts`, `mobile/app.json`, `mobile/tests/config.test.ts`) — `normalizeBaseUrl` now strips pasted `/ui`, `/mobile/*`, and `/connect` shell paths (while keeping reverse-proxy prefixes like `/agent`); iOS `NSAppTransportSecurity` allows local/Tailscale HTTP.
- **Release v0.6.0** — Settings tabs polish, version parity (`0.6.0` across `VERSION`, root, desktop, mobile, `pyproject.toml`), `/ui/` `no-cache`, session title persistence.

## Verification

- `python -m pytest -q` — 592 passed, 1 warning (on `feat/mlai-ux-phase2`, 2026-12-28); baseline on `master` `cd41643` was 582 passed.
- Browser (`/ui/` via preview): Settings → Agent shows "Chat Defaults"; typing and clearing the router model auto-saved (API returned `worker_router_model: ""`); zero page/console errors; accessibility scan clean after adding labels and fixing heading order.
- `node --check` on `settings_agent_ux.js`, `providers_standard.js`, `providers_ui.js` — clean.
- `node scripts/run_py.js -m pytest -q` — 581 passed, 1 skipped (on `feat/par-cli-ux` `554574b`).
- `ruff check par` — all checks passed; `textual` installed in `.venv`.
- `npm --prefix desktop run check && npm --prefix desktop test` — 21 files checked, 75 passed.
- `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` — tsc clean, 5 suites / 56 passed (after URL fix).
- Every changed file under `par/`, `mobile/`, and `tests/` stays under 600 lines.

## Do First

1. Rebuild/re-export mobile (`cd mobile && npx expo export --platform web` if serving `/mobile/`, or new EAS build) and confirm remote URL connect on a real phone.
2. Add Android cleartext HTTP config (via `expo-build-properties` when ready) if connecting over plain `http://` Tailscale/LAN from a standalone APK.
3. Run the TUI by hand against a dev server (`python -m par` on a TTY) and fix anything the Pilot tests missed.

## Issues / Limits

- `textual` is declared in `pyproject.toml`, not `requirements.txt`.
- Android standalone APKs block plain `http://` by default until `usesCleartextTraffic` is added via config plugin.
- Workspace picking in the TUI is display-level — no server workspace-switch endpoint exists.
- Local untracked `handoff-report.md` and ignored `scripts/deploy.{ps1,sh}` remain on the workstation only.

## Backlog

- Android build pipeline (`versionCode` 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.
- TUI: wire workspace picking to a real endpoint once one exists.

## Changelog

- 2026-12-28 fix(mobile): strip `/ui`, `/mobile/*`, `/connect` from remote URL; allow iOS ATS HTTP
- 2026-12-28 merge: `feat/par-cli-ux` (`554574b`) into `master` (TUI approvals, output cards, markdown, autocomplete, local shell, DSML stripping)
- 2026-12-27 feat(par): textual TUI full-screen mode with DSML sanitization (`d2e6ff0`)
- 2026-12-27 refactor(par): `/cost` renders all API errors generally (`84f6015`, `7f0cfe0`)
- 2026-12-27 feat(par): phase 2 CLI UX — `/cost`, pickers, piped stdin, model list (`f326b3d`)
- 2026-12-27 feat(par): terminal UX phase 1 (`bd6a728`, `99467cc`, `9cba0c5`)
- 2026-12-28 fix(release): Settings initial pane/auto-fetch, version badge parity, `no-cache` on `/ui/`, session title (`26d118c`)
