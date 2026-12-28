# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 23:38 · commit `d2e6ff0` (feat/par-cli-ux)
> **Dirty files:** 0 · **Last commit:** feat(par): textual TUI full-screen mode with DSML sanitization
> **Tests:** 575 passed
<!-- HANDOFF:FACTS:END -->

## Current Status

Branch `feat/par-cli-ux` is 7 commits ahead of `master` (`cc0816a`) and pushed to `origin`. `master` stays the release branch (`v0.6.0`, synced with `origin/master`).

- **par CLI Phase 1** (`par/render.py`, `par/spinner.py`, `par/slash_commands.py`, `par/cli.py`) — UTF-8 streams, Thai combining clusters kept attached, TTY markdown rendering, spinner TTY guard, header hint line, footer elapsed time, slash commands.
- **par CLI Phase 2** — `/cost`, session/model/workspace pickers, piped stdin prompt, model list; `/cost` auth errors surface server reason and status without branching on status codes (`par/slash_commands.py`).
- **par CLI Phase 3 TUI** (`par/tui/app.py`, `widgets.py`, `screens.py`, `styles.tcss`, `par/stream_clean.py`, `par/render_helpers.py`, `tests/test_par_tui.py`) — full-screen Textual TUI: session tabs, streaming chat, grouped tool calls, approval banner, context sidebar, status bar, Ctrl+P palette, Esc interrupt, pickers; DSML tool markup stripped from streamed text; `--no-tui` / `--legacy-repl` keep the old REPL; `pyproject.toml` adds `textual>=0.80.0`.
- **Module size** — every `par/` file and test file under 600 lines (largest: `par/render.py` 552, `par/tui/app.py` 519).
- **Release v0.6.0** (already on `master`) — Settings tabs polish, version parity, `/ui/` `no-cache`, session title persistence.

## Verification

- `.venv/bin/python scripts/handoff.py --write --tests` — 575 passed, 0 dirty files (run this session on `d2e6ff0`).
- `.venv/bin/python -m ruff check par tests/test_par_tui.py tests/test_par_tty_ux.py tests/test_par_phase2.py` — all checks passed.
- `.venv/bin/python -m pytest tests/test_par_tty_ux.py tests/test_par_phase2.py tests/test_par_tui.py -q` — 37 passed.
- Earlier on this branch: `node scripts/run_py.js -m pytest -q` 575 passed; desktop `npm test` 75 passed; `npm run build` passed.
- Not verified: a live TUI session against a real server or in a real terminal (covered only by Textual Pilot tests with a fake client).
- Not run this session: mobile typecheck/Jest, live browser UI check, production deploy.

## Do First

1. Open a PR for `feat/par-cli-ux` into `master` and review the diff (`par/tui/app.py`, `par/cli.py`).
2. Run the TUI by hand against a dev server (`python -m par` on a TTY) and fix anything the Pilot tests missed.
3. Run `./deploy/deploy_lightsail.sh` on `master` for `v0.6.0` and confirm `/api/health` 200 and live `/ui/` 0 console errors.

## Issues / Limits

- `textual` was installed into `.venv` by pip and declared in `pyproject.toml`, not `requirements.txt`; `requirements.txt` was left untouched.
- Workspace picking in the TUI is display-level — no server workspace-switch endpoint exists.
- Local untracked `handoff-report.md` and ignored `scripts/deploy.{ps1,sh}` remain on the workstation only.

## Backlog

- Android build pipeline (`versionCode` 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.
- TUI: wire workspace picking to a real endpoint once one exists.

## Changelog

- 2026-12-27 feat(par): textual TUI full-screen mode with DSML sanitization (`d2e6ff0`)
- 2026-12-27 refactor(par): `/cost` renders all API errors generally, auth errors show reason and status (`84f6015`, `7f0cfe0`)
- 2026-12-27 feat(par): phase 2 CLI UX — `/cost`, pickers, piped stdin, model list (`f326b3d`)
- 2026-12-27 feat(par): terminal UX phase 1 — UTF-8, Thai clusters, spinner, TTY markdown, slash commands (`bd6a728`, `99467cc`, `9cba0c5`)
- 2026-12-28 fix(release): Settings initial pane/auto-fetch, version badge parity, `no-cache` on `/ui/`, session title (`26d118c`)
- 2026-12-27 feat(settings): Plugin, Skills, Vault, Usage, Appearance tabs (`0be5ada`)
