# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-30 18:53 · commit `3834129` (master)
> **Dirty files:** 0 · **Last commit:** chore(config): add textual dependency and align env example
> **Tests:** 668 passed, 1 skipped
<!-- HANDOFF:FACTS:END -->

## Current Status

**Agent step ceiling raised + stuck-run guards shipped** (`17fc4fc`, on top of `v0.7.0`):

- **Max steps**: default `100`, hard ceiling `500`, across Web UI, `/api/agent/run`, and Scheduler (`app/core/run_guards.py` constants are SSOT).
- **Legacy Web pref migration**: stored `maxSteps >= 20` lifts once to `100` (`web/js/core.js`).
- **Run guards**: `RunGuard` stops a run after 5 consecutive failed tool steps (`repeated_errors`) or 4 identical repeated tool-call steps (`stuck_loop`); smooth/varying steps are not limited. Timeout, token/cost budgets, and max_steps remain as outer limits.
- **UI**: Settings → Agent shows `1–500`; browser check showed 0 console errors.
- **Tests**: `tests/test_run_guards.py` covers error streaks, loop detection, malformed JSON retries, long >20-step runs, and API bounds.
- **Housekeeping** (`3834129`): added `textual>=0.80.0` to `requirements.txt` and aligned `.env.example` (`APP_PORT=8000`, sample token).

## Do First

1. Deploy latest `master` to production via `./deploy/deploy_lightsail.sh` if not yet deployed, then verify `/api/health`.
2. Decide whether to remove unreferenced `web/js/review.js` and `web/css/review.css` in a follow-up cleanup PR.
3. Review two old local `pre-verify-ship-local` stashes and drop them once confirmed obsolete.

## Issues / Limits

- `.venv` was missing dev dependencies after setup; `pip install -r requirements-dev.txt` was required before `git_ship_gate.py --full` could run.
- `RunGuard` state resets after an approval pause/resume (new `AgentLoop` instance).
- Desktop/Tablet/Mobile browser QA from `v0.7.0` passed with `0` console errors; only non-blocking iframe sandbox warnings remain.

## Changelog

- 2026-12-30 `chore(config): add textual dependency and align env example` (`3834129`) — committed pending config changes.
- 2026-12-30 `feat(agent): raise step ceiling and add stuck-run guards` (`17fc4fc`) — default max steps 100 / cap 500, error-streak and repeated-call guards, UI migration, 8 new tests.
- 2026-12-29 `chore(release): bump version to 0.7.0` (`7845911`) — synced 8 manifests to `0.7.0`.
- 2026-12-29 `feat(workspace): add IDE split pane, terminal profile picker, selection-to-chat, and responsive toolbar fixes` (`08489e0`) — 23 files, all `< 600` lines.
