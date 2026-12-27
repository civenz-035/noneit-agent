# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 00:09 · commit `c272c2e` (clean/backend-and-web)
> **Dirty files:** 0 · **Last commit:** fix(web): show non-blocking provider setup notice instead of auto-opening settings
> **Tests:** 515 passed
<!-- HANDOFF:FACTS:END -->

## Current Status

Branch `clean/backend-and-web` is 10+ commits ahead of `master` and ready to merge.

- **Git hygiene** — `.gitignore` sealed: one `docs/` rule (replacing the old 5-line `docs/*` / `!` block), plus `node_modules/`, `desktop/dist/`, `desktop/out/`, `desktop/NoneIT-*/`, `mobile/.expo/`, `mobile/dist/`, `mobile/web-build/`, `mobile/.tmp-*`, `/PRIVATE_OPS.md`, `*.node.env`, `!*.node.env.example`, `checker_tests/`. `docs/clean-up/` is untracked from Git (`git rm -r --cached`, files kept on disk); `session-joint.md` stays tracked.
- **Backend** — `app/core/process_bridge.py` is canonical (moved in `8b6328e`); `app/tools/process_bridge.py` is an 8-line re-export shim, `app/workspace` imports cleanly. `ManualNodeStore.upsert` and `update` both use `_validate_host` (`app/workspace/manual_nodes.py`), rejecting empty and loopback hosts (`localhost`, `127.0.0.1`, `::1`, `0.0.0.0`); `tests/test_manual_ssh_nodes.py` uses RFC 5737 addresses and covers update/upsert rejection (31 tests).
- **Web UI guards** — `web/js/preview_app.js` blocks `#preview-app-frame` from loading empty, non-http(s), or same-origin `/ui/` URLs (`isBlockedFrameUrl` in `showApp` and `reload`). `web/js/sessions.js` gives `.session-manager-input` both `name="session-manager-title"` and `aria-label`.
- **Desktop split (Session B)** — `desktop/src/main.js` 838→376 lines (`main-connection.js`, `main-windows.js`, `main-menu.js`); `desktop/src/chrome/desktop-chrome.js` 716→546 (`connection-dialog.js`, `chrome-actions.js`); `desktop/src/shell/start.html` 737→140 with styles in `start.css` (162) and `start-panels.css` (440) and CSP `style-src 'self' file:`. Largest file left: `desktop/src/chrome/desktop-chrome.css` at 596 lines (under the 600 cap).
- **Scripts** — `scripts/run_py.js` is the cross-platform Python runner (PAR_PYTHON → `.venv` → `py -3`/`python3`/`python`); root `npm run build` and `npm run bench` use it. `AGENTS.md` refreshed.

## Verification

- `python -m pytest -q` — 509 passed (baseline before this pass).
- `npm run build`, `npm test`, `python scripts/handoff.py --check` — run on the final code of this pass.

## Next Steps

- Merge `clean/backend-and-web` into `master`, then deploy with `./deploy/deploy_lightsail.sh`.
- Not verified: real SSH connectivity to a manual node (tests use RFC 5737 documentation IPs by design).
- Optional: browser check of the preview frame guard and session manager rename input at 390 / 1280 px.

## Changelog

- 2026-12-27 fix(web): first-run setup is a non-blocking banner on the welcome screen (`web/js/providers_setup_notice.js`) instead of auto-opening the Settings modal; browser check now 0 overlaps at 390/768/1440 (pytest 515 passed)
- 2026-12-27 feat(web): collapsible/resizable right-hand file tree (`web/js/files_layout.js`, `web/css/files_layout.css`, localStorage `noneit.fileTree.*`), Windows OpenSSH terminal opens a real shell channel with a `cd "C:/..."` line instead of a quoted command (`app/workspace/ssh_pty.py`), untracked `PRIVATE_OPS.md` + `termux.node.env` (`68cb563`; pytest 515 passed)
- 2026-12-26 chore(git): seal `.gitignore`, untrack `docs/clean-up/`, guard preview frame URLs, add `name` to session manager input, compact `session-joint.md` (pytest 509 passed)
- 2026-12-26 fix(workspace): share host validation between node upsert and update (`641e3c1`; pytest 509 passed)
- 2026-12-26 refactor(desktop): split main process, desktop chrome and start page under 600 lines; add `scripts/run_py.js`; refresh `AGENTS.md` (`f64cc45`, `a561edd`, `5e1e4bd`)
- 2026-12-26 fix(workspace): reject loopback hosts in `ManualNodeStore` (`9e8e7c7`); clean git index (`ab866e8`)
