# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 09:25 · commit `04fbf34` (master)
> **Dirty files:** 0 · **Last commit:** fix(deploy): stop loading .env.secret directly into systemd
> **Tests:** 514 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` is the single release branch; production runs the rebranded `noneit-agent` stack with legacy services removed.

- **Branding** — `NoneIT Agent` / `noneit-agent` across `par/`, `desktop/`, `mobile/`, `web/`, `whatsapp-gateway/`, docs and runtime config; legacy `PA_URL`/`PA_TOKEN` aliases removed.
- **Repo hygiene** — `.vscode/` ignored and untracked (local settings kept); `.env`, `PRIVATE_OPS.md`, `*.node.env` and `docs/` untracked.
- **Verify-ship** — `.opencode/commands/verify-ship.md` added; `scripts/handoff.py --check` keeps the facts block honest.
- **Production** — legacy app stopped and moved to server backup; runtime data and WhatsApp auth migrated; both `noneit-agent` and `whatsapp-gateway` services active.
- **Secrets** — `.env.secret` merges into `.runtime.env`; systemd unit no longer loads it directly (0 secret assignment log lines).
- **Module budget** — all code/style modules under 600 lines except documented `web/js/locales/en.js` (642).

## Verification

- `node scripts/run_py.js -m pytest -q` — 514 passed, 1 skipped (production deploy run: 515 passed).
- `npm run build` + `node --check` on changed JS — pass.
- `npm --prefix desktop run check && npm --prefix desktop test` — pass (21 source files; 75 tests).
- `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` — pass (5 suites, 51 tests).
- Authenticated production UI at 1280x800 and 390x844 — 0 console/network errors; outer page fixed, `#chat` scrolls; NoneIT branding, no legacy branding.
- Production `/api/health` 200 (`noneit-agent` `0.1.0`) and gateway health connected.

## Next Steps

- Monitor `noneit-agent` and `whatsapp-gateway` services after release; use `./deploy/deploy_lightsail.sh` for future releases.
- Optional: real SSH manual-node connectivity stays unverified (tests use RFC 5737 documentation IPs).

## Issues / Limits

- Server backups retained outside the repo for rollback (legacy app, pre-migration data, pre-verify bundle).
- Local `.vscode/settings.json` edits stay on disk (ignored and untracked) and are also saved in `stash@{0}` (`pre-verify-ship-local`).

## Changelog

- 2026-12-27 fix(deploy): mark Linux scripts executable; render systemd unit paths from `APP_DIR`; migrate production data/auth, remove legacy units and verify live UI (`510838f`, `8443a3b`)
- 2026-12-27 fix(deploy): stop loading `.env.secret` directly into the systemd unit (`04fbf34`)
- 2026-12-27 chore: remove downstream personal-agent references, unify NoneIT branding, untrack `.vscode/` and add `/verify-ship` command (pytest 514 passed, desktop 75 passed, mobile 51 passed)
- 2026-12-27 fix(web): first-run setup is a non-blocking banner on the welcome screen (`web/js/providers_setup_notice.js`)
- 2026-12-27 feat(web): collapsible/resizable right-hand file tree (`web/js/files_layout.js`, localStorage `noneit.fileTree.*`); Windows OpenSSH terminal opens a real shell channel
- 2026-12-26 chore(git): seal `.gitignore`, untrack `docs/clean-up/`, guard preview frame URLs, add `name` to session manager input
- 2026-12-26 refactor(desktop): split main process, chrome and start page under 600 lines; add `scripts/run_py.js`
- 2026-12-26 fix(workspace): reject loopback hosts in `ManualNodeStore` (`9e8e7c7`)
