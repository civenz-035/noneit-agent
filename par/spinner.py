"""Minimal ANSI spinner that never starts when disabled or non-TTY."""
from __future__ import annotations

import threading
from typing import TextIO

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def _is_tty(stream: TextIO) -> bool:
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty):
        return False
    try:
        return bool(isatty())
    except (AttributeError, OSError, ValueError):
        return False


class Spinner:
    def __init__(
        self,
        stream: TextIO,
        *,
        enabled: bool = True,
        interval: float = 0.08,
    ) -> None:
        self.stream = stream
        self.enabled = bool(enabled)
        self.interval = interval
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._message = ""
        self._frame = 0
        self._line_width = 0
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self, message: str = "thinking…") -> bool:
        if not self.enabled or self._active:
            return False
        if not _is_tty(self.stream):
            return False
        self._message = str(message or "")
        self._stop.clear()
        self._frame = 0
        self._active = True
        with self._lock:
            self._draw()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        if not self._active:
            return
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._thread = None
        with self._lock:
            self._active = False
            self._erase()

    def clear_before_write(self) -> None:
        if not self._active:
            return
        with self._lock:
            self._erase()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            with self._lock:
                if not self._active:
                    return
                self._frame = (self._frame + 1) % len(FRAMES)
                self._draw()

    def _draw(self) -> None:
        frame = FRAMES[self._frame % len(FRAMES)]
        line = f"{frame} {self._message}"
        self._line_width = len(line)
        try:
            self.stream.write("\r" + line)
            self.stream.flush()
        except (AttributeError, OSError, ValueError):
            self._active = False

    def _erase(self) -> None:
        try:
            self.stream.write("\r" + (" " * self._line_width) + "\r")
            self.stream.flush()
        except (AttributeError, OSError, ValueError):
            pass
        self._line_width = 0
