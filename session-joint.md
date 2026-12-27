# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 20:11 · commit `01d9961` (master)
> **Dirty files:** 2 · **Last commit:** chore(release): bump v0.6.0 and android versionCode 600
> **Tests:** 531 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` is the single release branch; v0.6.0 adds Windows SSH node probing, shared SSE routes, and realtime session sync.

- **Release v0.6.0** — Windows-safe shell commands, shared SSE events (`/api/shared/events/:sid`), approvals API, mobile live session list, `/connect` route groundwork.
- **Version Parity** — all manifests synced to `0.6.0` (`package.json`, `desktop/package.json`, `mobile/package.json`, `pyproject.toml`, `par/__init__.py`, `tools/ui-comments/package.json`).
- **Module Size** — all code/style modules under 600 lines; `tests/test_shared_sessions.py` (584), `web/js/app.js` (583) within budget.
- **Hygiene** — `.vscode/`, `.env*`, `PRIVATE_OPS.md`, `*.node.env` (except `!*.node.env.example`), `docs/` untracked.

## Verification

- `node scripts/run_py.js -m pytest -q` — 531 passed, 1 skipped.
- `npm run build` — version sync OK, Python compile OK, desktop check 21 source files.
- Desktop tests — 75 passed, 0 failed.
- Mobile tests — TypeScript check pass, Jest 55 passed (5 suites).
- Local browser UI — health `/api/health` 200 OK (version 0.6.0, git_sha 01d9961), chat/composer loaded, 100dvh invariant passed, 0 console errors.

## Do First

1. Deploy v0.6.0 with `./deploy/deploy_lightsail.sh`; verify remote HEAD at `01d9961`, `noneit-agent` active, `/api/health` 200.
2. Test shared SSE routes on live server (session events, realtime sync).
3. Confirm mobile live session list updates correctly after `/api/shared/sessions` changes.

## Issues / Limits

- `scripts/deploy.ps1` and `scripts/deploy.sh` are untracked (local scripts, not for repo).
- Remote branch `clean/backend-and-web` exists but not merged — review before next release.

## Backlog

- Android build pipeline (versionCode 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.

## Changelog

- 2026-12-27 verify-ship v0.6.0: Windows SSH probing, shared SSE routes, approvals API, mobile session list, pytest 531 passed, desktop 75, mobile 55 (`01d9961`, `b350184`, `386580b`)
- 2026-12-27 fix(workspace): Windows SSH node probing and Windows-safe shell commands; shared SSE routes (`b350184`)
- 2026-12-27 fix: shared realtime events, approvals API, mobile live session list, /connect route (`386580b`)
- 2026-12-27 chore(release): bump v0.6.0 and android versionCode 600 (`f22511d`)
