# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-28 22:46 · commit `82bceba` (master)
> **Dirty files:** 1 · **Last commit:** Merge branch 'feat/mlai-ux-phase1' into master
> **Tests:** 606 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` at merge `82bceba` (after `f9a005c` sub-600 guardrail + `768d942` UX Phase 1) is the final 0.6.0 ship candidate:
- **UX Phase 1** (`768d942`): Fit/Phone/Tablet/Desktop preview viewport with Scale% badge (`web/js/preview_viewport.js`, `web/css/ux_pack1.css`), <=560px single-row mobile topbar, rich bilingual `+` menus, `files_ops.js` split into `files_ops_dialogs.js`.
- **UX Phase 2** (`dc93a76`): `GET/POST /api/settings/agent` for default work mode/worker + worker-router model, Settings auto-save (600 ms debounced), `providers_standard.js` split from `providers_ui.js`.
- **TUI Workspace Switching** (`5b09af8`): live local & SSH session workspace binding via `/workspace` (`par/workspace_api.py`, `par/tui/actions.py`).
- **Mobile Connectivity** (`ff3bf9f`): Android `usesCleartextTraffic` via `expo-build-properties` + remote URL query/hash stripping.
- **Repo-wide `< 600`-line modularization** (`f9a005c`): `shared_turn.py` and test suites split; **0 violations** across all 408 tracked `.py`/`.js`/`.ts`/`.tsx`/`.css` files (excluding `web/js/locales/en.js`).
- Tests: `tests/test_ux_pack1.py`, `tests/test_ux_pack2_agent.py`, `tests/test_par_tui_workspace.py`, `tests/test_session_workspace_turns.py`, `tests/test_voice_channel_notes.py`, `tests/test_voice_channel_regressions.py`.

Previous status: `feat/par-cli-ux` (`554574b`) is merged into `master` (`v0.6.0`), along with the mobile remote-URL connection fix.

- **par CLI Phase 1–3 TUI** (`par/render.py`, `par/spinner.py`, `par/slash_commands.py`, `par/cli.py`, `par/tui/*`, `par/stream_clean.py`) — UTF-8 streams, Thai combining clusters, TTY markdown, `/cost`, pickers, piped stdin, full-screen Textual TUI (session tabs, approvals, output cards, markdown, autocomplete, local shell, DSML stripping); `--no-tui` / `--legacy-repl` keep the old REPL; `pyproject.toml` adds `textual>=0.80.0`.
- **Mobile remote URL fix** (`mobile/src/lib/config.ts`, `mobile/app.json`, `mobile/tests/config.test.ts`) — `normalizeBaseUrl` now strips pasted `/ui`, `/mobile/*`, and `/connect` shell paths (while keeping reverse-proxy prefixes like `/agent`); iOS `NSAppTransportSecurity` allows local/Tailscale HTTP.
- **Release v0.6.0** — Settings tabs polish, version parity (`0.6.0` across `VERSION`, root, desktop, mobile, `pyproject.toml`), `/ui/` `no-cache`, session title persistence.

## Verification

- `node scripts/run_py.js .tmp/check_lines.py` — 408 tracked files checked, `VIOLATIONS_GE_600: []`.
- `node scripts/run_py.js -m pytest -q` — 606 passed, 1 skipped (master `82bceba`, 2026-12-28).
- `ruff check par` — all checks passed.
- `npm --prefix desktop run check && npm --prefix desktop test` — 21 files checked, 75 passed.
- `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` — tsc clean, 5 suites / 57 passed.
- `cd mobile && npx expo export --platform web` — exported `dist`.
- `npm run version:check` — all targets match `0.6.0`.

## Do First

1. Rebuild standalone mobile apps (EAS) so the `expo-build-properties` cleartext config lands in the APK; confirm remote URL connect on a real phone.
2. Run the TUI by hand against a dev server (`python -m par` on a TTY) and verify live `/workspace` switching for local and SSH sessions.
3. Run `./deploy/deploy_lightsail.sh` on `dice-lab` and verify `/api/health` reports the pushed `git_sha`, `/mobile/` serves the fresh export, and `noneit-agent.service` stays active.

## Issues / Limits

- `textual` is declared in `pyproject.toml`, not `requirements.txt`.
- Android standalone APKs built before `ff3bf9f` still block plain `http://`; rebuild to pick up `usesCleartextTraffic` via `expo-build-properties`.
- Repo-wide `< 600`-line compliance: 0 violations across all 408 tracked code/CSS files (only `web/js/locales/en.js` is exempt as the flat i18n dictionary).
- Local untracked `handoff-report.md` and ignored `scripts/deploy.{ps1,sh}` remain on the workstation only.

## Backlog

- Android build pipeline (`versionCode` 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.
- TUI: wire workspace picking to a real endpoint once one exists.

## Changelog

- 2026-12-28 final ship: merged `f9a005c` + `768d942` into `master`:
  - UX Phase 1 (`768d942`): Fit/Phone/Tablet/Desktop preview + Scale% badge, <=560px single-row mobile topbar, rich bilingual `+` menus, `files_ops.js` split.
  - UX Phase 2 (`dc93a76`): `/api/settings/agent` Default Mode/Worker + Settings auto-save + `providers_standard.js` split.
  - TUI Workspace Switching (`5b09af8`): live local & SSH session workspace binding via `/workspace`.
  - Mobile Connectivity (`ff3bf9f`): Android `usesCleartextTraffic` via `expo-build-properties` + URL query/hash stripping.
  - Repo-wide `< 600`-line modularization (`f9a005c`): `shared_turn.py` & test suite splits -> 0 violations across all 400+ files.
- 2026-12-28 fix(mobile): strip `/ui`, `/mobile/*`, `/connect` from remote URL; allow iOS ATS HTTP
- 2026-12-28 merge: `feat/par-cli-ux` (`554574b`) into `master` (TUI approvals, output cards, markdown, autocomplete, local shell, DSML stripping)
- 2026-12-27 feat(par): textual TUI full-screen mode with DSML sanitization (`d2e6ff0`)
- 2026-12-27 refactor(par): `/cost` renders all API errors generally (`84f6015`, `7f0cfe0`)
- 2026-12-27 feat(par): phase 2 CLI UX — `/cost`, pickers, piped stdin, model list (`f326b3d`)
- 2026-12-27 feat(par): terminal UX phase 1 (`bd6a728`, `99467cc`, `9cba0c5`)
- 2026-12-28 fix(release): Settings initial pane/auto-fetch, version badge parity, `no-cache` on `/ui/`, session title (`26d118c`)
