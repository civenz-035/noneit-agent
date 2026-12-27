---
name: verify-ship
description: >-
  End-to-end PC gatekeeper workflow after remote or cloud work is pushed:
  fetch latest commits, audit repository hygiene and version parity, run full
  cross-platform test suites (Python, Desktop, Mobile), verify real Browser UI,
  merge to master if needed, compact and refresh session-joint.md, commit, push,
  and deploy to the production server. Invoke with /verify-ship [optional-branch].
---

# Verify & Ship Release Workflow (/verify-ship)

Act as the Principal Release Gatekeeper on this PC. Execute Steps 1 through 7 strictly in order. Stop immediately and report exact diagnostics if any gate fails — NEVER merge, push, or deploy failing code, and NEVER overwrite uncommitted local work without protecting it first.

## 1. Protect Local State & Fetch Latest Pushed Work

1. Check local working tree state first:
   - Run 'git status -sb'.
   - NEVER run 'git reset --hard', 'git checkout -- .', or 'git add -A'.
   - Ensure '.gitignore' keeps local editor settings ('.vscode/') and private operational files ('/PRIVATE_OPS.md', '*.node.env', 'docs/') untracked.
   - If tracked files have uncommitted local edits on this PC, stash them safely first with 'git stash push -m "pre-verify-ship-local"' (and inform the user in the final summary so nothing is forgotten).
2. Fetch all remote updates:
   - Run 'git fetch origin --prune'.
   - Determine the target branch to verify:
     - If the user passed a branch argument (for example '/verify-ship clean/backend-and-web'), check out and pull that remote branch ('git checkout -B <branch> origin/<branch>').
     - If no branch argument was given, check 'git for-each-ref --sort=-committerdate refs/remotes/origin/ --count=5'. If 'origin/master' has the latest pushed commits, fast-forward local 'master' ('git checkout master && git pull --ff-only origin master'). If a newer remote feature branch was just pushed and not yet merged, ask the user to confirm whether to verify and merge that branch into 'master'.
3. Inspect scope of changes:
   - Run 'git log -5 --oneline' and 'git diff --stat HEAD~1..HEAD' (or 'origin/master..HEAD' when on a feature branch) to list every route, UI module, desktop/mobile file, or script touched.

## 2. Repository Hygiene, Module-Size & Version Parity Gate

1. Privacy & Build-Artifact Audit:
   - Check 'git ls-files PRIVATE_OPS.md ".env*" "*node.env" "docs/clean-up/*" "desktop/NoneIT-*"'.
   - Confirm ZERO private operational files, real node env files (only '*.node.env.example' is allowed), or packaged build folders are tracked in Git.
2. Module-Size Ceiling (< 600 Lines):
   - Check line counts of all modified '.py', '.js', '.ts', '.tsx', and '.css' files. Confirm newly created or refactored modules stay under 600 lines (except documented exceptions 'web/index.html' and 'web/js/locales/en.js').
3. Single-Version Alignment:
   - Compare the version string in root 'VERSION' against root 'package.json', 'desktop/package.json', and 'mobile/package.json'.
   - If any package manifest lags behind 'VERSION', align it cleanly before final commit.

## 3. Full Cross-Platform Automated Test Suites

Use 'node scripts/run_py.js' so commands work identically on Windows ('.venv/Scripts/python.exe') and Linux/WSL ('.venv/bin/python'):

1. Backend & CLI ('app/' + 'par/'):
   - Run 'node scripts/run_py.js -m pytest -q'.
   - Must pass with 0 failures and 0 collection errors.
2. Build & Web Script Syntax:
   - Run 'npm run build'.
   - Run 'node --check' on every modified '.js' file under 'web/js/' and 'scripts/'.
3. Desktop Suite ('desktop/'):
   - Run 'npm --prefix desktop run check' and 'npm --prefix desktop test'.
   - All desktop checks and unit/contract tests must pass 100%.
4. Mobile Suite ('mobile/'):
   - If 'mobile/node_modules' is installed (or any file under 'mobile/' changed), run 'npx --prefix mobile tsc --noEmit' and 'npm --prefix mobile test -- --ci'.

STOP GATE: If any check above fails, stop here and report the exact failure output.

## 4. Real Browser UI Verification

