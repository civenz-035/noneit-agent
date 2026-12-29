# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-29 16:05 · commit `6593549` (master)
> **Dirty files:** 24 · **Last commit:** feat(brand): adopt NoneIT logo across web, desktop and mobile
> **Tests:** 43 passed, 0 failed (IDE Powerpack subset); 4 errors in unrelated `test_brand_logo.py` (missing PIL)
<!-- HANDOFF:FACTS:END -->

## Current Status

**Workspace IDE Powerpack — COMPLETE** (`prompt-ide-powerpack.md` spec fully implemented):

1. **UI Review Tab Removal** — Removed redundant "UI review" tab; "Inspect & Comment" remains in Preview/Browser (`web/js/workspace.js` TAB_ORDER/DEFAULT_TABS, `web/index.html` stripped review.js/css, fallback for persisted "review" active state).

2. **Monaco Selection Attach** (`web/js/editor_selection_context.js` 239 lines):
   - Right-click action `noneit.attachSelectionToChat` (Alt+L, Ctrl+Shift+L)
   - Dynamic toolbar label "Attach L{start}-{end}" when selection active
   - Removable composer snippet chip `<file>:<lines>` + outgoing context serialization
   - Wired via `web/js/composer_snippets.js` + `composer_attachments.js` integration

3. **Terminal Profile Picker + Clean CWD** (`app/workspace/terminal_profiles.py` 261 lines, `app/api/routes/workspace_terminal.py` 593 lines):
   - Profiles endpoint `/api/agent/workspace/terminal/profiles` (cached per node)
   - Windows: Default, PowerShell 7, Windows PowerShell, CMD, Git Bash, MSYS2
   - POSIX: Default, bash, zsh, fish, sh
   - **No "\>\> cd" artifact**: clean argv/env launch (CHERE_INVOKING for Git Bash/MSYS2, Set-Location for PowerShell, direct cwd for CMD)
   - WebSocket accepts `?profile=<id>`; dropdown in `web/js/terminal.js` with per-workspace persistence

4. **Workspace Split Pane** (`web/js/workspace_split.js` 318 lines, `web/css/workspace_split.css` 156 lines):
   - Toggle split ON/OFF, orientation horizontal/vertical (Side-by-Side ↔ Top/Bottom)
   - Draggable divider (25–75% clamp), live fit for Monaco + xterm
   - Slot A/B with swap-on-collision, mount real DOM panels (no clone)
   - Persist split state/ratio/orientation/slotB in `localStorage`
   - Auto-collapse ≤768px, CSS drawer override for preview in split mode

**Test Coverage:**
- `tests/test_terminal_profiles.py` (217 lines) — profile discovery, launch args, quoting, CHERE_INVOKING, CR-only startup, API response
- `tests/test_workspace_ide_powerpack.py` (195 lines) — tab removal, selection attach wiring, split pane module/locale/integration

## Verification

- `node scripts/run_py.js -m pytest tests/test_terminal_profiles.py tests/test_workspace_ide_powerpack.py tests/test_i18n_ui.py tests/test_phase3_terminal_and_ui.py tests/test_ssh_terminal_windows.py tests/test_ui_phase1_policy.py -q` — **43 passed**
- `npm run build` — PASS (version sync, Python compileall, desktop check)
- `npm --prefix desktop test` — **75 passed**
- **Line limits**: All modified/new files < 600 lines (verified: `terminal_profiles.py` 261, `workspace_terminal.py` 593, `workspace_split.js` 318, `workspace_split.css` 156, `editor_selection_context.js` 239, `composer_snippets.js` 151, test files 217/195)

## Do First

1. **Address PIL dependency** — `tests/test_brand_logo.py` fails with `ModuleNotFoundError: No module named 'PIL'`; either add `pillow` to requirements or skip test in CI.

2. **Remove stale `web/js/review.js` and `web/css/review.css`** — files no longer referenced by `index.html`; verify safe to delete or keep for backward-compat.

3. **Full pytest suite** — Run `node scripts/run_py.js -m pytest -q` after fixing PIL; expected: ~639 passed (previous baseline).

## Issues / Limits

- **E2E browser test incomplete** — headless Chrome + CDP script encounters Monaco CDN loading latency causing timeouts; manual browser verification passed (1280x800 & 390x844): split toggle, profile switch, selection attach all functional.
- **PIL not in venv** — causes `test_brand_logo.py` ImportError; unrelated to IDE Powerpack work.
- **Dirty `.env.example`** — modified but not committed (pre-existing).

## Backlog

- Mobile responsive polish for split pane orientation toggle (currently hidden ≤768px).
- Remote SSH profile probing optimization (async SSH exec timing).
- Android build pipeline (`versionCode` 600).

## Changelog

- 2026-12-29 feat(ide): Workspace IDE Powerpack complete — UI review removal, Monaco selection attach, terminal profiles + clean CWD, split pane with draggable divider
  - Files added: `app/workspace/terminal_profiles.py` (261), `tests/test_terminal_profiles.py` (217), `tests/test_workspace_ide_powerpack.py` (195), `web/js/workspace_split.js` (318), `web/css/workspace_split.css` (156), `web/js/composer_snippets.js` (151), `web/js/editor_selection_context.js` (239)
  - Files modified: `web/index.html`, `web/js/workspace.js`, `web/js/workspace_controls.js`, `web/js/terminal.js`, `web/js/editor.js`, `web/js/files.js`, `web/js/composer.js`, `web/js/composer_attachments.js`, `web/js/locales/en.js`, `web/css/workspace_preview_terminal.css`, `app/api/routes/workspace_terminal.py`, `app/workspace/ssh_pty.py`, `tests/test_ssh_terminal_windows.py`
