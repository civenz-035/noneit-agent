# Plan: Web UI upgrade — IDE-like workspace + layout + agent features

## Goal
Upgrade the PAR web UI to feel like the ML AI Code layout the user screenshotted:
a centered top tab bar (Chat / Files), a right-hand Files panel with search, a file
tree and a viewer, and a "+" composer menu that can open a folder or file as the
agent workspace like an IDE. Plus small standard agent features (stop run, copy).

## Scope
- In: workspace open-folder/file flow (backend + UI), Files panel + layout frame,
  stop-run button, copy buttons, tests for new endpoints.
- Out: file editing/saving from the UI panel, uploads from the browser, multi-root
  workspaces, bundler/CDN (UI stays plain static JS).

## Architecture
- Backend: extend `app/api/routes/workspace.py` (thin routes) with
  `GET /api/agent/workspace/tree` (traversal-safe listing under root),
  `GET /api/agent/workspace/browse` (ADMIN, arbitrary-dir listing for the picker),
  `GET|POST /api/agent/workspace/root` (ADMIN sets runtime override via
  `app/settings_store.set_override("WORKSPACE_ROOT", ...)`).
  `WORKSPACE_ROOT` becomes runtime-settable (`restart=False`) so the next agent
  run picks up the new folder; per-run tool registries already read
  `get_settings().workspace_root` at build time.
- UI: new `web/js/files.js` (classic script, `window.PARFiles`), additions to
  `web/index.html` (view tabs, files drawer, workspace picker modal, "+" menu
  items, stop/copy buttons), styles in `web/css/app.css`. No build step, no CDN.

## Risks / assumptions
- The browser cannot hand the server an absolute path from a native folder
  picker, so "open folder" uses a server-side browse modal (type a path or
  click through directories). Assumed acceptable for a local single-user agent.
- Changing WORKSPACE_ROOT at runtime widens the file/shell tool sandbox to that
  folder; gated to ADMIN and consistent with the app's trust model (local agent
  with HITL approvals for writes/commands).

## Phase 1: Open folder/file as workspace (IDE-like)
- [x] Backend endpoints: tree / browse / get-set workspace root
- [x] WORKSPACE_ROOT runtime override (settings_store restart=False)
- [x] Picker modal: browse server dirs, choose folder or file
- [x] "+" menu: "เปิดโฟลเดอร์ทำงาน…" and "เปิดไฟล์…" entries
- [x] Tests for the new endpoints
- Acceptance: user opens a different folder from the UI, the Files panel shows
  its tree, and the next agent run reads files from that folder.

## Phase 2: Layout frame like ML AI Code
- [x] Centered top tab bar (แชท / ไฟล์) like the screenshot
- [x] Right Files panel: search box, lazy file tree, file viewer (Rendered/Raw
  for .md), current-root header
- Acceptance: panel opens/closes from the tab bar at 1280px and 390px widths
  with no overflow or clipped text.

## Phase 3: Standard agent features
- [x] Stop button while a run is active (calls existing /agent/runs/{id}/cancel)
- [x] Copy button on agent messages and on code blocks
- Acceptance: stop ends the stream and the UI returns to ready; copy puts the
  message/code on the clipboard.
