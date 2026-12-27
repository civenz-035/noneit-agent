# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-27 17:13 · commit `c366bd9` (master)
> **Dirty files:** 0 · **Last commit:** test(version): resolve node via shutil.which for Windows/Linux parity
> **Tests:** 522 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

`master` is the single release branch; v0.5.0 is verified for release and production runs the rebranded `noneit-agent` stack with legacy services removed.

- **Release v0.5.0** — single `VERSION` SSOT with `scripts/version_sync.js`, version parity in package manifests, `pyproject.toml`, `par/__init__.py`, mobile `app.json`; runtime `/api/health` version and phone topbar badge.
- **Phone UI** — compact 4-across welcome cards (Preview / Voice / Files / Summary, localized) and single-row composer controls.
- **Privacy / Hygiene** — hardcoded private IP/host refs removed; `.vscode/`, `.env`, `PRIVATE_OPS.md`, `*.node.env`, `docs/` untracked.
- **Handoff / Gate** — `scripts/handoff.py --check` keeps the facts block honest; verify-ship gate checks hygiene, tests, browser UI, deploy.
- **Module budget** — all code/style modules under 600 lines except documented `web/index.html` and `web/js/locales/en.js` (643).

## Verification

- `node scripts/run_py.js -m pytest -q` — 522 passed, 1 skipped.
- `npm run build` + `node --check` on changed JS — pass; desktop check 21 source files, desktop tests 75 passed.
- `npm --prefix mobile run typecheck && npm --prefix mobile test -- --ci` — pass (5 suites, 51 tests).
- Local browser UI at 1280x800 and 390x844 — 0 console errors, 0 failed requests; outer page fixed (100dvh), `#chat` scrolls; 4-across welcome cards and single-row composer confirmed.
- Cross-platform version-sync test fix (`shutil.which` for node) verified on Windows.

## Next Steps

- Deploy v0.5.0 with `./deploy/deploy_lightsail.sh`; confirm remote HEAD, active `noneit-agent`, `/api/health` 200 with version 0.5.0, and live UI smoke.
- Monitor `noneit-agent` and `whatsapp-gateway` services after release.
- Optional: real SSH manual-node connectivity stays unverified (sessions pinned to an offline remote node return workspace 502 by design).

## Issues / Limits

- Server backups retained outside the repo for rollback.
- Local `.vscode/settings.json` edits stay on disk (ignored/untracked) and may remain in a prior local stash.

## Changelog

- 2026-12-27 verify-ship v0.5.0: unified VERSION SSOT + runtime health/topbar version, privacy IP scrub, compact phone welcome/composer layout, cross-platform version test (pytest 522 passed, desktop 75, mobile 51) (`7882d84`, `c366bd9`)
- 2026-12-27 feat(version): desktop parity indicator + build drift check (`e8343a4`, `6d459a3`)
- 2026-12-27 fix(deploy): stop loading `.env.secret` directly into systemd unit (`04fbf34`)
- 2026-12-27 chore: remove downstream personal-agent references, unify NoneIT branding, untrack `.vscode/` (`82cdbc9`)
- 2026-12-26 refactor(desktop): split main process, chrome and start page under 600 lines; add `scripts/run_py.js`
- 2026-12-26 fix(workspace): reject loopback hosts in `ManualNodeStore` (`9e8e7c7`)
