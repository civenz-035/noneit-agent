# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2027-01-02 ·21:56 commit `<latest_sha>` (master, `0.8.1` → `0.9.0-dev` M1 complete)
> **Dirty files:** 0 · **Last commit:** feat(ui): add Tasks tab, line-numbered output viewer, and highlight-to-comment (M1B/M1C)
> **Tests:** 791 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

**`v0.9.0` Roadmap — Milestone 1 (P0) Complete on `master`** (on top of `0.8.1` baseline):

- **Milestone 1 (Task Output Viewer + Highlight-to-Comment) — DONE & QA PASSED:**
  - **M1A (Backend):** Added thread-safe ring-buffer `app/core/task_output_store.py` (50 tasks/session, 200KB UTF-8-safe cap), REST endpoints in `app/api/routes/agent_tasks.py` (`GET /api/agent/sessions/{sid}/tasks`, `GET /api/agent/tasks/{tid}`), lightweight `task_output_update` SSE hook in `app/core/shared_turn.py`, and 23 unit/API tests (`tests/test_task_output_store.py`).
  - **M1B/M1C (Frontend + Live Browser QA):** Added `Tasks` tab (`web/js/task_output_ui.js`, `web/css/task_output_ui.css`) with line-numbered output viewer, task sidebar, copy button, and text-selection `Quote` / `Comment` popover wired to Chat & Mid-Run Steer. Live headless Chrome CDP QA passed across `1280×800`, `268px` squeeze, and `390×844` (0 console errors, `>= 12px` font floor, `>= 6.11:1` dark/light contrast, TH/EN live toggle).
- **Baseline `0.8.1` features intact:** Unified Workspace Shell, local no-CDN editor, scaled desktop preview, Windows ConPTY UTF-8 terminal, single-row adaptive toolbars, Settings (Plugins, Usage/Cost, Skills & Commands with auto-import & live `/` sync).
- Verification: `pytest` **791 passed / 1 skipped**; `git_ship_gate.py --fast` passed.
- Deployment target details live in local gitignored `PRIVATE_OPS.md`; deploy runs via `/verify-ship --deploy`.

## Do First

1. **Next Milestone:** Start **Milestone 2 (M2 — Visual Element Commenting on Preview)** per `Roadmap-noneit-0.9.0.md` (`tools/ui-comments/` + `web/js/preview_comments.js/.css`).
2. *(Optional housekeeping)* Confirm production `/api/health` `git_sha` matches pushed `master` when ready to deploy, and review/clean two old local `pre-verify-ship-local` stashes.

## Issues / Limits

- `PRIVATE_OPS.md` is local-only (gitignored); fresh clones must recreate it before `--deploy`.
- **Line-ceiling watchlist (`< 600` lines):**
  - **FROZEN:** `app/core/agent.py` (598 lines) and `web/js/app.js` (594 lines) — DO NOT add lines; extract companion modules + minimal hooks only.
  - **Watch:** `web/js/workspace.js` (541 lines), `app/core/shared_turn.py` (540 lines), `web/css/task_output_ui.css` (522 lines).
- All changed files remain strictly `< 600` lines except the `web/js/locales/en.js` allowlist.

## Changelog

- 2027-01-02 `feat(ui): add Tasks tab, line-numbered output viewer, and highlight-to-comment (M1B/M1C)` — added `web/js/task_output_ui.js` (461 lines), `web/css/task_output_ui.css` (522 lines), wired `Tasks` tab in `workspace.js`/`sessions.js`/`stream_turn.js`/`en.js`/`index.html`; live headless Chrome CDP Visual & E2E QA caught & fixed 9 layout/selection/contrast issues (0 console errors, `>= 12px` floor, zero overflow across `1280×800`, `268px`, `390×844`).
- 2027-01-02 `feat(agent): add TaskOutputStore, tasks API, and task_output_update SSE hook (M1A)` — added `app/core/task_output_store.py`, `app/api/routes/agent_tasks.py`, SSE hook in `shared_turn.py`, and 23 tests (`791 passed, 1 skipped`).
- 2027-01-02 `chore(release): bump version to 0.8.1 and verify Skills & Commands UI` (`bfcf6e9`) — aligned all 8 manifests to `0.8.1`; live headless Chrome CDP Visual QA on `Settings -> Skills & Commands`.
