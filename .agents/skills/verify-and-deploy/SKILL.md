---
name: verify-and-deploy
description: >-
  Verify the latest commit in personal-agent using a real browser UI (port 8137),
  run pytest, and deploy to dice-lab. Use after committing changes in this repo
  when invoking /verify-and-deploy.
---

# Personal Agent: Verify Latest Commit & Deploy to `dice-lab`

## 1. Inspect State & Latest Commit

1. Read `session_joint.md` (facts block) and run:
   - `git log -1 --stat`
   - `git status -sb`
   - `python scripts/handoff.py --check`
2. Note which UI files (`web/`), API routes (`app/api/`), or commands (`app/commands/`) changed in the latest commit.

## 2. Verify in Real Browser UI (`browser` subagent)

1. Start a local dev server on a free port (`8137`, avoiding `8000`) as a background daemon:
   - `python -m uvicorn app.main:app --host 127.0.0.1 --port 8137`
2. Immediately delegate verification to the `browser` subagent (`invoke_subagent` with `TypeName: "browser"`) on `http://127.0.0.1:8137/ui/`:
   - Verify **0 console errors** and **0 failed network requests**.
   - Check UI invariants: page never scrolls (`documentElement` / `body` `overflowY = hidden`), only `#chat` scrolls.
   - Test the features/commands changed in the latest commit, and reset any temporary overrides (e.g. `/set ... reset`).
   - Re-check console errors after all interactions.
3. If `chrome_devtools` MCP reports `DevToolsActivePort` missing / 403, ask the user to enable `chrome://inspect/#remote-debugging` and resume the same `browser` subagent via `send_message`.
4. Stop the temporary port `8137` server daemon once verification passes (leave the `browser` subagent idle).

## 3. Run Tests & Sync Remote

1. Run `python -m pytest -q` and confirm all tests pass.
2. Push `master` if local `HEAD` is ahead of `origin/master`.

## 4. Deploy to `dice-lab`

1. Run:
   `ssh dice-lab 'cd /home/ubuntu/personal-agent && ./deploy/deploy_lightsail.sh'`
2. Confirm from the output:
   - `git pull` updated cleanly
   - Remote `pytest` passed
   - `personal-agent.service` is `active (running)`
   - Health check (`http://100.119.5.0:8000/api/health`) returned `{"status":"ok",...}`

## 5. Report

Summarize only directly observed results: browser checks (console/network error counts, tested flows), local pytest count, and `dice-lab` deploy + health check status.
