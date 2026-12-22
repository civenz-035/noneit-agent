# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-22 14:03 · commit `2336c22` (master)
> **Dirty files:** 0 · **Last commit:** chore(tests): remove downstream-only test_par_cli.py
> **Tests:** 438 passed
<!-- HANDOFF:FACTS:END -->

## Current Status

- Phase 2 modularization is complete: every code/style module stays under 600 lines; the only exception is the flat i18n dictionary `web/js/locales/en.js` (614 lines).
- Backend split: workspace preview and node mesh logic now live in focused modules (`node_discovery.py`, `node_mesh.py`, `preview_detect.py`, `workspace_preview.py`).
- Frontend split: CSS is divided into domain files (chat, composer/voice, files/nav, panels, preview/theme, tools/drawers, workspace, picker, terminal) and JS helpers are split into `composer_attachments.js`, `files_ops.js`, `inspector_dom.js`, `providers_updates.js`, `voice_*` and `workspace_*`.
- Latest split modules load in dependency order; all `/ui/` assets return 200 on the initial shell load.
- WSL `.venv` is installed; full suite passes there: **438 passed**.
- Removed `tests/test_par_cli.py` (no `par/` CLI package in this repo).
- Real-browser shell check on `http://127.0.0.1:8137/ui/` passed static assets (`63× 200`), `100dvh` viewport lock (`499px`), and `#chat` scrolling.

## Do First

1. Run an authenticated real-browser flow pass on the split UI (`web/index.html`, `web/js/providers_ui.js`, `web/js/workspace_controls.js`) — unauthenticated load currently hits `4× 401` on bootstrap fetches.
2. Confirm whether bootstrap fetches (`/api/agent/workspace/root`, `/api/agent/approvals`, `/api/settings/providers`, `/api/updates/status`) should wait for auth before firing when `auth_required` is `true`.
3. Confirm the deploy target for `deploy/noneit-agent.service`; upstream has no app deploy script.

## Issues / Limits

- Running Windows pytest from the UNC WSL path (`\\wsl.localhost\...`) makes SQLite fail with `database is locked` on `data/*.db`; run tests in WSL `.venv` instead.
- Upstream has no app deploy script: `deploy/deploy_lightsail.sh` was removed in `c777d1b`.
- Browser verification confirmed the unauthenticated shell (`63× 200`, `100dvh` PASS, `#chat` scroll PASS), but 4 protected bootstrap fetches returned `401` behind the sign-in modal; post-login interactive verification is still pending.

## Backlog

- Guard the 4 bootstrap fetches behind `authenticated` state (or `auth_required === false`) to eliminate `401` console errors on the sign-in screen.
- Exercise changed UI flows in an authenticated browser session: Settings providers/updates, Files, Preview, workspace picker, composer attachments/settings, inspector, terminal/review drawers.
- Decide deployment target and verify `/api/health` after deploy.

## Changelog

- `2336c22` chore(tests): remove downstream-only test_par_cli.py
- `a5263a0` docs: refresh handoff and test status 2026-12-22
- `e263a58` Update from ML AI Code
- `0402d09` refactor(foundation): resolve workspace circular import, unlock tests, sanitize git index
- `8e16643` fix(handoff): exclude skipped tests from pass count
- `a3de51e` fix(ui): improve mobile workspace and preview behavior
- `355fc69` fix(preview): bind workspace dev servers to APP_HOST for remote previews
- `6514a5e` docs: Phase 4B manual SSH server settings UI, test connection, picker shortcut 2026-12-21

## Notes

- If the facts block is stale, regenerate it with `python scripts/handoff.py --write --tests` from the repository root.
- Keep `HANDOFF:FACTS` markers on their own lines; the script replaces only the block between them.
