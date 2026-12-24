# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-25 06:40 · commit `d225554` (master)
> **Dirty files:** 1 · **Last commit:** fix(preview): scope preview to session workspace with explicit project selector
> **Tests:** 472 passed
<!-- HANDOFF:FACTS:END -->

## Current Status

- **Preview session-scoped + explicit project selector COMMITTED** (`d225554`): Preview endpoints resolve the session workspace, `app/workspace/preview_projects.py` lists/classifies projects, `app/api/routes/workspace_preview_projects.py` exposes `/api/agent/workspace/preview/projects` + `/select` and stores selection in `data/preview_projects.json`; `app/api/routes/workspace_preview.py` serves HMAC-tokenized session static previews; `app/api/routes/workspace_preview_fix.py` `select_subdir` no longer mutates global `WORKSPACE_ROOT`; selector UI lives in `web/js/preview_projects.js` + `web/css/preview_projects.css` wired through `web/index.html` and `web/js/preview_app.js`. Verified: upstream pytest **472 passed**; real Chrome `/ui/` switched project to `frontend` with path/status updated. Also removed stale global `WORKSPACE_ROOT` from runtime `noneit-agent/data/settings.json` (gitignored).
- **Compact NoneIT UI polish COMMITTED** (`243c568`): shrunk sidebar to `232px` (pill `+ แชทใหม่` `34px`, pill search `32px`, hid duplicate top `.sidebar-version`), converted `.topbar` to single-row flex `46px` with `container-name: topbar` on `.main` so narrow panes wrap cleanly, scaled welcome/hero (`h2` `26px`, `welcome-mark` `34px`, compact suggestion cards), and removed `.composer-wrap` outer frame (`border-top: 0; background: transparent;`).
- **Verification (2026-12-24)**: upstream pytest **467 passed in 35.10s** on `243c568`; browser `/ui/` at `8139` (`?v=8`) — 0 console errors from NoneIT UI (only known preview-iframe `404 /api/fusion/config`); `.topbar` `46px` single row with 0 overflow, `.composer-wrap` transparent with `0px` top border, `.sidebar-version` hidden, scroll invariants pass (`100dvh`, only `#chat` scrolls).
- **NoneIT theme & brand refresh COMMITTED** (`a627564`): added `web/css/noneit_theme.css` (326 lines) and `web/css/noneit_surfaces.css` (407 lines), updated `web/index.html` with SVG hex/check brand mark, `NoneIT` brand name / `v0.1` badge, and topbar `#topbar-lang-select` (TH/EN) pill, and synced both language selectors in `web/js/i18n.js`.
- **Verification (2026-12-24)**: upstream pytest **467 passed in 30.68s** on `a627564`; browser `/ui/` at `8139` — 0 console/network errors from NoneIT UI (only known preview-iframe `404 /api/fusion/config`); `noneit_theme.css?v=3`, `noneit_surfaces.css?v=3`, `i18n.js?v=2` returned 200; scroll invariants pass (`100dvh`, only `#chat` scrolls); `#topbar-lang-select` and `#lang-select` verified synced TH ↔ EN.
- **UI Phases 1–3 COMMITTED** (`fa4de26`, `8b6328e`): Settings tabs wrap on ≤640px (9 tabs visible, no clipping), global 12px type floor across `web/css/*`, `--faint` raised to `#8f8f8f`, sr-only `h1` in `<main>`, `#prompt` `aria-expanded` removed, workspace resizer `aria-valuemin/max/now` inside pane landmark, workspace tabs `role="group"` + `aria-pressed`, settings background `inert` + `aria-hidden` while open, `/api/agent/models` wraps provider construction in try for 200 fallback, ≥28px tap targets (36px mobile tabs), closed drawers `visibility:hidden`, global `:focus-visible` accent ring, and Scheduler/Traces/Channels close Settings via `#settings-close` to clear `body.modal-open` and `inert`. Tests: `tests/test_models_fallback.py`, `tests/test_ui_phase1_policy.py`, `tests/test_files_explorer_nav.py`.
- **Verification (2026-12-24)**: upstream pytest **467 passed** on `8b6328e`; browser `/ui/` at `8137` — 0 JS/runtime errors (only known preview-iframe `404 /api/fusion/config`); scroll invariants pass (`100dvh`, only `#chat` scrolls); Settings `modal-open` + 40 `inert` background nodes, 9 tabs wrap cleanly at `390x844`, opening Scheduler clears `modal-open`/`inert` (`remainingInertCount: 0`); closed drawers `visibility: hidden`; workspace resizer ARIA + `#files-up` navigation verified.
- **Tool-call reliability fix COMMITTED** (`3c95878`): trailing-tool-JSON recovery, `data:` SSE parsing, `max_steps` default 10, memory recall guidance, and UI ReferenceError fixes.
- **Verification (2026-12-24)**: upstream pytest **455 passed** after fast-forward to `808aaa5`; browser `/ui/` at `8137` — 0 unexpected console errors (only the known preview-iframe `404 /api/fusion/config`), Files tree-row click opens the editor via `window.PARFiles._openFile`, page never scrolls / only `#chat` scrolls.
- **Mobile/tablet Files editor fix** (`web/js/files_ops.js`, `web/js/files.js`): tree-row tap no longer throws `openFile is not defined` / `noticeTimer is not defined`; at ≤899px or coarse pointer, markdown opens in raw editor mode. Verified with Playwright at 390/820/1280 px, no page errors.
- **Standalone `ui-comments` tool** (`tools/ui-comments/`, zero-dep Node): extracted the element-comment inspector (hover highlight, click-comment popover, Attach to chat) as an embeddable `widget.js`, plus a localhost bridge (`serve`), MCP stdio server (`mcp`: `ui_comments_list`/`ui_comments_wait`/`ui_comments_clear`) and CLI (`list`/`wait`/`clear`/`print`/`snippet`/`install-config`). Tested: 11 node tests pass, browser E2E on a demo page posted comment #1 through the bridge and CLI/MCP read it back. Run `node --test tools/ui-comments/tests/*.test.mjs`.

