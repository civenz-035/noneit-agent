# Private ops runbook — `dice-lab` (historical `personal-agent` notes)

> **Updated 2026-12-27:** The repo has been consolidated into `noneit-agent` (see `deploy/deploy_lightsail.sh`, targeting `SERVICE_NAME=noneit-agent`, default port `8100`). The steps below record the earlier `personal-agent` checkout before cutover.

This file covers the private downstream checkout on `dice-lab`
(`/home/ubuntu/projects/personal-agent`, systemd unit `personal-agent.service`).
It is intentionally separate from `README.md`; it contains no secrets.

> Note: the cloud workspace cannot reach `dice-lab`, so these steps are meant to
> be run by the operator (P' Joe) on dice-lab after this repo is merged.

## 1. Read-only state check (on dice-lab)

```bash
cd ~/projects/personal-agent
git log --oneline -3
grep -n "resolve_session_backend" app/api/routes/agent_run.py
grep -n "^WORKSPACE_ROOT=" .env
sudo systemctl status personal-agent --no-pager
ls "$NONEIT_NODES_DIR" 2>/dev/null || ls ~/projects/sso/bootstrap/nodes 2>/dev/null
```

What to look for:

- The commit pulled from upstream includes `resolve_session_backend` in
  `app/api/routes/agent_run.py`.
- `WORKSPACE_ROOT` in `.env` is an absolute path (`/home/ubuntu`), not `"$HOME"`.
- A `termux.node.env` (template in this repo's root) exists in `NONEIT_NODES_DIR`
  (or the SSOT nodes dir) and `NONEIT_NODES_DIR` is exported to the service.
- `personal-agent.service` was restarted after the last pull.

## 2. Update downstream and restart (on dice-lab)

```bash
cd ~/projects/personal-agent
git fetch upstream
git merge --ff-only upstream/master      # overlay files (par/, PRIVATE_OPS.md) may need a manual merge
# .env
#   WORKSPACE_ROOT=/home/ubuntu
#   NONEIT_NODES_DIR=<SSOT nodes dir containing termux.node.env>
sudo systemctl restart personal-agent
journalctl -u personal-agent -n 50 --no-pager
```

## 3. Verify

1. Open a new session, pick `ssh://termux` in the workspace picker.
2. Send `pwd` and confirm the output is `/data/data/com.termux/files/home`.
3. Open a session bound to a local folder and confirm it still uses the local
   workspace.
4. `GET /api/agent/workspace?session_id=<id>` must report `kind: "ssh"`,
   `node: "termux"`, `source: "session-bound"`.
5. For a static site in the termux workspace, the Preview tab opens it directly
   (files are read over SSH). Starting a dev server is still local-only.

## Known limits

- Preview over SSH reads project/static files through the SSH backend; it does
  not start or proxy dev servers on remote nodes.
- With `WORKSPACE_ROOT="$HOME"` and no `HOME` in the unit environment, the app
  now expands `HOME` from the OS account. Any still-unresolved `$VAR` fails
  startup with a clear error instead of creating a literal `$HOME` folder.
- A session bound to `ssh:<node>` whose node is missing from the mesh now fails
  with an explicit error naming the checked node directories and SSH config.
