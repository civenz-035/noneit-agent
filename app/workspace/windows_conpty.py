"""Windows terminal session backends.

Prefers native ConPTY (``CreatePseudoConsole``, Windows 10 1809+) through
ctypes so Git Bash / MSYS2 get a real tty, job control and 24-bit UTF-8 with
no extra dependency. Older Windows builds fall back to optional ``pywinpty``
and finally to plain stdio pipes.
"""
from __future__ import annotations

import asyncio
import ctypes
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

READ_CHUNK = 8192
_IS_WINDOWS = sys.platform == "win32"

_CONPTY_ATTR = 0x00020016
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_STARTF_USESTDHANDLES = 0x00000100
_STILL_ACTIVE = 259

_KERNEL32: Any = None
_CONPTY_SUPPORTED: Optional[bool] = None

if _IS_WINDOWS:
    from ctypes import wintypes

    _HANDLE = wintypes.HANDLE
    _DWORD = wintypes.DWORD
    _BOOL = wintypes.BOOL
    _LPCWSTR = wintypes.LPCWSTR
    _LPWSTR = wintypes.LPWSTR
    _c_void_p = ctypes.c_void_p
    _c_size_t = ctypes.c_size_t
    _c_long = ctypes.c_long

    class _COORD(ctypes.Structure):
        _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", _DWORD), ("lpReserved", _LPWSTR), ("lpDesktop", _LPWSTR),
            ("lpTitle", _LPWSTR), ("dwX", _DWORD), ("dwY", _DWORD),
            ("dwXSize", _DWORD), ("dwYSize", _DWORD), ("dwXCountChars", _DWORD),
            ("dwYCountChars", _DWORD), ("dwFillAttribute", _DWORD),
            ("dwFlags", _DWORD), ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(wintypes.BYTE)),
            ("hStdInput", _HANDLE), ("hStdOutput", _HANDLE),
            ("hStdError", _HANDLE),
        ]

    class _STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [("StartupInfo", _STARTUPINFOW), ("lpAttributeList", _c_void_p)]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", _HANDLE), ("hThread", _HANDLE),
            ("dwProcessId", _DWORD), ("dwThreadId", _DWORD),
        ]


def build_environment_block(env: Dict[str, str]) -> Any:
    """Return a sorted UTF-16 ``KEY=VALUE`` double-NUL block for CreateProcessW."""
    entries = [
        f"{key}={value}"
        for key, value in env.items()
        if key and "=" not in key and value is not None
    ]
    entries.sort(key=lambda item: item.split("=", 1)[0].upper())
    raw = ("\0".join(entries) + "\0\0").encode("utf-16-le")
    return ctypes.create_string_buffer(raw, len(raw))