## Do First

1. **Run a live provider mission** to confirm truncated `deepseek.v3.1` tool arguments recover correctly across `write_file`, `edit_file`, `save_memory`, `search_text`, `list_dir`, and `delegate_parallel`.
2. **Verify authenticated browser login** with `PAR_API_TOKEN` set, including pre-login UI behavior and login flow.
3. **Re-run the live UI field trial** after the provider/SSE fixes and confirm `Working…` completion plus file attachment menu behavior.

## Issues / Limits

- `budget_guard` is recreated fresh on resume (intentional design).
- Preview supports local workspaces only (SSH-bound sessions return HTTP 400). Static preview URLs use an in-process HMAC key, so restarting the app invalidates previously opened token URLs until rediscover runs.
- When no explicit selection exists, a single detected app subfolder is auto-selected as the preview project; explicit choices persist per resolved workspace root in `data/preview_projects.json`.
- Runtime cleanup of `noneit-agent/data/settings.json` is untracked/gitignored.
- `deepseek.v3.1` may still omit JSON delimiters in some streaming payloads; recovery is deliberately limited to a trailing 1-3 delimiter truncation.

## Backlog

- Re-run 4-mission live trial after verifying provider/SSE recovery.
- Add deeper coverage for provider SSE payloads that do not include `data: ` with a space.
- Deploy to target host via `./deploy/deploy_lightsail.sh`.

## Changelog

- 2026-12-25 fix(preview): session-scoped Preview + explicit project selector `d225554`; upstream 472 passed, Chrome UI project switch verified
- 2026-12-24 docs: session summary — verified `243c568` (467 passed + browser `/ui/` `?v=8` compact polish)
- `243c568` polish(ui): compact NoneIT layout, single-row topbar, and borderless composer-wrap
- 2026-12-24 docs: session summary — verified `a627564` (467 passed + browser `/ui/` NoneIT theme & language pill)
- `a627564` feat(ui): NoneIT theme, surfaces, brand mark, and topbar language pill
- 2026-12-24 docs: session summary — verified `8b6328e` (467 passed + browser `/ui/` Phases 1–3)
- 2026-12-24 polish(ui): Phase 3 — global `:focus-visible` accent ring (`app.css`), sidebar focus rings switched from `--border-strong` (2:1) to `--accent` (`sidebar.css`), hover feedback on workspace tab buttons (`workspace.css`), Scheduler form labels/inputs no longer inherit Approvals `.field` centering (`app_panels.css`), styled dashed empty state for drawers (`app_tools_drawers.css`), and Scheduler/Traces/Channels no longer hide Settings modal directly — they click `#settings-close` so `body.modal-open` and background `inert` are cleared (`scheduler.js`, `traces.js`, `channels.js`). Verified: pytest 467 passed; browser check across 390/768/1440 passed all steps, 0 errors, 0 overflow, 0 covered controls; remaining overlap flags on phone/tablet are the welcome-card heuristic.
- 2026-12-24 fix(ui): Phase 2 tap-target pass — all interactive icon buttons/tab close/session pill/segments raised to ≥28px (36px on mobile view tabs) in `app.css`, `sidebar.css`, `workspace.css`, `workspace_picker.css`, `app_files_nav.css`, `app_tools_drawers.css`, `workspace_files.css`, `app_preview_theme.css`; scan at 390/768/1440 across chat, files, preview, settings tabs, scheduler, traces: 0 overflow, 0 clipped text, 0 tiny taps, 0 console errors. Closed drawers now `visibility:hidden` (`app_tools_drawers.css`) so off-screen drawer text/focusables are not exposed. Known: settings modal auto-opens on a fresh env with no model provider (`needs_setup`) — intended.
- 2026-12-23 fix(ui): Files explorer — back (`#files-up`) button collapses the deepest expanded folder to return to its parent; desktop (≥900px) file column now row-reversed to the right edge (`workspace_files.css`); tree rows use `width: max-content` with horizontal scroll instead of truncating long names
- 2026-12-24 fix(ui): Phase 1 accessibility & type pass — settings tabs wrap on mobile, 12px type floor, faint contrast, aria fixes
- 2026-12-24 docs: session summary — re-verified 455 passed + browser `/ui/` Files flow (this commit)
- 2026-12-23 fix(ui): workspace Files row click works on mobile/tablet (`window.PARFiles._openFile`, declared `noticeTimer`) and text/markdown files open straight in the editor on touch/narrow screens
- 2026-12-23 feat: standalone `tools/ui-comments/` point-and-comment UI inspector for any agent (MCP + CLI + embeddable widget)
- `3c95878` fix: recover truncated tool JSON and increase step default
- `eceaf9f` feat(agent): unify approval-resume wiring and gate pre-login UI fetches
- `d13647d` docs: Phase 2 complete - AgentLoop wiring, pre-login 401 fix 2026-12-22
- `c5f67d3` feat(security): guard repo-root AGENTS.md and align handoff filename
- `395520e` fix(ui): update modified timestamp label key in workspace picker

## Notes

- If the facts block is stale, regenerate it with `python scripts/handoff.py --write --tests` from the repository root.
- Keep `HANDOFF:FACTS` markers on their own lines; the script replaces only the block between them.
