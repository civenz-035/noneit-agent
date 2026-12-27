# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 21:15 · commit `11ec7ca` (master)
> **Dirty files:** 3 · **Last commit:** docs(handoff): verify release and update session-joint 2026-12-27
> **Tests:** 531 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` is the single release branch (`v0.6.0`, synced with `origin/master`).

- **Release v0.6.0** — Windows SSH node probing, Windows-safe shell commands, shared SSE events (`/api/shared/events`), approvals API (`/api/agent/approvals`), mobile live session list, `/connect` → `/mobile/connect`.
- **Version Parity** — all 7 manifests synced to `0.6.0` (`VERSION`, `package.json`, `desktop/package.json`, `mobile/package.json`, `pyproject.toml`, `par/__init__.py`, `tools/ui-comments/package.json`).
- **Module Size** — all 22 modified code/style/test files under 600 lines (max: `tests/test_shared_sessions.py` 584, `web/js/app.js` 583).
- **Hygiene** — `.vscode/`, `.env*`, `/PRIVATE_OPS.md`, `*.node.env` (except `!*.node.env.example`), `docs/` ignored; privacy audit clean (templates only).

## Verification

- `node scripts/run_py.js -m pytest -q` — 531 passed, 1 skipped, 2 warnings.
- `npm run build` & `node --check` — version sync OK, compileall OK, 4 modified `web/js/` files OK.
- Desktop — 21 source files checked, 75 passed, 0 failed.
- Mobile — `tsc --noEmit` exit 0, Jest 55 passed (5 suites).
- Local browser UI — desktop + mobile (`390x844`), `100dvh` invariant OK, SSE `/api/shared/events` 200, `/api/agent/approvals` 200, live create/delete session sync OK, `/connect` → `/mobile/connect` 200, 0 app console/network errors.

## Do First

1. Deploy `v0.6.0` via `./deploy/deploy_lightsail.sh` and confirm service active, `/api/health` 200, live `/ui/` 0 console errors.
2. Check whether `POST /api/shared/sessions` should apply the submitted `title` field (`custom_title` returned empty during Gate 4).
3. Monitor shared SSE routes and mobile live session list on production.

## Issues / Limits

- `scripts/deploy.ps1` and `scripts/deploy.sh` are untracked local scripts.
- `POST /api/shared/sessions` with `{"title":"..."}` returned the generated `session_id` as `title` and empty `custom_title`.
- `origin/clean/backend-and-web` is already merged into `master` (`git branch -r --no-merged master` is empty).

## Backlog

- Android build pipeline (`versionCode` 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.

## Changelog

- 2026-12-27 verify-ship v0.6.0: Gate 1–4 PASS in real Chrome (desktop 1280x800 + mobile 390x844, SSE 200, `/api/agent/approvals` 200, live create/delete sync, `/connect` → `/mobile/connect` 200, pytest 531, desktop 75, mobile 55) (`11ec7ca`)
- 2026-12-27 docs(handoff): verify release and update session-joint 2026-12-27 (`84f10c6`)
- 2026-12-27 chore(release): bump v0.6.0 and android versionCode 600 (`01d9961`)
- 2026-12-27 fix(workspace): Windows SSH node probing and Windows-safe shell commands; shared SSE routes (`b350184`)
- 2026-12-27 fix: shared realtime events, approvals API, mobile live session list, /connect route (`386580b`)
