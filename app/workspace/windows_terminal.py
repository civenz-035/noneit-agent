"""Windows terminal session backends with fallbacks.

Native ConPTY (see ``windows_conpty.py``) is preferred; optional ``pywinpty``
and plain stdio pipes keep older Windows builds working.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.workspace.windows_conpty import (  # noqa: F401 (re-exported)
    READ_CHUNK,
    WindowsConpty,
    conpty_supported,
)


class WindowsWinpty:
    """Shell attached through pywinpty when the package is installed."""

    def __init__(
        self,
        cwd: Path,
        argv: List[str],
        env_extra: Optional[Dict[str, str]] = None,
    ) -> None:
        from winpty import PtyProcess  # type: ignore

        command = subprocess.list2cmdline(argv)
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


class WindowsPipes:
    """Fallback shell over stdio pipes (no PTY, works with zero extra deps).

    Uses synchronous ``subprocess.Popen`` plus reader thread: asyncio's Windows
    subprocess transport needs named pipes, which restricted environments can
    refuse with ``WinError 5`` (same workaround as ``app/tools/process_bridge.py``).
    """

    def __init__(
        self,
        cwd: Path,
        argv: List[str],
        env_extra: Optional[Dict[str, str]] = None,
    ) -> None:
        self.proc = None
        self._cwd = cwd
        self._argv = argv
        self._env_extra = env_extra or {}
        self._loop = None
        self._queue: Optional[asyncio.Queue] = None
        self._reader: Optional[Any] = None

    async def start(self) -> None:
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
