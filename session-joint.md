# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2027-01-02 20:28 · commit `bfcf6e9` (master, release `0.8.1`)
> **Dirty files:** 0 · **Last commit:** chore(release): bump version to 0.8.1 and verify Skills & Commands UI
> **Tests:** 768 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

**Release `0.8.1` ready on `master`** (upgraded from `0.8.0`, base `bfcf6e9`):

- Unified Workspace Shell: docked panes at `>= 900px`, full-viewport overlay below `900px`, single `PARWorkspace` controller with cross-session state reset.
- Local no-CDN editor (`web/js/editor_highlight.js`, line gutter, selection-to-chat) plus open-file rename/delete path sync.
- Browser/App Preview renders device presets at true device CSS dimensions (desktop `1280×800`) scaled down to fit narrow panes (`MIN_SCALE = 0.1`).
- Windows terminal uses native ConPTY (`app/workspace/windows_conpty.py`, `app/workspace/windows_terminal.py`) with optional `pywinpty`/pipe fallbacks and incremental UTF-8 decoding across split multibyte chunks.
- Single-row adaptive toolbars (`web/css/compact_single_row.css`, `web/js/compact_bars.js`): container-query compaction for Chat topbar, composer, Browser, and Terminal, compact device dropdown, and Chat squeeze down to `268px`.
- Verification: `pytest` **768 passed / 1 skipped**; `version:check` (`0.8.1`) passed; full ship gate passed.
- Settings upgrade verified on `master` (`515147e`, `7943ebd`): added Python plugin installer (`app/tools/plugin_installer.py`), usage/cost dashboard (`app/observability/cost.py`, `web/js/settings_usage.js`, `web/css/settings_usage.css`), plugin UI (`web/js/settings_plugins.js`, `web/css/settings_plugins.css`), custom node test/duplicate controls, missing `en.js` keys, and `>= 12px` CSS font floor.
- `app/main.py` also exposes `GET /health` at the root alongside `/api/health`.
- Deployment target details live in local gitignored `PRIVATE_OPS.md` (SSH host alias, remote app path, health/UI URLs); deploy runs via `/verify-ship --deploy`.

## Do First

1. Confirm production `/api/health` `git_sha` matches the pushed `master` after deploy.
2. Review two old local `pre-verify-ship-local` stashes before removing them.

## Issues / Limits

- `PRIVATE_OPS.md` is local-only (gitignored); fresh clones must recreate it before `--deploy`.
- **Line-ceiling watchlist:** `app/core/agent.py` (598 lines) and `web/js/app.js` (594 lines) are near the `< 600` line ceiling; extract companion modules before adding new logic to either file.
- All changed files remain strictly `< 600` lines except the `web/js/locales/en.js` allowlist.

## Changelog

