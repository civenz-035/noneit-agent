"""Child processes over plain pipes, bridged to asyncio with worker threads.

asyncio's Windows subprocess transport creates named pipes for stdout/stderr, and a
restricted environment can refuse those (``WinError 5`` from ``CreateFile``) before
the child even starts. Spawning through ``subprocess`` uses anonymous pipes and
works there, so the blocking parts are moved to threads and the async call sites
keep their shape.
"""
import asyncio
import subprocess
import threading
from typing import Dict, Optional, Sequence, Tuple, Union


class CommandTimeout(Exception):
    """The command was still running when its timeout elapsed."""


async def run_capture(
    command: Union[str, Sequence[str]],
    *,
    shell: bool = False,
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
) -> Tuple[int, bytes, bytes]:
    """Run a command to completion and return (returncode, stdout, stderr)."""
    holder: Dict[str, subprocess.Popen] = {}

    def _run() -> Tuple[int, bytes, bytes]:
        proc = subprocess.Popen(
            command,
            shell=shell,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        holder["proc"] = proc
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise CommandTimeout(str(command)) from None
        return proc.returncode, stdout, stderr

    try:
        return await asyncio.to_thread(_run)
    except asyncio.CancelledError:
        proc = holder.get("proc")
        if proc is not None and proc.poll() is None:
            proc.kill()
        raise


class StdioProcess:
    """A long-running child process with line-oriented stdin/stdout for asyncio."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lines: Optional["asyncio.Queue[bytes]"] = None
        self._reader: Optional[threading.Thread] = None

    async def start(
        self,
        command: str,
        args: Sequence[str] = (),
        *,
        env: Optional[Dict[str, str]] = None,
        cwd: Optional[str] = None,
    ) -> None:
        self._loop = asyncio.get_running_loop()
        self._lines = asyncio.Queue()
        self._proc = subprocess.Popen(
            [command, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=cwd,
            bufsize=0,
        )
        self._reader = threading.Thread(
            target=self._pump_stdout, name="mcp-stdio-reader", daemon=True
        )
        self._reader.start()

    def _push(self, chunk: bytes) -> None:
        loop, lines = self._loop, self._lines
        if loop is None or lines is None:
            return
        try:
            loop.call_soon_threadsafe(lines.put_nowait, chunk)
        except RuntimeError:
            # The event loop is gone; nobody will read the queue any more.
            pass

    def _pump_stdout(self) -> None:
        stdout = self._proc.stdout if self._proc is not None else None
        if stdout is None:
            return
        while True:
            line = stdout.readline()
            if not line:
                break
            self._push(line)
        self._push(b"")

    def write_line(self, data: bytes) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("process is not running")
        self._proc.stdin.write(data)
        self._proc.stdin.flush()

    async def read_line(self, timeout: float) -> bytes:
        if self._lines is None:
            raise RuntimeError("process is not running")
        return await asyncio.wait_for(self._lines.get(), timeout=timeout)

    async def read_stderr(self) -> bytes:
        stderr = self._proc.stderr if self._proc is not None else None
        if stderr is None:
            return b""
        return await asyncio.to_thread(stderr.read)

    async def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if proc.poll() is None:
            proc.terminate()
            try:
                await asyncio.to_thread(proc.wait, 2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                await asyncio.to_thread(proc.wait)
        if self._reader is not None and self._reader.is_alive():
            await asyncio.to_thread(self._reader.join, 2.0)
        self._reader = None
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
