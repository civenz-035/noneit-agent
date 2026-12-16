---
name: verify-and-deploy
description: >-
  Generic post-commit workflow template: discover the project's dev server,
  test suite, and deploy target from repository files, verify the latest commit
  in a real browser UI via the browser subagent, run automated checks, and
  deploy. Use when the user invokes /verify-and-deploy in any project.
---

# Verify & Deploy (Global Workflow Template)

A project-agnostic workflow for verifying the latest commit in a real browser UI and deploying to the project's target environment. **Never hardcode ports, test commands, or deploy targets** — discover them from the current repository first.

## 1. Discover Project Conventions & Latest Commit

1. Inspect the repository to locate its runbook, dev server, test, and deploy commands:
   - Check project docs/manifests if present (`AGENTS.md`, `README.md`, `CLAUDE.md`, `package.json`, `pyproject.toml`, `Makefile`, `docker-compose.yml`, `deploy/`, `.github/workflows/`).
   - Identify:
     - **Dev/start command** and UI URL/port
     - **Test/build/lint commands**
     - **Deploy command/script** and **health-check URL** (if any)
   - If the UI URL or deploy target cannot be determined from the repo, ask the user before proceeding to deploy.
2. Inspect the latest commit and working tree:
   - `git log -1 --stat`
   - `git status -sb`
   - Derive a concrete list of UI flows, routes, or components touched by the latest commit.

## 2. Verify in Real Browser UI (`browser` subagent)

1. Start the project's local server on its configured port (or a free port if the default is occupied) as a background daemon.
2. Immediately delegate verification to the `browser` subagent (`invoke_subagent` with `TypeName: "browser"`):
   - Open the local UI URL in Chrome.
   - Verify **0 console errors** and **0 failed network requests** (4xx/5xx where unexpected).
   - Check layout/UI invariants documented by the project (if any).
   - Actively exercise every feature, route, form, or interaction changed in the latest commit, and clean up any temporary test data/settings afterward.
   - Re-check console errors after all interactions.
3. If the `browser` subagent reports Chrome remote debugging is unavailable (`DevToolsActivePort` missing / 403), ask the user to enable `chrome://inspect/#remote-debugging` and resume the same `browser` subagent via `send_message`.
4. Stop the temporary local server daemon once browser verification passes (leave the `browser` subagent idle).

## 3. Run Automated Checks & Sync Remote

1. Run the project's discovered test suite (and build/lint checks if configured). Fix or report any failures before deploying.
2. Check `git status -sb`: if local `HEAD` is ahead of its remote tracking branch and the deploy pulls from remote, push first (confirming if pushing to a protected/shared branch).

## 4. Deploy & Health-Check

1. Run the project's discovered deploy command/script.
2. Verify from actual tool/command output:
   - Artifact/code update succeeded
   - Post-deploy tests or build checks passed (if part of deploy)
   - Target service/container/process is running and healthy
   - Health-check endpoint or smoke check succeeded (if applicable)

## 5. Final Report

Report concisely using only directly observed results:
- **Browser UI:** URL tested, console/network error counts, and verified flows
- **Automated Checks:** exact test/build command results
- **Deploy:** target environment, service status, and health-check output
