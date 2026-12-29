"""Interactive web terminal — WebSocket PTY rooted at WORKSPACE_ROOT.

One WebSocket per terminal tab. Protocol (JSON text frames):

    client -> server  {"type": "input", "data": "..."}
                      {"type": "resize", "cols": 80, "rows": 24}
                      {"type": "ping"}
    server -> client  {"type": "ready", "shell": "...", "cwd": "..."}
                      {"type": "output", "data": "..."}
                      {"type": "exit", "code": 0}
                      {"type": "pong"}

POSIX uses a real pseudo-terminal (``pty.openpty``); Windows uses ``pywinpty``
when installed and otherwise falls back to a piped subprocess so local dev
works without extra native builds.
"""
import asyncio
import json
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from app.api.routes.workspace_shared import resolve_session_backend
from app.config import get_settings
from app.security import Role, require_auth
from app.security.auth import SESSION_COOKIE_NAME, resolve_auth_context
from app.workspace import get_shared_ssh_pool
from app.workspace.ssh_pty import RemoteSSHPty
from app.workspace.terminal_profiles import build_local_launch, get_terminal_profiles

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_SESSIONS = 4
IDLE_TIMEOUT_SEC = 30 * 60
READ_CHUNK = 8192
_active_sessions = 0

_IS_WINDOWS = sys.platform == "win32"

def _set_window_size(fd: int, cols: int, rows: int) -> None:
    if _IS_WINDOWS:
        return
    import fcntl
    import struct
    import termios

    cols = max(1, min(int(cols), 500))
    rows = max(1, min(int(rows), 500))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

def _default_shell() -> list:
    if _IS_WINDOWS:
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        return [comspec, "/Q"]
    return [os.environ.get("SHELL") or "/bin/bash"]

def _origin_allowed(websocket: WebSocket) -> bool:
    """Reject cross-site WebSocket hijacking by matching Origin to Host."""
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    host = websocket.headers.get("host", "")
    try:
        origin_host = urlsplit(origin).netloc
    except ValueError:
        return False
    return bool(host) and origin_host.lower() == host.lower()

def _authenticate(websocket: WebSocket):
    """Resolve auth from query token, Authorization/X-API-Key header or session cookie."""
    token = websocket.query_params.get("token")
    authorization = websocket.headers.get("authorization")
    if not authorization and token:
        authorization = f"Bearer {token}"
    return resolve_auth_context(
        authorization=authorization,
        x_api_key=websocket.headers.get("x-api-key"),
        session_cookie=websocket.cookies.get(SESSION_COOKIE_NAME),
    )

class _PosixPty:
    """Shell attached to a POSIX pseudo-terminal."""

    def __init__(
        self,
        cwd: Path,
        argv: Optional[List[str]] = None,
        env_extra: Optional[Dict[str, str]] = None,
    ) -> None:
        import pty
        import subprocess

        self.master_fd, slave_fd = pty.openpty()
        self.proc = subprocess.Popen(
            argv or _default_shell(),
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            cwd=str(cwd),
            env={**os.environ, "TERM": "xterm-256color", **(env_extra or {})},
            start_new_session=True,
            close_fds=True,
        )
        os.close(slave_fd)
        os.set_blocking(self.master_fd, False)
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue = asyncio.Queue()
        self._loop.add_reader(self.master_fd, self._on_readable)

    def _on_readable(self) -> None:
        try:
            chunk = os.read(self.master_fd, READ_CHUNK)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            chunk = b""
        if not chunk:
            self._loop.remove_reader(self.master_fd)
            self._queue.put_nowait(None)
            return
        self._queue.put_nowait(chunk)

    async def read(self) -> bytes:
        chunk = await self._queue.get()
        return chunk or b""

    async def write(self, data: bytes) -> None:
        if not data:
            return
        await asyncio.to_thread(self._write_blocking, data)

    def _write_blocking(self, data: bytes) -> None:
        # The master fd is non-blocking; wait briefly if the pty buffer is full.
        import select

        view = memoryview(data)
        while view:
            try:
                written = os.write(self.master_fd, view)
                view = view[written:]
            except BlockingIOError:
                select.select([], [self.master_fd], [], 0.05)
            except OSError:
                return

    def resize(self, cols: int, rows: int) -> None:
        try:
            _set_window_size(self.master_fd, cols, rows)
        except OSError:
            pass

    def pid(self) -> int:
        return self.proc.pid

    async def close(self) -> None:
        try:
            self._loop.remove_reader(self.master_fd)
        except Exception:
            pass
        if self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
            except OSError:
                pass
            try:
                await asyncio.to_thread(self.proc.wait, 2.0)
            except Exception:
                pass
        if self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
            except OSError:
                pass
            try:
                await asyncio.to_thread(self.proc.wait, 2.0)
            except Exception:
                pass
        try:
            os.close(self.master_fd)
        except OSError:
            pass

