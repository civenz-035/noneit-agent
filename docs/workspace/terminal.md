# High-Priority Sprint 2 (Time-boxed): Interactive Web Terminal (`xterm.js` + WebSocket PTY)

Read `AGENTS.md` and `session_joint.md` briefly, then implement a real interactive Terminal inside the Workspace `Terminal` tab (`CTRL+ALT+T`). Execute directly using fast `pytest` tests without slow external smoke servers:

## 1. Backend Interactive Terminal WebSocket (`app/api/routes/workspace_terminal.py`)
- Create WebSocket endpoint `/api/agent/workspace/terminal/ws` (strictly enforcing existing auth/session token/origin checks and gated by `ENABLE_TERMINAL` / exec policy):
  - Spawn the shell rooted in the active workspace directory.
  - **Cross-Platform PTY Support (CRITICAL)**:
    - On **Linux / POSIX**: use Python stdlib `pty.openpty()` + `os.environ.get("SHELL", "/bin/bash")` with `fcntl` `TIOCSWINSZ` resize support.
    - On **Windows**: use `winpty` (`pywinpty`) if installed; if not installed, fall back cleanly to interactive `asyncio.create_subprocess_exec` (`powershell.exe -NoLogo` or `cmd.exe`) streaming stdin/stdout/stderr so Windows local dev works out of the box with zero extra C++ build requirements!
  - Protocol over JSON/frames: `{ type: "input", data }`, `{ type: "resize", cols, rows }`, `{ type: "ping" }` -> `{ type: "output", data }`, `{ type: "exit", code }`.
  - Guarantee zombie-free process cleanup (`terminate` -> `kill`) on WebSocket disconnect, idle timeout, or explicit kill. Cap concurrent terminal sessions (e.g., max 4).

## 2. Frontend Terminal Pane (`web/js/terminal.js` + `web/css/workspace.css`)
- Wire into the existing `Terminal` workspace tab (`#terminal` / `CTRL+ALT+T`) via `PARWorkspace.registerLifecycle`:
  - Load `xterm.js` + `@xterm/addon-fit` via CDN (with clean monospace fallback output/input console if offline).
  - Top mini-toolbar: connection status pill (`Connected` / `Disconnected`), active shell/cwd label, **`Clear`**, **`Restart Shell`**, and **`Kill (`Ctrl+C`)`** buttons.
  - Use `ResizeObserver` + `FitAddon.fit()` to dynamically resize terminal `cols x rows` whenever the right-hand Workspace Pane is resized or toggled, sending `{ type: "resize" }` to backend.
  - Cleanly close WebSocket and dispose `Terminal` instance when tab is closed (`onDestroy`).

## 3. Fast Verification
- Add `pytest` WebSocket tests verifying auth rejection on unauthenticated WS connections, shell echo roundtrip (`echo hello`), resize message handling, and clean process termination on disconnect.
- Update `.gitignore` to ignore `.tmp/` and `*.log` if not yet ignored, then run `python -m pytest -q` and `python scripts/handoff.py --write --tests` (must exit 0).
