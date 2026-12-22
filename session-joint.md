# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-22 20:40 · commit `eceaf9f` (master)
> **Dirty files:** 0 · **Last commit:** feat(agent): unify approval-resume wiring and gate pre-login UI fetches
> **Tests:** 451 passed
<!-- HANDOFF:FACTS:END -->

## Current Status

- **Phase 2 COMMITTED** (`eceaf9f`): AgentLoop approval-resume wiring + pre-login 401 gate; **451 passed**.
- **Phase 3 Live Agent Field Trial COMPLETE** (report in `.tmp/handoff-phase3-field-trial.md`):
  - Browser gate on `/ui/`: **0× `401`**, `100dvh` layout intact.
  - 4-mission live trial (`deepseek.v3.1`) uncovered 2 frontend `ReferenceError`s and 1 provider/SSE tool-call JSON truncation bug (`_raw_invalid_json` missing trailing `}`).

## Do First

1. **Fix SSE/provider tool-call JSON truncation (`_raw_invalid_json`)** in `app/providers/` — `deepseek.v3.1` drops trailing `}` on `write_file`, `edit_file`, `save_memory`, `search_text`, `list_dir`, `delegate_parallel`.
2. **Fix 2 UI `ReferenceError`s**:
   - `web/js/stream.js:435,443` — import `usageLine` from `./stream_turn.js` (currently only re-exported at line 370, leaving UI stuck on `"Working…"` on `done`).
   - `web/js/files.js:517` — export/move `attachMenu` from `web/js/files_ops.js:253` (fires `Uncaught ReferenceError: attachMenu is not defined` on clicks).
3. **Tune `max_steps` & memory recall**: raise `max_steps` beyond `5` for multi-tool flows and guide `search_memory` for cross-session recall.

## Issues / Limits

- `budget_guard` is recreated fresh on resume (intentional design).
- Active workspace in local `data/` was pointing to `dice-dashboard/frontend` (causing 1× `404 /api/fusion/config` from Preview iframe).

## Backlog

- Re-run 4-mission live trial after fixing `_raw_invalid_json` and the 2 UI `ReferenceError`s.
- Verify authenticated (`PAR_API_TOKEN` set) pre-login modal + login flow in browser.
- Deploy to target host via `./deploy/deploy_lightsail.sh`.

## Changelog

- `eceaf9f` feat(agent): unify approval-resume wiring and gate pre-login UI fetches
- `d13647d` docs: Phase 2 complete - AgentLoop wiring, pre-login 401 fix 2026-12-22
- `c5f67d3` feat(security): guard repo-root AGENTS.md and align handoff filename
- `395520e` fix(ui): update modified timestamp label key in workspace picker

## Notes

- If the facts block is stale, regenerate it with `python scripts/handoff.py --write --tests` from the repository root.
- Keep `HANDOFF:FACTS` markers on their own lines; the script replaces only the block between them.
