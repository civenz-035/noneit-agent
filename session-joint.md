# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2027-01-01 11:55 · commit `7943ebd` (master)
> **Dirty files:** 0 · **Last commit:** fix(ui): add missing settings i18n keys and enforce 12px font floor
> **Tests:** 702 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

**Workspace Code Zone overhaul verified on `master`** (on top of release candidate `0.7.1`, base `561a900`):

- Unified Workspace Shell: docked panes at `>= 900px`, full-viewport overlay below `900px`, single `PARWorkspace` controller with cross-session state reset.
- Local no-CDN editor (`web/js/editor_highlight.js`, line gutter, selection-to-chat) plus open-file rename/delete path sync.
- Browser/App Preview renders device presets at true device CSS dimensions (desktop `1280×800`) scaled down to fit narrow panes (`MIN_SCALE = 0.1`).
- Windows terminal uses native ConPTY (`app/workspace/windows_conpty.py`, `app/workspace/windows_terminal.py`) with optional `pywinpty`/pipe fallbacks and incremental UTF-8 decoding across split multibyte chunks.
- Single-row adaptive toolbars (`web/css/compact_single_row.css`, `web/js/compact_bars.js`): container-query compaction for Chat topbar, composer, Browser, and Terminal, compact device dropdown, and Chat squeeze down to `268px`.
- Verification: `pytest` **702 passed / 1 skipped**; desktop **75 passed**; mobile **57 passed**; `ruff check par` and `version:check` (`0.7.1`) passed; full ship gate passed.
- Settings upgrade verified on `master` (`515147e`, `7943ebd`): added Python plugin installer (`app/tools/plugin_installer.py`), usage/cost dashboard (`app/observability/cost.py`, `web/js/settings_usage.js`, `web/css/settings_usage.css`), plugin UI (`web/js/settings_plugins.js`, `web/css/settings_plugins.css`), custom node test/duplicate controls, missing `en.js` keys, and `>= 12px` CSS font floor.
- `app/main.py` also exposes `GET /health` at the root alongside `/api/health`.
- Deployment has not run. `PRIVATE_OPS.md` is absent, so production host/app path/health URL must be supplied before deployment.

## Do First

1. Deploy `0.7.1` after the production SSH alias, app path, and health/UI URL are confirmed.
2. Decide whether to remove unreferenced `web/js/review.js` and `web/css/review.css` in a follow-up cleanup.
3. Review two old local `pre-verify-ship-local` stashes before removing them.

## Issues / Limits

- `PRIVATE_OPS.md` is missing; deployment target details are required before release deployment.
- The headless Chrome `1280×800` bounding-box audit was run manually outside CI; a quick visual pass is still worthwhile for browser chrome/device presets.
- `RunGuard` state resets after an approval pause/resume (new `AgentLoop` instance).
- All 34 changed/untracked files were privacy-scanned (no personal paths, hostnames, or private/Tailscale IPs) and every Python/JS/CSS module is strictly `< 600` lines except the `web/js/locales/en.js` allowlist.

## Changelog

- 2027-01-01 `fix(ui): add missing settings i18n keys and enforce 12px font floor` (`7943ebd`) — added 20 missing English entries in `web/js/locales/en.js` and raised `<12px` font sizes in `settings_plugins.css`/`settings_usage.css` to `12px`; full ship gate passed (702 passed, 1 skipped; desktop 75 passed; mobile 57 passed).
- 2027-01-01 `feat(settings): add plugin installer, usage stats, and node controls` (`515147e`) — 13 files: Python plugin installer, usage/cost breakdown, plugin/usage UI tabs, node test/duplicate controls, and `tests/test_settings_upgrade.py`.
- 2026-12-31 `fix(workspace): unify shell, local editor, scaled desktop viewport, Windows ConPTY UTF-8, and single-row compact UI` — 34 files: unified Workspace Shell, local no-CDN editor with line gutter + selection-to-chat, scaled `1280×800` desktop preview, native Windows ConPTY + incremental UTF-8 terminal, single-row adaptive toolbars (`compact_single_row.css`, `compact_bars.js`) with `268px` Chat squeeze; headless Chrome `1280×800` bounding-box audit passed (0 console errors); full ship gate passed (697 passed, 1 skipped).
- 2026-12-31 `chore(release): bump version to 0.7.1` — all eight manifests aligned; full ship gate passed (672 passed, 1 skipped).
- 2026-12-31 `fix(editor): add local no-CDN syntax highlight and harden max-steps boot` (`a03f4ab`) — local highlighter, boot hardening, `test_editor_highlight.py`; full ship gate green (672 passed).
- 2026-12-30 `chore(config): add textual dependency and align env example` (`3834129`) — committed pending config changes.
- 2026-12-30 `feat(agent): raise step ceiling and add stuck-run guards` (`17fc4fc`) — default max steps 100 / cap 500, error-streak and repeated-call guards, UI migration, 8 new tests.
- 2026-12-29 `chore(release): bump version to 0.7.0` (`7845911`) — synced 8 manifests to `0.7.0`.
- 2026-12-29 `feat(workspace): add IDE split pane, terminal profile picker, selection-to-chat, and responsive toolbar fixes` (`08489e0`) — 23 files, all `< 600` lines.