def _kernel32() -> Any:
    global _KERNEL32
    if not _IS_WINDOWS:
        raise OSError("ConPTY is only available on Windows")
    if _KERNEL32 is not None:
        return _KERNEL32
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if not hasattr(k32, "CreatePseudoConsole") or not hasattr(k32, "ResizePseudoConsole"):
        raise OSError("ConPTY requires Windows 10 1809 or newer")
    k32.CreatePipe.argtypes = [
        ctypes.POINTER(_HANDLE), ctypes.POINTER(_HANDLE), _c_void_p, _DWORD,
    ]
    k32.CreatePipe.restype = _BOOL
    k32.CreatePseudoConsole.argtypes = [
        _COORD, _HANDLE, _HANDLE, _DWORD, ctypes.POINTER(_HANDLE),
    ]
    k32.CreatePseudoConsole.restype = _c_long
    k32.ClosePseudoConsole.argtypes = [_HANDLE]
    k32.ClosePseudoConsole.restype = None
    k32.ResizePseudoConsole.argtypes = [_HANDLE, _COORD]
    k32.ResizePseudoConsole.restype = _c_long
    k32.InitializeProcThreadAttributeList.argtypes = [
        _c_void_p, _DWORD, _DWORD, ctypes.POINTER(_c_size_t),
    ]
    k32.InitializeProcThreadAttributeList.restype = _BOOL
    k32.UpdateProcThreadAttribute.argtypes = [
        _c_void_p, _DWORD, _c_size_t, _c_void_p, _c_size_t, _c_void_p, _c_void_p,
    ]
    k32.UpdateProcThreadAttribute.restype = _BOOL
    k32.DeleteProcThreadAttributeList.argtypes = [_c_void_p]
    k32.DeleteProcThreadAttributeList.restype = None
    k32.CreateProcessW.argtypes = [
        _LPCWSTR, _LPWSTR, _c_void_p, _c_void_p, _BOOL, _DWORD, _c_void_p,
        _LPCWSTR, ctypes.POINTER(_STARTUPINFOEXW), ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    k32.CreateProcessW.restype = _BOOL
    k32.ReadFile.argtypes = [
        _HANDLE, _c_void_p, _DWORD, ctypes.POINTER(_DWORD), _c_void_p,
    ]
    k32.ReadFile.restype = _BOOL
    k32.WriteFile.argtypes = [
        _HANDLE, _c_void_p, _DWORD, ctypes.POINTER(_DWORD), _c_void_p,
    ]
    k32.WriteFile.restype = _BOOL
    k32.CloseHandle.argtypes = [_HANDLE]
    k32.CloseHandle.restype = _BOOL
    k32.GetExitCodeProcess.argtypes = [_HANDLE, ctypes.POINTER(_DWORD)]
    k32.GetExitCodeProcess.restype = _BOOL
    k32.TerminateProcess.argtypes = [_HANDLE, ctypes.c_uint]
    k32.TerminateProcess.restype = _BOOL
    k32.WaitForSingleObject.argtypes = [_HANDLE, _DWORD]
    k32.WaitForSingleObject.restype = _DWORD
    _KERNEL32 = k32
    return k32


def conpty_supported() -> bool:
    """Return True when the native ConPTY API is usable on this host."""
    global _CONPTY_SUPPORTED
    if not _IS_WINDOWS:
        return False
    if _CONPTY_SUPPORTED is None:
        try:
            _kernel32()
            _CONPTY_SUPPORTED = True
        except Exception:
            _CONPTY_SUPPORTED = False
    return _CONPTY_SUPPORTED


class _ConptyProcess:
    """Sync ConPTY process: spawn, blocking queue reads, write, resize, close."""

    def __init__(
        self,
        argv: List[str],
        cwd: str,
        env: Dict[str, str],
        cols: int = 80,
        rows: int = 24,
        on_chunk: Optional[Callable[[bytes], None]] = None,
    ) -> None:
        if not _IS_WINDOWS:
            raise OSError("ConPTY is only available on Windows")
        k32 = _kernel32()
        self._k32 = k32
        self._pc: Any = None
        self._in_write: Any = None
        self._out_read: Any = None
        self._process: Any = None
        self._pid = 0
        self._exit_code: Optional[int] = None
        self._on_chunk = on_chunk
        self._queue: "queue.Queue[bytes]" = queue.Queue()
        self._write_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._pc_lock = threading.Lock()
        self._closed = False

        cols = max(1, min(int(cols), 500))
        rows = max(1, min(int(rows), 500))

        in_read, in_write, out_read, out_write = _HANDLE(), _HANDLE(), _HANDLE(), _HANDLE()
        if not k32.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), None, 0):
            raise OSError(ctypes.get_last_error(), "CreatePipe failed")
        if not k32.CreatePipe(ctypes.byref(out_read), ctypes.byref(out_write), None, 0):
            k32.CloseHandle(in_read)
            k32.CloseHandle(in_write)
            raise OSError(ctypes.get_last_error(), "CreatePipe failed")

        pc = _HANDLE()
        attrs: Any = None
        attrs_ready = False
        pi = _PROCESS_INFORMATION()
        spawned = False
        try:
            hr = k32.CreatePseudoConsole(
                _COORD(cols, rows), in_read, out_write, 0, ctypes.byref(pc)
            )
            if hr != 0:
                raise OSError(hr, "CreatePseudoConsole failed")

            size = _c_size_t(0)
            k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
            attrs = ctypes.create_string_buffer(size.value)
            if not k32.InitializeProcThreadAttributeList(
                attrs, 1, 0, ctypes.byref(size)
            ):
                raise OSError(ctypes.get_last_error(), "attribute list init failed")
            attrs_ready = True
            if not k32.UpdateProcThreadAttribute(
                attrs, 0, _CONPTY_ATTR, pc, ctypes.sizeof(_HANDLE), None, None
            ):
                raise OSError(ctypes.get_last_error(), "pseudoconsole attribute failed")

            si = _STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
            si.lpAttributeList = ctypes.cast(attrs, _c_void_p)
            # NULL std handles keep the child off the parent server's console;
            # ConPTY binds the child to the pseudoconsole instead.
            si.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
            cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            env_block = build_environment_block(env)
            flags = _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT
            if not k32.CreateProcessW(
                None, cmdline, None, None, False, flags, env_block,
                cwd, ctypes.byref(si), ctypes.byref(pi),
            ):
                raise OSError(ctypes.get_last_error(), "CreateProcessW failed")
            spawned = True
        finally:
            if attrs_ready:
                k32.DeleteProcThreadAttributeList(attrs)
            if not spawned:
                k32.CloseHandle(in_read)
                k32.CloseHandle(in_write)
                k32.CloseHandle(out_read)
                k32.CloseHandle(out_write)
                if pc:
                    k32.ClosePseudoConsole(pc)

        k32.CloseHandle(pi.hThread)
        k32.CloseHandle(in_read)
        k32.CloseHandle(out_write)
        self._pc = pc
        self._in_write = in_write
        self._out_read = out_read
        self._process = pi.hProcess
        self._pid = int(pi.dwProcessId)
        self._reader = threading.Thread(
            target=self._read_loop, name="conpty-reader", daemon=True
        )
        self._reader.start()
        self._monitor = threading.Thread(
            target=self._monitor_loop, name="conpty-monitor", daemon=True
        )
        self._monitor.start()

    def _monitor_loop(self) -> None:
        """Close the pseudoconsole when the client exits so output hits EOF."""
        try:
            self._k32.WaitForSingleObject(self._process, 0xFFFFFFFF)
        except Exception:
            return
        self._close_pseudo_console()

    def _close_pseudo_console(self) -> None:
        with self._pc_lock:
            pc = self._pc
            self._pc = None
        if pc:
            try:
                self._k32.ClosePseudoConsole(pc)
            except Exception:
                pass

    def _read_loop(self) -> None:
        buf = ctypes.create_string_buffer(READ_CHUNK)
        k32 = self._k32
        try:
            while True:
                count = _DWORD(0)
                ok = k32.ReadFile(
                    self._out_read, buf, READ_CHUNK, ctypes.byref(count), None
                )
                if not ok or count.value == 0:
                    break
                self._deliver(buf.raw[:count.value])
        except Exception:
            pass
        finally:
            self._deliver(b"")

    def _deliver(self, chunk: bytes) -> None:
        if self._on_chunk is not None:
            try:
                self._on_chunk(chunk)
            except Exception:
                pass
        else:
            self._queue.put(chunk)

    def read(self) -> bytes:
        """Block until the next output chunk; returns ``b""`` at EOF."""
        chunk = self._queue.get()
        return chunk or b""

    def write(self, data: bytes) -> None:
        if not data or self._closed:
            return
        k32 = self._k32
        with self._write_lock:
            remaining = data
            while remaining and not self._closed:
                count = _DWORD(0)
                ok = k32.WriteFile(
                    self._in_write, remaining, len(remaining),
                    ctypes.byref(count), None,
                )
                if not ok or count.value == 0:
                    return
                remaining = remaining[count.value:]

    def resize(self, cols: int, rows: int) -> None:
        if self._closed or not self._pc:
            return
        try:
            c = max(1, min(int(cols), 500))
            r = max(1, min(int(rows), 500))
            self._k32.ResizePseudoConsole(self._pc, _COORD(c, r))
        except Exception:
            pass

    def poll(self) -> Optional[int]:
        if self._exit_code is not None:
            return self._exit_code
        if not self._process:
            return None
        code = _DWORD(0)
        if not self._k32.GetExitCodeProcess(self._process, ctypes.byref(code)):
            return None
        if code.value == _STILL_ACTIVE:
            return None
        self._exit_code = int(code.value)
        return self._exit_code

    @property
    def pid(self) -> int:
        return self._pid

    def close(self) -> None:
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        k32 = self._k32
        try:
            if self._process and self.poll() is None:
                k32.TerminateProcess(self._process, 1)
                k32.WaitForSingleObject(self._process, 1000)
        except Exception:
            pass
        self._close_pseudo_console()
        try:
            self._reader.join(timeout=0.5)
            self._monitor.join(timeout=0.5)
        except Exception:
            pass
        self._deliver(b"")
        for attr in ("_in_write", "_out_read", "_process"):
            handle = getattr(self, attr, None)
            if handle:
                try:
                    k32.CloseHandle(handle)
                except Exception:
                    pass
                setattr(self, attr, None)


class WindowsConpty:
    """Async shell wrapper over native ConPTY."""

    def __init__(
        self,
        cwd: Path,
        argv: List[str],
        env_extra: Optional[Dict[str, str]] = None,
        cols: int = 80,
        rows: int = 24,
    ) -> None:
        try:
            self._loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None
        self._queue: asyncio.Queue = asyncio.Queue()
        env = {**os.environ, "TERM": "xterm-256color", **(env_extra or {})}
        self._proc = _ConptyProcess(
            argv, str(cwd), env, cols=cols, rows=rows, on_chunk=self._emit
        )

    def _emit(self, chunk: bytes) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(self._queue.put_nowait, chunk)
        except RuntimeError:
            pass

    @property
    def returncode(self) -> Optional[int]:
        return self._proc.poll()

    async def read(self) -> bytes:
        chunk = await self._queue.get()
        return chunk or b""

    async def write(self, data: bytes) -> None:
        if data:
            await asyncio.to_thread(self._proc.write, data)

    def resize(self, cols: int, rows: int) -> None:
        self._proc.resize(cols, rows)

    def pid(self) -> int:
        return self._proc.pid

    async def close(self) -> None:
        try:
            await asyncio.to_thread(self._proc.close)
        finally:
            self._emit(b"")
