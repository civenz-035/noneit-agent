---
description: ปิด session — รัน script สรุปสถานะและอัปเดต session-joint.md
---

Summarise this session for the next agent. Follow the steps in order; do not skip step 1.
Use the project interpreter: `.venv/bin/python` on Linux, `python` on Windows.

1. Run the helper script that owns the mechanical facts:
   `.venv/bin/python scripts/handoff.py --write --tests`
   It rewrites the block between `HANDOFF:FACTS:START` and `HANDOFF:FACTS:END` in
   `session-joint.md` with today's date, current commit, dirty-file count and the
   pytest result. Never edit that block by hand. The `--tests` run uses the same
   interpreter, so run it with the project venv when one exists; otherwise it
   reports "unknown" or a failure that is about the interpreter, not the code.

2. Read `session-joint.md` and update only the sections whose facts changed:
   - **Current Status** — what works now that did not before, with file paths
   - **Do First** — max 3 items, each naming a file path and the next action
   - **Issues / Limits** — new limits, risks, failed attempts, checks that could
     not run and why (do not hide them)
   - **Backlog** — reorder only if priorities changed
   - **Changelog** — one line per commit or fix finished today
   Record only checks that actually ran in this session, with their real result;
   write "Not verified: ..." for anything else. Keep any "Assumed: ..." choices
   the user was told about. Delete stale lines instead of piling up history; the
   file must stay readable in two minutes.

3. Verify the block is fresh: `.venv/bin/python scripts/handoff.py --check` must exit 0.

4. Commit and push (only when this session or the user asked for it):
   Check for dirty files: `git status -sb`
   Stage only the handoff file; never stage unrelated user changes.
   `git add session-joint.md && git commit -m "docs: <short summary of this session> <YYYY-MM-DD>"`
   `git push` (no force push; confirm first if pushing to a protected branch).

5. Reply with a 6-line summary:
   done / broken or not verified / next 3 / files touched / checks run with results / commit.

Rules:
- Never put secrets (tokens, `.env` values) in `session-joint.md` or the commit message.
- If tests fail, say so in **Do First** — do not hide it.
- If work is half-finished, leave the exact file path and the next action.
- Leave the worktree as you found it apart from `session-joint.md` unless the user asked otherwise.
