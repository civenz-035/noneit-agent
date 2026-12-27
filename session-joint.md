# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 09:08 · commit `c0c4431` (master)
> **Dirty files:** 0 · **Last commit:** chore: untrack local editor settings and add verify-ship command
> **Tests:** 514 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` is the single release branch; downstream `personal-agent` branding, files, CLI aliases and old clones are removed.

- **Branding** — `NoneIT Agent` / `noneit-agent` across `par/`, `desktop/`, `mobile/`, `web/`, `whatsapp-gateway/` and docs; legacy `PA_URL`/`PA_TOKEN` aliases removed.
- **Repo hygiene** — `.vscode/` ignored and untracked (local settings kept); `.env`, `PRIVATE_OPS.md`, `*.node.env` and `docs/` untracked.
- **Verify-ship** — `.opencode/commands/verify-ship.md` added; `scripts/handoff.py --check` keeps the facts block honest.
- **Module budget** — all code/style modules under 600 lines except documented `web/js/locales/en.js` (642).

## Verification

- `node scripts/run_py.js -m pytest -q` — 514 passed, 1 skipped.
- `npm run build` + `node --check` on changed JS — pass.
- `npm --prefix desktop run check && npm --prefix desktop test` — pass (21 source files; 75 tests).
- `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` — pass (5 suites, 51 tests).
- Browser at 1280x800 and 390x844 — 0 console/network errors; outer page fixed, `#chat` scrolls; NoneIT branding present, no legacy `Personal Agent`.

## Next Steps

- Deploy to production with `./deploy/deploy_lightsail.sh` and confirm `/api/health`.
- Optional: real SSH manual-node connectivity stays unverified (tests use RFC 5737 documentation IPs).

## Issues / Limits

- WhatsApp gateway TypeScript build not run locally (`whatsapp-gateway/node_modules` absent); source changes are string/comment rebrands only.
- Local `.vscode/settings.json` edits stay on disk (ignored and untracked) and are also saved in `stash@{0}` (`pre-verify-ship-local`).

## Changelog

- 2026-12-27 chore: remove downstream personal-agent references, unify NoneIT branding, untrack `.vscode/` and add `/verify-ship` command (pytest 514 passed, desktop 75 passed, mobile 51 passed)
- 2026-12-27 fix(web): first-run setup is a non-blocking banner on the welcome screen (`web/js/providers_setup_notice.js`)
- 2026-12-27 feat(web): collapsible/resizable right-hand file tree (`web/js/files_layout.js`, localStorage `noneit.fileTree.*`); Windows OpenSSH terminal opens a real shell channel
- 2026-12-26 chore(git): seal `.gitignore`, untrack `docs/clean-up/`, guard preview frame URLs, add `name` to session manager input
- 2026-12-26 refactor(desktop): split main process, chrome and start page under 600 lines; add `scripts/run_py.js`
- 2026-12-26 fix(workspace): reject loopback hosts in `ManualNodeStore` (`9e8e7c7`)
