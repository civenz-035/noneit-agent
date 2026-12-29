# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-29 16:47 · commit `7845911` (master)
> **Dirty files:** 3 · **Last commit:** chore(release): bump version to 0.7.0
> **Tests:** 658 passed, 2 failed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

**Release `v0.7.0` ready to ship** — Workspace IDE Powerpack (`08489e0`) + version bump (`7845911`):

- **UI Review Tab Removal** — removed redundant tab; Inspect & Comment remains in Preview/Browser.
- **Monaco Selection Attach** (`web/js/editor_selection_context.js`, `composer_snippets.js`) — right-click/Alt+L attach `<file>:<lines>` snippet chips to chat.
- **Terminal Profile Picker + Clean CWD** (`app/workspace/terminal_profiles.py`) — `/api/agent/workspace/terminal/profiles` with Windows/POSIX shells and WebSocket `?profile=<id>`.
- **Workspace Split Pane** (`web/js/workspace_split.js`, `workspace_split.css`) — toggle, orientation, draggable divider (25–75%), `localStorage` persistence, auto-collapse `<=768px`.
- **Responsive CSS Fixes (verified across Desktop/Tablet/Mobile):**
  - Desktop (`1440×900`): `.terminal-toolbar` wraps cleanly at 377px workspace width (no clipping of `Clear`/`Restart`).
  - Tablet (`768×1024`): `#terminal-close` inline inside `.terminal-actions` (8px gap from `Restart`).
  - Mobile (`390×844`): `.topbar` wraps cleanly to 2 rows (`TH`/`EN`/`Settings` reachable); `.composer-bar` wraps cleanly (`#worker-picker` no longer overlaps voice buttons).

## Do First

1. Deploy `v0.7.0` to production via `./deploy/deploy_lightsail.sh` if not yet deployed and verify `/api/health`.
2. Decide whether to remove unreferenced `web/js/review.js` and `web/css/review.css` in a follow-up cleanup PR.
3. Keep unrelated local `.env.example` modifications out of commits unless intended.

## Issues / Limits

- Local `.env.example` has an unstaged personal edit and was intentionally excluded from `v0.7.0` commits.
- Desktop/Tablet/Mobile browser QA passed with `0` console errors and `0` failed requests; only non-blocking iframe sandbox warnings remain.

## Changelog

- 2026-12-29 `chore(release): bump version to 0.7.0` (`7845911`) — synced 8 manifests to `0.7.0`.
- 2026-12-29 `feat(workspace): add IDE split pane, terminal profile picker, selection-to-chat, and responsive toolbar fixes` (`08489e0`) — 23 files, all `< 600` lines.