1. Start a temporary local server on a free port (for example '8137' — never stop a server process you did not start yourself):
   - 'node scripts/run_py.js -m uvicorn app.main:app --host 127.0.0.1 --port 8137' (in background).
2. Verify 'http://127.0.0.1:8137/ui/' in a real browser (using the browser subagent if available, or Playwright/Chrome DevTools):
   - Confirm 0 console errors and 0 unexpected failed network requests (4xx/5xx).
   - Check both Desktop viewport (1280x800) and Mobile viewport (390x844), verifying '100dvh' layout invariants (outer page never scrolls; chat pane scrolls cleanly).
   - Actively exercise the specific UI features touched in the pushed commits, and remove any temporary test items created during verification.
   - Re-check console errors after interaction.
3. Stop only the temporary port-8137 server process started in step 4.1.

## 5. Merge (if Feature Branch), Update 'session-joint.md', Commit & Push

1. If verifying a feature branch that passed Steps 1-4:
   - Switch to 'master' ('git checkout master && git pull --ff-only origin master') and merge the verified branch cleanly ('git merge <branch>').
   - If any version alignment file was edited in Step 2.3, commit it cleanly with an explicit file list before updating handoff facts.
2. Update 'session-joint.md' (hyphenated filename matching 'scripts/handoff.py'):
   - Edit ONLY sections whose facts changed ('Current Status', 'Do First' max 3 items, 'Issues / Limits', 'Backlog', 'Changelog').
   - Prune stale lines so the entire file stays concise (40 to 65 lines max — readable under two minutes).
   - STRICT PRIVACY RULE: Never write personal workstation paths (such as Windows user directories), private IP addresses, credentials, or private server hostnames into 'session-joint.md'.
3. Refresh & Verify Mechanical Handoff Facts:
   - Run 'node scripts/run_py.js scripts/handoff.py --write --tests' (never hand-edit between 'HANDOFF:FACTS:START' and 'HANDOFF:FACTS:END').
   - Stage ONLY 'session-joint.md' ('git add session-joint.md') and commit:
     'git commit -m "docs(handoff): verify release and update session-joint <YYYY-MM-DD>"'
   - Re-verify clean working-tree facts: if committing 'session-joint.md' changed the HEAD hash recorded inside 'HANDOFF:FACTS' or if 'node scripts/run_py.js scripts/handoff.py --check' reports a mismatch, follow the exact expectation of 'scripts/handoff.py --check' so '--check' exits 0 with 0 dirty files.
4. Push verified 'master' to GitHub:
   - Run 'git push origin master'.

## 6. Deploy to Production Server & Live Smoke Check

1. Discover Deployment Target Safely:
   - Read local 'PRIVATE_OPS.md' (gitignored on this PC) to get the production SSH host alias, remote project path, deploy command ('./deploy/deploy_lightsail.sh'), and live health/UI URL.
   - If 'PRIVATE_OPS.md' is absent and the SSH target cannot be determined from local configuration, ask the user before running SSH deploy.
2. Execute Remote Deploy:
   - Run the deploy script on the production server over SSH.
   - Verify from real command output:
     a) Remote 'git pull' updated 'master' to the exact pushed commit hash.
     b) Remote post-pull checks passed.
     c) Systemd service ('noneit-agent') restarted cleanly and is 'active (running)'.
     d) Health endpoint ('/api/health') returned HTTP 200 OK.
3. Live UI Smoke Check (Non-Destructive):
   - If the live '/ui/' URL is reachable from this PC, open it in the browser subagent to confirm 0 console errors and intact rendering on production.
   - If deploy or health-check fails, inspect recent service logs ('sudo journalctl -u noneit-agent -n 50 -o cat') and report exact output immediately.

## 7. Final 7-Line Report

Reply with a crisp summary based strictly on observed outputs:
- **Verified Commit & Version:** '<short-sha>' on 'master' · version '<VERSION>'
- **Automated Checks:** pytest count · desktop check/test count · mobile tsc/jest count
- **Browser UI (Local):** viewports tested, console/network error counts, verified flows
- **Handoff Check:** 'session-joint.md' line count & 'handoff.py --check' exit status
- **Upstream Push:** 'origin/master' push status
- **Production Deploy:** service status, deployed SHA, '/api/health' response, live UI smoke check
- **Next 3 Priorities:** top 3 items now listed in 'session-joint.md'