class _WindowsWinpty:
    """Shell attached through pywinpty when the package is installed."""

    def __init__(
        self,
        cwd: Path,
        argv: Optional[List[str]] = None,
        env_extra: Optional[Dict[str, str]] = None,
    ) -> None:
        import subprocess
        from winpty import PtyProcess  # type: ignore

        command = subprocess.list2cmdline(argv or _default_shell())
        env = {**os.environ, "TERM": "xterm-256color", **(env_extra or {})}
        self.pty = PtyProcess.spawn(command, cwd=str(cwd), env=env)
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue = asyncio.Queue()
        self._pump = asyncio.create_task(self._pump_output())

    async def _pump_output(self) -> None:
        while self.pty.isalive():
            try:
                chunk = await asyncio.to_thread(self.pty.read, READ_CHUNK)
            except EOFError:
                break
            except Exception:
                break
            if not chunk:
                continue
            await self._queue.put(chunk.encode("utf-8", errors="replace"))
        await self._queue.put(None)

    async def read(self) -> bytes:
        chunk = await self._queue.get()
        return chunk or b""

    async def write(self, data: bytes) -> None:
        if data:
            await asyncio.to_thread(self.pty.write, data.decode("utf-8", errors="replace"))

    def resize(self, cols: int, rows: int) -> None:
        try:
            self.pty.setwinsize(max(1, int(rows)), max(1, int(cols)))
        except Exception:
            pass

    def pid(self) -> int:
        return int(getattr(self.pty, "pid", 0) or 0)

    async def close(self) -> None:
        self._pump.cancel()
        try:
            await asyncio.to_thread(self.pty.terminate, True)
        except Exception:
            pass
        try:
            self.pty.close()
        except Exception:
            pass

