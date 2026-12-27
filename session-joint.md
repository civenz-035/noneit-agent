# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-28 04:30 · commit `26d118c` (master)
> **Dirty files:** 1 · **Last commit:** fix(release): settings initial pane/auto-fetch, version parity, /ui no-cache, session title
> **Tests:** 537 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` is the single release branch (`v0.6.0`, synced with `origin/master`).

- **Settings & Polish** — fixed blank initial Settings pane, auto-fetch on Plugin/Skills/Vault/Usage tabs with in-flight guard, focus management (zero `aria-hidden` warnings), `Appearance` heading spacing, balanced Usage stat grid (4-across desktop / 2×2 mobile), and live `v0.6.0` version badge parity across desktop and mobile.
- **Backend & Caching** — `/ui/` static assets now serve `Cache-Control: no-cache` for ETag/304 revalidation; `POST /api/shared/sessions` now persists a submitted non-empty trimmed `title` as `custom_title`.
- **Version Parity** — all 7 manifests synced to `0.6.0` (`VERSION`, `package.json`, `desktop/package.json`, `mobile/package.json`, `pyproject.toml`, `par/__init__.py`, `tools/ui-comments/package.json`).
- **Module Size** — all modified/new code, style, and test files strictly under 600 lines (max: `web/js/app.js` 584, `web/css/settings_extra.css` 547, `app/api/routes/shared_sessions.py` 527).
- **Hygiene** — `.vscode/`, `.env*`, `/PRIVATE_OPS.md`, `*.node.env` (except `!*.node.env.example`), `docs/`, and local `scripts/deploy.{ps1,sh}` ignored; privacy audit clean.

## Verification

- `node scripts/run_py.js -m pytest -q` — 537 passed, 1 skipped, 2 warnings (includes `tests/test_release_polish.py`).
- `npm run build` & `node --check` — version sync OK (all 7 targets `0.6.0`), compileall OK, JS syntax OK.
- Desktop — 21 source files checked, 75 passed, 0 failed.
- Mobile — `tsc --noEmit` exit 0, Jest 55 passed (5 suites).
- Local browser UI — desktop (`1280x800`) + mobile (`390x844`), `100dvh` invariant OK, `NoneIT v0.6.0` on both viewports, initial Settings pane renders immediately, all tabs auto-fetch cleanly, `Cache-Control: no-cache` confirmed, 0 console errors, 0 `aria-hidden` warnings, 0 failed requests.

## Do First

1. Deploy `v0.6.0` via `./deploy/deploy_lightsail.sh` and confirm service active, `/api/health` 200, live `/ui/` 0 console errors.
2. Monitor shared SSE routes, new Settings tabs, and mobile live session list on production.
3. Review the preserved `pre-verify-ship-local` stash if any old local tweaks are still needed.

## Issues / Limits

- Local untracked `handoff-report.md` and ignored `scripts/deploy.{ps1,sh}` remain on the workstation only.
- `origin/clean/backend-and-web` is already merged into `master` (`git branch -r --no-merged master` is empty).

## Backlog

- Android build pipeline (`versionCode` 600 set in `mobile/app.json`).
- WhatsApp gateway integration test on live server.

## Changelog

- 2026-12-28 fix(release): fix Settings initial pane/auto-fetch, version badge parity, `no-cache` on `/ui/`, and `POST /api/shared/sessions` title
- 2026-12-27 feat(settings): add Plugin, Skills, Vault, Usage, Appearance tabs and regroup layout (`0be5ada`)
- 2026-12-27 fix(workspace): restore Windows SSH shell channel contract and add workspace view menu (`c082902`)
- 2026-12-27 chore(release): bump v0.6.0 and android versionCode 600 (`01d9961`)
