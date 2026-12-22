# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-22 11:00 · commit `e263a58` (master)
> **Dirty files:** 1 · **Last commit:** Update from ML AI Code
> **Tests:** 438 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

- Phase 2 modularization is complete: every code/style module stays under 600 lines; the only exception is the flat i18n dictionary `web/js/locales/en.js` (614 lines).
- Backend split: workspace preview and node mesh logic now live in focused modules (`node_discovery.py`, `node_mesh.py`, `preview_detect.py`, `workspace_preview.py`).
- Frontend split: CSS is divided into domain files (chat, composer/voice, files/nav, panels, preview/theme, tools/drawers, workspace, picker, terminal) and JS helpers are split into `composer_attachments.js`, `files_ops.js`, `inspector_dom.js`, `providers_updates.js`, `voice_*` and `workspace_*`.
- Latest split modules load in dependency order; all `/ui/` assets return 200 on the initial shell load.
- WSL `.venv` is installed; full suite passes there: **438 passed, 1 skipped**.
- `tests/test_par_cli.py` still has an uncommitted local edit (privacy sanitization plus `importorskip`) and needs a decision before commit.

## Do First

1. Resolve the local diff in `tests/test_par_cli.py` (align with installed `par.config` or keep skip behavior) and commit it.
2. Finish the real-browser flow pass on the split UI (`web/index.html`, `web/js/providers_ui.js`, `web/js/workspace_controls.js`) using a clean server, not concurrent with pytest.
3. Confirm the deploy target for `deploy/noneit-agent.service`; upstream has no app deploy script.

## Issues / Limits

- Running Windows pytest from the UNC WSL path (`\\wsl.localhost\...`) makes SQLite fail with `database is locked` on `data/*.db`; run tests in WSL `.venv` instead.
- `tests/test_par_cli.py` fails on Windows when the optional `par` package is installed: the test now writes `demo-node.node.env`, while `par.config` reads `dice-lab.node.env`. It is skipped in WSL because `par` is not installed.
- Upstream has no app deploy script: `deploy/deploy_lightsail.sh` was removed in `c777d1b`.
- Browser verification is incomplete: the shell loaded cleanly before auth was disabled, but the post-restart interaction pass hit SQLite locks while pytest was running and was not rerun.

## Backlog

- Exercise changed UI flows in a clean browser session: Settings providers/updates, Files, Preview, workspace picker, composer attachments/settings, inspector, terminal/review drawers.
- Commit or resolve the pending `tests/test_par_cli.py` change.
- Decide deployment target and verify `/api/health` after deploy.

## Changelog

- `e263a58` Update from ML AI Code
- `0402d09` refactor(foundation): resolve workspace circular import, unlock tests, sanitize git index
- `8e16643` fix(handoff): exclude skipped tests from pass count
- `a3de51e` fix(ui): improve mobile workspace and preview behavior
- `355fc69` fix(preview): bind workspace dev servers to APP_HOST for remote previews
- `6514a5e` docs: Phase 4B manual SSH server settings UI, test connection, picker shortcut 2026-12-21

## Notes

- If the facts block is stale, regenerate it with `python scripts/handoff.py --write --tests` from the repository root.
- Keep `HANDOFF:FACTS` markers on their own lines; the script replaces only the block between them.
