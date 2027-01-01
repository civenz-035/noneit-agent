---
name: verify-ship
description: Deterministic, non-destructive Git & Release Gatekeeper workflow.   Invoke
  with /verify-ship [branches...] [--deploy].
keywords:
- /verify-ship
- verify-ship
- ship
source: Custom
---

# Verify & Ship Release Workflow (/verify-ship)

Act as the Principal Release Gatekeeper. Execute steps strictly in order and stop immediately on the FIRST failure. Never merge, push, or deploy failing code.

## Invocation Modes

- `/verify-ship` — verify current `master`, run `git_ship_gate.py --full`, sync `session-joint.md`, push `origin/master`.
- `/verify-ship <branch1> [branch2 ...]` — unlock full refspec, fetch all, dry-run conflict check before merging each branch (`--no-ff`) into `master`, run `git_ship_gate.py --full`, sync `session-joint.md`, push `origin/master`.
- `/verify-ship [branches...] --deploy` — after pushing `origin/master`, run `deploy/deploy_lightsail.sh` on the production host (syncing `mobile/dist` if `mobile/` changed) and verify `/api/health` matches the pushed `git_sha`.

## Hard Safety Rules

- NEVER run `git reset --hard`, `git clean -fd`, `git checkout -- .`, `git add .`, `git add -A`, or `git push --force`.
- NEVER delete or modify unrelated untracked files (for example `NoneIT-ICON.jpeg` or `.tmp/`).
- If tracked files have uncommitted local modifications before starting, STOP and report them — or safely run `git stash push -m "pre-verify-ship-auto"` (never discard!).
- Always stage explicit file paths only.
- Never write personal paths (such as `C:/Users/...`), tokens, `.env` values, or private IPs into `session-joint.md`.

## 1. Protect Local State & Unlock Remote Refspec

1. Inspect working tree with `git status -sb`.
   - If tracked files are modified/staged, stop and ask or stash safely with `git stash push -m "pre-verify-ship-auto"`.
2. Ensure full fetch refspec and fetch:
   - `git config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*"`
   - `git fetch origin --prune`
3. Resolve `<MAIN_REPO_ROOT>` via `git rev-parse --path-format=absolute --git-common-dir` (parent of `.git`, fallback to current working directory).

## 2. Dry-Run Conflict Check & Merge (When Branches Passed)

1. Checkout `master` and fast-forward safely:
   - `git checkout master && git pull --ff-only origin master`
2. For each requested `<branch>`:
   - Confirm `origin/<branch>` (or local `<branch>`) exists via `git rev-parse --verify`.
   - Run a non-destructive dry-run conflict check:
     `git merge-tree --write-tree HEAD origin/<branch>` (exit non-zero means conflict → STOP and report).
   - Merge cleanly with:
     `git merge --no-ff origin/<branch> -m "Merge branch '<branch>' into master"`
3. If no branch arguments were passed, stay on `master` (fast-forwarded to `origin/master`).

## 3. Run Deterministic Gatekeeper (`git_ship_gate.py --full`)

Run:
```bash
node scripts/run_py.js scripts/git_ship_gate.py --full
```

This fails fast on the first violation in exact priority order:
1. Windows `nul` artifact cleanup (`\\?\<repo>\nul` only; never touches other untracked files).
2. Forbidden tracked file & secret leak radar (`.env` except `*.example`, `*node.env` except `*.example`, `PRIVATE_OPS.md`, `data/vault.json*`, `skills/zz-*`, `mobile/dist/*`, `.tmp/*`, `*.log`, personal `C:/Users/` paths in `session-joint.md`).
3. Repo-wide `< 600` lines ceiling across all tracked `.py`, `.js` (exempting `web/js/locales/en.js`), `.ts`, `.tsx`, and `.css` files.
4. Version parity (`node scripts/version_sync.js --check`) and `ruff check par`.
5. Full suites: `pytest -q`, `npm --prefix desktop run check`, `npm --prefix desktop test`, `npm --prefix mobile run typecheck`, `npm --prefix mobile test -- --ci`.

STOP GATE: On any non-zero exit, halt immediately and report the exact failure output.

## 4. Refresh `session-joint.md` & Push `origin/master`

1. Run `node scripts/run_py.js scripts/handoff.py --write --tests`.
2. Update only changed sections of `session-joint.md` (`Current Status`, `Do First` max 3 items, `Issues / Limits`, `Changelog`). Keep it concise (40–70 lines) and free of personal paths/secrets.
3. Verify `node scripts/run_py.js scripts/handoff.py --check` exits 0.
4. Stage ONLY `session-joint.md` (`git add session-joint.md`), commit:
   `git commit -m "docs(handoff): verify and ship <short-sha>"`
5. Push without force: `git push origin master`.

## 5. Production Deploy (Only When `--deploy` Is Passed)

1. Read local `PRIVATE_OPS.md` (gitignored) for the SSH host alias, remote app path, and health/UI URL (do not guess if missing — ask the user).
2. If any file under `mobile/` changed since the previous deploy, export/sync `mobile/dist/` before verifying `/mobile/`.
3. Run `deploy/deploy_lightsail.sh` on the production host over SSH.
4. Verify from real output:
   - Remote `git pull` reached the pushed `master` SHA.
   - Remote `pytest` passed.
   - `noneit-agent.service` is `active (running)`.
   - `GET /api/health` returns `status: "ok"`, matching `version`, and matching `git_sha`.
   - `GET /ui/` returns HTTP `200`.

## 6. Write Audit Report & Reply

1. Write a plain Markdown audit report to:
   `<MAIN_REPO_ROOT>/.tmp/handoffs/ship-<YYYYMMDD-HHMMSS>.md`
   containing: timestamp, base & new `master` SHA, merged branches, gatekeeper results, test pass totals, push status, and deploy/health status (or `skipped` when `--deploy` omitted).
2. Print `SAVED_HANDOFF_PATH: <exact absolute path>` on line 1 of your reply followed by a concise summary.