class _WindowsPipes:
    """Fallback shell over stdio pipes (no PTY, works with zero extra deps).

    Uses synchronous ``subprocess.Popen`` plus reader thread: asyncio's Windows
    subprocess transport needs named pipes, which restricted environments can
    refuse with ``WinError 5`` (same workaround as ``app/tools/process_bridge.py``).
    """

    def __init__(
        self,
        cwd: Path,
        argv: Optional[List[str]] = None,
        env_extra: Optional[Dict[str, str]] = None,
    ) -> None:
        self.proc = None
        self._cwd = cwd
        self._argv = argv or _default_shell()
        self._env_extra = env_extra or {}
        self._loop = None
        self._queue: Optional[asyncio.Queue] = None
        self._reader: Optional[Any] = None

    async def start(self) -> None:
        import subprocess
        import threading

        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self.proc = subprocess.Popen(
            self._argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=str(self._cwd),
            env={**os.environ, "TERM": "xterm-256color", **self._env_extra},
            bufsize=0,
        )
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

    def _pump(self) -> None:
        stdout = self.proc.stdout if self.proc is not None else None
        if stdout is None:
            return
        while True:
            try:
                chunk = stdout.read(1)
            except Exception:
                chunk = b""
            if not chunk:
                break
            try:
                chunk += stdout.read1(READ_CHUNK) if hasattr(stdout, "read1") else b""
            except Exception:
                pass
            loop, queue = self._loop, self._queue
            if loop is None or queue is None:
                break
            try:
                loop.call_soon_threadsafe(queue.put_nowait, chunk)
            except RuntimeError:
                break
        loop, queue = self._loop, self._queue
        if loop is not None and queue is not None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, b"")
            except RuntimeError:
                pass

    async def read(self) -> bytes:
        if self._queue is None:
            return b""
        return await self._queue.get()

    async def write(self, data: bytes) -> None:
        if self.proc is None or self.proc.stdin is None or not data:
            return
        try:
            await asyncio.to_thread(self._write_blocking, data)
        except Exception:
            pass

    def _write_blocking(self, data: bytes) -> None:
        stdin = self.proc.stdin if self.proc is not None else None
        if stdin is None:
            return
        try:
            stdin.write(data)
            stdin.flush()
        except Exception:
            pass

    def resize(self, cols: int, rows: int) -> None:
        return None

    def pid(self) -> int:
        return int(self.proc.pid) if self.proc is not None else 0

    async def close(self) -> None:
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                await asyncio.to_thread(proc.wait, 2.0)
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

async def _spawn_shell(cwd: Path, argv: Optional[List[str]] = None,
                       env_extra: Optional[Dict[str, str]] = None) -> Any:
    if not _IS_WINDOWS:
        return _PosixPty(cwd, argv, env_extra)
    try:
        import winpty  # noqa: F401
    except Exception:
        shell = _WindowsPipes(cwd, argv, env_extra)
        await shell.start()
        return shell
    return _WindowsWinpty(cwd, argv, env_extra)

