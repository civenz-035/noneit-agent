# Session Joint — Handoff for the Next Agent

<!-- HANDOFF:FACTS:START -->
> **Updated:** 2026-12-22 18:24 · commit `bc8209d` (master)
> **Dirty files:** 9 · **Last commit:** docs: session summary 2026-12-22
> **Tests:** 447 passed
<!-- HANDOFF:FACTS:END -->

## Current Status

- **Phase 1 Stabilization COMPLETE**: Repo-root `AGENTS.md` is now protected from accidental tool overwrites.
- `PromptFiles.write()` now raises `ValueError` when `prompts_dir` points to the repo root.
- `resolve_local_path()` properly handles individual protected files (not just directories).
- `create_default_registry()` adds `repo_root/AGENTS.md` and `repo_root/.git` to protected paths.
- Handoff filename fixed: `session_joint.md` → `session-joint.md` in `app/commands/registry.py` and `data/commands/handoffs.md`.
- WSL Git CRLF alignment: `core.autocrlf=true` set locally to eliminate phantom diffs.
- New test module `tests/test_agent_readiness.py` (9 tests) validates all guards.
- Full suite: **447 passed** (438 existing + 9 new).

## Do First

1. Review and commit Phase 1 changes (see Changelog for files).
2. Run authenticated UI flow to verify no regressions from security changes.
3. Optionally commit the pre-existing UI i18n edits (`web/js/locales/en.js`, `web/js/workspace_picker.js`) separately.

## Issues / Limits

- 2 pre-existing UI i18n edits still dirty: `web/js/locales/en.js:545`, `web/js/workspace_picker.js:179` — NOT touched by Phase 1.
- Phase 2 pre-login 401 issue still pending (bootstrap fetches fire before auth check).
- Deploy script removed upstream; no app deploy target configured.

## Backlog

- Phase 2: Guard bootstrap fetches behind `authenticated` state to eliminate 401s.
- Exercise UI flows in authenticated browser session.
- Decide deployment target and verify `/api/health` after deploy.

## Changelog

- (uncommitted) `app/core/prompt_files.py` — repo-root write guard
- (uncommitted) `app/workspace/security.py` — protected file handling fix
- (uncommitted) `app/tools/builtin/__init__.py` — add AGENTS.md + .git to protected
- (uncommitted) `app/commands/registry.py` — fix session_joint.md typo
- (uncommitted) `data/commands/handoffs.md` — fix session_joint.md typo
- (uncommitted) `.gitignore` — remove stale session-joint.md ignore rule
- (uncommitted) `tests/test_agent_readiness.py` — new Phase 1 test module

## Notes

- If the facts block is stale, regenerate it with `python scripts/handoff.py --write --tests` from the repository root.
- Keep `HANDOFF:FACTS` markers on their own lines; the script replaces only the block between them.
