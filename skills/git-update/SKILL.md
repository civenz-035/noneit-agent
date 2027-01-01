---
name: git-update
description: Stage all changes, commit with a concise message, and push to origin
keywords:
- /git-update
- git update
- gitupdate
source: Custom
---

Run a git update workflow in the workspace:
1. Check `git status` and `git diff --stat` using `run_command` to see what changed.
2. If there are no changes, report that the working tree is clean and stop.
3. Otherwise, stage all changes (`git add -A`), create a clear conventional commit message summarizing the changes (or use the user's note if provided: $ARGUMENTS), commit, and `git push`.
4. Reply concisely with the commit hash, branch, and pushed files.