- 2027-01-02 `chore(release): bump version to 0.8.1 and verify Skills & Commands UI` — aligned all 8 manifests to `0.8.1`; live headless Chrome CDP Visual QA on `Settings -> Skills & Commands` at `1280×800` and `390×844` (0 console errors, `>= 12px` floor, zero overflow, TH/EN live toggle, live create → `/` slash autocomplete → delete verified); fixed stuck `Loading...` placeholder in `web/js/settings_commands.js` and primary button contrast (`var(--accent-ink)`) in `web/css/settings_commands.css`.
- 2027-01-02 `feat(ui): upgrade Settings to Skills & Commands with auto-import and live slash sync` (`bfcf6e9`) — Phase B: added Commands tab, `settings_commands.js`/`.css`, auto-detect file import modal, and live `par:commands-updated` `/` autocomplete sync.
- 2027-01-02 `feat(commands): wire live skills to slash commands and add custom command registry with auto-import` (`78e04e0`) — Phase A: backend hot-reload for live skills + custom slash command registry and auto-import API.
- 2027-01-02 `chore(release): bump version to 0.8.0` (`114ac34`) — aligned all 8 manifests (`VERSION`, `package.json`, `desktop/package.json`, `mobile/package.json`, `mobile/app.json`, `pyproject.toml`, `par/__init__.py`, `tools/ui-comments/package.json`) to `0.8.0`; full ship gate passed and deployed.
- 2027-01-02 `docs(handoff): complete browser visual QA for Agent Work UX and update session-joint` (`f124415`) — live headless Chrome CDP visual QA across `1280×800`, `268px` squeeze, and `390×844` (0 console errors, `>= 12px` text floor, TH/EN live toggle verified); updated `web/css/agent_plan_ui.css` to use NoneIT Studio dark/light theme tokens (`--surface`, `--border`, `--accent`, `--warn`, `--ok`, `--danger`) and `@container (max-width: 340px)` wrapping so `#agent-plan-card` has zero overflow or clipping at narrow widths.
- 2027-01-02 `feat(agent): register update_plan tool and add mid-run steer queue` (`4094206`) — Phase 2B: registered `update_plan` tool and added Mid-Run Steer queue API + busy-state send-as-steer wiring (`744 passed, 1 skipped`).
- 2027-01-02 `fix(agent): repair test regressions and finalize Phase 1 & 2A audit` (`1f7a900`) — finalized Phase 1 & 2A audit and test regression fixes.
- 2027-01-02 `feat(agent): persist RunGuard, add cost budget guard, live PlanTracker UI, and remove unused review assets` (`87580e9`) — Phase 1 (RunGuard pause/resume persistence, cost budget guard, removed unused `web/js/review.js` and `web/css/review.css`) & Phase 2A (`PlanTracker`, collapsible Live Plan UI).

- 2027-01-01 `fix(ui): add missing settings i18n keys and enforce 12px font floor` (`7943ebd`) — added 20 missing English entries in `web/js/locales/en.js` and raised `<12px` font sizes in `settings_plugins.css`/`settings_usage.css` to `12px`; full ship gate passed (702 passed, 1 skipped; desktop 75 passed; mobile 57 passed).
- 2027-01-01 `feat(settings): add plugin installer, usage stats, and node controls` (`515147e`) — 13 files: Python plugin installer, usage/cost breakdown, plugin/usage UI tabs, node test/duplicate controls, and `tests/test_settings_upgrade.py`.
- 2026-12-31 `fix(workspace): unify shell, local editor, scaled desktop viewport, Windows ConPTY UTF-8, and single-row compact UI` — 34 files: unified Workspace Shell, local no-CDN editor with line gutter + selection-to-chat, scaled `1280×800` desktop preview, native Windows ConPTY + incremental UTF-8 terminal, single-row adaptive toolbars (`compact_single_row.css`, `compact_bars.js`) with `268px` Chat squeeze; headless Chrome `1280×800` bounding-box audit passed (0 console errors); full ship gate passed (697 passed, 1 skipped).
- 2026-12-31 `chore(release): bump version to 0.7.1` — all eight manifests aligned; full ship gate passed (672 passed, 1 skipped).
- 2026-12-31 `fix(editor): add local no-CDN syntax highlight and harden max-steps boot` (`a03f4ab`) — local highlighter, boot hardening, `test_editor_highlight.py`; full ship gate green (672 passed).
- 2026-12-30 `chore(config): add textual dependency and align env example` (`3834129`) — committed pending config changes.
- 2026-12-30 `feat(agent): raise step ceiling and add stuck-run guards` (`17fc4fc`) — default max steps 100 / cap 500, error-streak and repeated-call guards, UI migration, 8 new tests.
- 2026-12-29 `chore(release): bump version to 0.7.0` (`7845911`) — synced 8 manifests to `0.7.0`.
- 2026-12-29 `feat(workspace): add IDE split pane, terminal profile picker, selection-to-chat, and responsive toolbar fixes` (`08489e0`) — 23 files, all `< 600` lines.