@router.get("/agent/workspace/terminal/profiles")
@router.get("/workspace/terminal/profiles")
async def terminal_profiles(
    session_id: Optional[str] = None,
    target: Optional[str] = None,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    if not get_settings().enable_terminal:
        raise HTTPException(status_code=403, detail="terminal disabled")
    pool = get_shared_ssh_pool()
    try:
        backend, _target, _is_default = resolve_session_backend(
            session_id=session_id, target_spec=target, pool=pool
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    profiles = await get_terminal_profiles(backend, pool)
    platform = profiles[0].platform if profiles else "posix"
    return {"platform": platform, "active": "default",
            "profiles": [item.public() for item in profiles]}

async def _send(websocket: WebSocket, payload: Dict[str, Any]) -> bool:
    try:
        await websocket.send_text(json.dumps(payload))
        return True
    except Exception:
        return False

@router.websocket("/agent/workspace/terminal/ws")
async def terminal_ws(websocket: WebSocket) -> None:
    global _active_sessions

    if not _origin_allowed(websocket):
        await websocket.close(code=4403)
        return
    try:
        auth = _authenticate(websocket)
    except Exception:
        await websocket.close(code=4401)
        return
    if auth.role != Role.ADMIN:
        await websocket.close(code=4403)
        return

    settings = get_settings()
    if not settings.enable_terminal:
        await websocket.close(code=4403, reason="terminal disabled")
        return

    if _active_sessions >= MAX_SESSIONS:
        await websocket.close(code=4429, reason="too many terminal sessions")
        return

    _active_sessions += 1
    shell = None
    try:
        await websocket.accept()
        try:
            cols = int(websocket.query_params.get("cols", "80"))
            rows = int(websocket.query_params.get("rows", "24"))
        except ValueError:
            cols, rows = 80, 24
        profile_id = (websocket.query_params.get("profile") or "default").strip().lower() or "default"
        session_id = websocket.query_params.get("session_id") or None
        target_spec = websocket.query_params.get("target") or None
        try:
            backend, _target_obj, _is_default = resolve_session_backend(
                session_id=session_id,
                target_spec=target_spec,
                pool=get_shared_ssh_pool(),
            )
        except Exception as exc:
            await _send(
                websocket,
                {"type": "output", "data": f"\r\n[Workspace error: {exc}]\r\n"},
            )
            await _send(websocket, {"type": "exit", "code": 1})
            await websocket.close(code=1011)
            return

        if backend.kind == "ssh":
            ssh_profiles = None
            if profile_id != "default":
                try:
                    ssh_profiles = await get_terminal_profiles(backend, get_shared_ssh_pool())
                except Exception:
                    ssh_profiles = None
            ssh_shell = RemoteSSHPty(
                backend.node,
                backend.root_path,
                pool=get_shared_ssh_pool(),
                cols=cols,
                rows=rows,
                profile_id=profile_id,
                profiles=ssh_profiles,
            )
            try:
                await ssh_shell.start()
            except Exception as exc:
                await _send(
                    websocket,
                    {
                        "type": "output",
                        "data": f"\r\n[SSH connection failed ({backend.display_uri}): {exc}]\r\n",
                    },
                )
                await _send(websocket, {"type": "exit", "code": 1})
                await websocket.close(code=1011)
                return
            shell = ssh_shell
            ready_shell = ssh_shell.shell_name
            ready_cwd = backend.display_uri
        else:
            cwd = Path(backend.root_path).resolve()
            argv, env_extra = None, None
            if profile_id != "default":
                try:
                    local_profiles = await get_terminal_profiles(backend, get_shared_ssh_pool())
                    platform = (
                        local_profiles[0].platform
                        if local_profiles
                        else ("windows" if _IS_WINDOWS else "posix")
                    )
                    argv, env_extra = build_local_launch(
                        profile_id, str(cwd), local_profiles, platform
                    )
                except Exception:
                    argv, env_extra = None, None
            if argv is None:
                shell = await _spawn_shell(cwd)
                ready_shell = Path(_default_shell()[0]).name
            else:
                shell = await _spawn_shell(cwd, argv, env_extra)
                ready_shell = Path(argv[0]).name
            shell.resize(cols, rows)
            ready_cwd = str(cwd)

        await _send(
            websocket,
            {
                "type": "ready",
                "shell": ready_shell,
                "cwd": ready_cwd,
            },
        )

        async def pump_output() -> None:
            while True:
                chunk = await shell.read()
                if not chunk:
                    break
                text = chunk.decode("utf-8", errors="replace")
                if not await _send(websocket, {"type": "output", "data": text}):
                    break
            code = getattr(shell, "returncode", None)
            if code is None:
                proc = getattr(shell, "proc", None)
                code = (proc.returncode or 0) if proc is not None else 0
            await _send(websocket, {"type": "exit", "code": code})

        async def pump_input() -> None:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                kind = msg.get("type")
                if kind == "input":
                    data = msg.get("data")
                    if isinstance(data, str):
                        await shell.write(data.encode("utf-8"))
                elif kind == "resize":
                    try:
                        next_cols = int(msg.get("cols", cols))
                        next_rows = int(msg.get("rows", rows))
                    except (TypeError, ValueError):
                        continue
                    shell.resize(next_cols, next_rows)
                elif kind == "ping":
                    await _send(websocket, {"type": "pong"})

        reader = asyncio.create_task(pump_output())
        writer = asyncio.create_task(pump_input())
        done, pending = await asyncio.wait(
            {reader, writer},
            timeout=IDLE_TIMEOUT_SEC,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        for task in done:
            try:
                task.result()
            except (WebSocketDisconnect, asyncio.CancelledError, RuntimeError):
                pass
            except Exception:
                pass
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("terminal websocket failed")
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        if shell is not None:
            try:
                await shell.close()
            except Exception:
                pass
        _active_sessions = max(0, _active_sessions - 1)
