"""Terminal renderer for canonical shared-session events.

Layout A+B:
  inline  clean scrollback transcript: role gutter with hanging indent,
          in-place tool rows, approval card, compact turn footer.
  status  inline transcript + one pinned status bar (spinner, elapsed,
          step, tok/s, approvals) on TTYs.

Style resolution: explicit style > PAR_STYLE > "auto" (status on a TTY,
inline otherwise). Pipes, CI, TERM=dumb and NO_COLOR degrade to plain
inline output with ASCII glyphs.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from typing import Any, Dict, List, Optional, TextIO

ANSI = {
    "reset": "\x1b[0m",
    "dim": "\x1b[2m",
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "cyan": "\x1b[36m",
    "magenta": "\x1b[35m",
}

INDENT = " " * 8
MAX_COLUMNS = 100
PARTIAL_WORD = 24
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ASCII_SPINNER = "|/-\\"
STYLES = ("auto", "inline", "status")


def resolve_style(style: Optional[str] = None) -> str:
    value = (style or os.environ.get("PAR_STYLE") or "auto").strip().lower()
    return value if value in STYLES else "auto"


def _truncate(text: Any, limit: int = 160) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _usage_tokens(usage: Any) -> Optional[int]:
    if not isinstance(usage, dict):
        return None
    total = usage.get("total_tokens")
    if isinstance(total, (int, float)) and total:
        return int(total)
    total = 0
    for key in ("input_tokens", "output_tokens", "prompt_tokens", "completion_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            total += int(value)
    return total or None


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(str(block.get("text", "")))
                elif "text" in block:
                    parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content or "")


def _args_text(args: Any) -> str:
    if args in (None, "", {}):
        return ""
    if isinstance(args, str):
        return _truncate(args)
    try:
        return _truncate(json.dumps(args, ensure_ascii=False))
    except Exception:
        return _truncate(str(args))


def _short_id(run_id: Any) -> str:
    return str(run_id or "").split("_")[-1][:8]


class Renderer:
    """Thread-safe, color-aware renderer for streaming turns and history."""

    def __init__(
        self,
        stream: Optional[TextIO] = None,
        json_mode: bool = False,
        color: Optional[bool] = None,
        style: Optional[str] = None,
        max_steps: int = 8,
    ) -> None:
        self.stream = stream or sys.stdout
        self.json_mode = json_mode
        self._lock = threading.RLock()
        isatty = bool(getattr(self.stream, "isatty", lambda: False)())
        dumb = os.environ.get("TERM", "") == "dumb"
        self.tty = isatty and not dumb and not json_mode
        requested = resolve_style(style)
        if not self.tty:
            self.style = "inline"
        elif requested == "auto":
            self.style = "status"
        else:
            self.style = requested
        if color is None:
            color = self.tty and "NO_COLOR" not in os.environ
        self.color = bool(color) and not json_mode
        self.unicode = self.tty
        self.max_steps = max_steps
        self._bar_enabled = self.style == "status" and self.tty

        # streaming text block state
        self._block_open = False
        self._line_started = False
        self._col = 0
        self._word = ""
        self._saw_token = False
        self._live_tool: Optional[Dict[str, Any]] = None
        self._pending_tools: Dict[str, List[str]] = {}

        # turn timing / counters
        self._own_turn_ids: set = set()
        self._t0: Optional[float] = None
        self._chars = 0
        self._tools = 0

        # status bar state
        self._session_id: Optional[str] = None
        self._model: Optional[str] = None
        self._bar_state = "ready"
        self._bar_source = ""
        self._bar_approval: Optional[Dict[str, Any]] = None
        self._bar_visible = False
        self._prompt_live = False
        self._prompt_broken = False
        self._ticker: Optional[threading.Thread] = None
        self._ticker_stop = threading.Event()
        self._frame = 0

    # -- primitives ------------------------------------------------------

    def _raw(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def _style(self, text: str, style: Optional[str]) -> str:
        if not self.color or not style or style not in ANSI:
            return text
        return f"{ANSI[style]}{text}{ANSI['reset']}"

    def _g(self, uni: str, ascii_: str) -> str:
        return uni if self.unicode else ascii_

    def _nl(self) -> str:
        # On a TTY a bare LF keeps the column; always pair it with CR.
        return "\r\n" if self.tty else "\n"

    def _fix(self, text: str) -> str:
        return text.replace("\n", self._nl()) if self.tty else text

    def _width(self) -> int:
        cols = MAX_COLUMNS
        if self.tty:
            try:
                cols = shutil.get_terminal_size((MAX_COLUMNS, 24)).columns
            except Exception:
                cols = MAX_COLUMNS
        return max(20, min(int(cols), MAX_COLUMNS))

    @staticmethod
    def _fmt_elapsed(seconds: float) -> str:
        total = int(max(0.0, seconds))
        return f"{total // 60}:{total % 60:02d}"

    @staticmethod
    def _fmt_tokens(count: int) -> str:
        if count >= 1000:
            return f"{count / 1000:.1f}k"
        return str(count)

    def _elapsed(self) -> float:
        return max(0.0, time.monotonic() - self._t0) if self._t0 else 0.0

    # -- status bar ------------------------------------------------------

    def _bar_text(self) -> str:
        frames = SPINNER if self.unicode else ASCII_SPINNER
        frame = frames[self._frame % len(frames)]
        state = self._bar_state
        if state == "working":
            parts = [f"{frame} working {self._fmt_elapsed(self._elapsed())}"]
            if self.max_steps:
                step = min(self._tools + 1, self.max_steps)
                parts.append(f"step {step}/{self.max_steps}")
            if self._model:
                parts.append(self._model)
            elapsed = self._elapsed()
            if elapsed > 0.3 and self._chars:
                rate = int((self._chars // 4) / max(elapsed, 0.001))
                parts.append(f"{rate} tok/s")
            parts.append("Ctrl+C cancel")
            plain, style = " " + " · ".join(parts), "dim"
        elif state == "remote":
            plain = (
                f" {self._g('●', '*')} {self._bar_source or 'remote'} is streaming · "
                f"{self._fmt_elapsed(self._elapsed())} · "
                f"{self._fmt_tokens(self._chars // 4)} tok"
            )
            style = "dim"
        elif state == "approval":
            info = self._bar_approval or {}
            plain = (
                f" {self._g('⚠', '!')} approval needed: {info.get('name') or 'tool'}"
                f" — /approve {info.get('run_id') or ''}"
            )
            style = "yellow"
        else:
            parts = [f"{self._g('●', '*')} ready"]
            if self._session_id:
                sid = self._session_id
                parts.append(sid if len(sid) <= 18 else "…" + sid[-16:])
            if self._model:
                parts.append(self._model)
            plain, style = " " + " · ".join(parts), "dim"
        width = self._width()
        if len(plain) > width:
            plain = plain[: width - 1] + "…"
        return self._style(plain, style)

    def _erase_bar(self) -> None:
        """Remove the tracked bar (one line below the cursor line)."""
        if not self._bar_visible:
            return
        self._raw("\x1b[1B\r\x1b[2K\x1b[1A")
        if self._col:
            self._raw(f"\x1b[{self._col}C")
        self._bar_visible = False

    def _draw_bar(self) -> None:
        """Draw the tracked bar on the line below the cursor line."""
        if not self._bar_enabled or self._prompt_live:
            return
        text = self._bar_text()
        tail = f"\x1b[1A\r\x1b[{self._col}C" if self._col else "\x1b[1A\r"
        self._raw("\r\n" + text + tail)
        self._bar_visible = True

    def _refresh_bar(self) -> None:
        with self._lock:
            self._erase_bar()
            self._draw_bar()

    def _ensure_ticker(self) -> None:
        if not self._bar_enabled:
            return
        if self._ticker is not None and self._ticker.is_alive():
            return
        stop = threading.Event()
        self._ticker_stop = stop

        def loop() -> None:
            while not stop.wait(0.1):
                with self._lock:
                    if stop.is_set() or self._prompt_live:
                        continue
                    if self._bar_state not in ("working", "remote"):
                        continue
                    self._frame += 1
                    self._erase_bar()
                    self._draw_bar()

        self._ticker = threading.Thread(target=loop, daemon=True, name="par-bar")
        self._ticker.start()

    def _stop_ticker(self) -> None:
        self._ticker_stop.set()
        self._ticker = None

    def set_session(self, session_id: Optional[str], model: Optional[str] = None) -> None:
        with self._lock:
            self._session_id = session_id
            if model is not None:
                self._model = model
            if self._bar_state not in ("working", "remote"):
                self._bar_state = "ready"
                self._bar_approval = None
            self._refresh_bar()

    def claim_turn(self, turn_id: Optional[str]) -> None:
        """Mark ``turn_id`` as ours so its events render as a local turn.

        Needed after ``/approve``: the resumed turn starts with a fresh
        turn_id and source ``approval``, which would otherwise look remote.
        """
        if turn_id:
            self._own_turn_ids.add(str(turn_id))

    def turn_local_start(self, model: Optional[str] = None) -> None:
        """Mark the start of a turn submitted from this CLI."""
        with self._lock:
            if model:
                self._model = model
            self._begin_turn("working")

    def prepare_prompt(self) -> None:
        """Print the idle status bar above where the prompt will be typed."""
        with self._lock:
            self._erase_bar()
            self._commit_live_tool_locked()
            if self._bar_enabled and self._bar_state:
                self._raw(self._bar_text() + self._nl())
            self._prompt_live = True
            self._prompt_broken = False

    def prompt_done(self) -> None:
        """The prompt line was submitted or abandoned."""
        with self._lock:
            self._prompt_live = False
            self._prompt_broken = False

    def write_prompt(self, text: str) -> None:
        """Re-emit the prompt after remote output broke a live prompt line."""
        with self._lock:
            if self._prompt_live and not self._prompt_broken:
                return
            prefix = ""
            if self._bar_enabled and self._bar_state and self._prompt_broken:
                prefix = self._bar_text() + self._nl()
            self._raw(prefix + self._fix(text))
            self._bar_visible = False
            self._prompt_live = True
            self._prompt_broken = False

    def _begin_turn(self, state: str, source: str = "") -> None:
        self._t0 = time.monotonic()
        self._chars = 0
        self._tools = 0
        self._saw_token = False
        self._bar_state = state
        self._bar_source = source
        self._bar_approval = None
        self._ensure_ticker()
        self._refresh_bar()

    def _end_turn(self) -> None:
        self._t0 = None
        self._tools = 0
        self._chars = 0
        self._bar_state = "ready"
        self._bar_source = ""
        self._bar_approval = None
        self._stop_ticker()

    def close(self) -> None:
        """Stop the ticker and erase any live bar before the process exits."""
        with self._lock:
            self._end_turn()
            self._erase_bar()

    # -- transcript output -----------------------------------------------

    def _out(self, text: str) -> None:
        """Write complete transcript lines, keeping the bar at the bottom."""
        with self._lock:
            if self._prompt_live:
                if not self._prompt_broken and not text.startswith("\n"):
                    self._raw(self._nl())
                self._prompt_broken = True
                self._raw(text)
                return
            self._erase_bar()
            self._commit_live_tool_locked()
            self._raw(self._fix(text))
            self._col = 0
            self._line_started = False
            self._word = ""
            self._draw_bar()

    def line(self, text: str = "", style: Optional[str] = None) -> None:
        self._out(self._style(text, style) + "\n")

    def _label(self, name: str) -> str:
        return f"  {name[:5]:<5} "

    def _flush_word_locked(self, width: int) -> None:
        word = self._word
        self._word = ""
        while word:
            if not self._line_started:
                self._raw(INDENT)
                self._col = len(INDENT)
                self._line_started = True
            avail = width - self._col
            if avail <= 0:
                self._raw(self._nl())
                self._col = 0
                self._line_started = False
                continue
            if len(word) <= avail:
                self._raw(word)
                self._col += len(word)
                break
            if self._col > len(INDENT) and len(word) <= width - len(INDENT):
                self._raw(self._nl())
                self._col = 0
                self._line_started = False
                continue
            piece = word[:avail]
            word = word[avail:]
            self._raw(piece)
            self._col += len(piece)
            self._raw(self._nl())
            self._col = 0
            self._line_started = False

    def _emit_text_locked(self, text: str, width: int) -> None:
        for ch in text:
            if ch == "\n":
                self._flush_word_locked(width)
                self._raw(self._nl())
                self._col = 0
                self._line_started = False
            elif ch in " \t":
                self._flush_word_locked(width)
                if self._line_started and self._col < width:
                    self._raw(" ")
                    self._col += 1
            else:
                self._word += ch
                if len(self._word) >= PARTIAL_WORD:
                    self._flush_word_locked(width)

    def _open_block_locked(self, name: str, style: str) -> None:
        self._erase_bar()
        self._commit_live_tool_locked()
        label = self._label(name)
        self._raw(self._style(label, style))
        self._col = len(label)
        self._line_started = True
        self._word = ""
        self._block_open = True

    def _finish_block_locked(self) -> None:
        if not self._block_open:
            return
        self._erase_bar()
        self._flush_word_locked(self._width())
        self._raw(self._nl())
        self._col = 0
        self._line_started = False
        self._word = ""
        self._block_open = False

    def _write_labelled(self, name: str, style: str, text: str) -> None:
        with self._lock:
            self._finish_block_locked()
            self._open_block_locked(name, style)
            width = self._width()
            self._emit_text_locked(text.rstrip("\n"), width)
            self._finish_block_locked()
            self._draw_bar()

    def render_history(self, messages: List[Dict[str, Any]]) -> None:
        if self.json_mode:
            return
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            if role == "user":
                self._write_labelled("you", "cyan", _content_text(message.get("content")))
            elif role == "assistant":
                text = _content_text(message.get("content"))
                if text.strip():
                    self._write_labelled("agent", "green", text)
            else:
                continue
            self._out("\n")

    # -- tool rows -------------------------------------------------------

    def _tool_line(
        self,
        glyph: str,
        name: str,
        args_text: str,
        style: str,
        tail: str = "",
    ) -> tuple:
        width = self._width()
        pipe = self._g("│", "|")
        left = f"{INDENT}{pipe} {glyph} {name}"
        if args_text:
            left += f"  {args_text}"
        if tail:
            limit = width - len(tail) - 2
            if len(left) > limit:
                left = left[: max(0, limit - 1)] + "…"
            pad = max(2, width - len(left) - len(tail))
            plain = left + " " * pad + tail
        else:
            if len(left) > width:
                left = left[: width - 1] + "…"
            plain = left
        return len(plain), self._style(plain, style)

    def _plain_tool_line(self, glyph: str, name: str, args_text: str, tail: str) -> str:
        left = f"  {glyph} {name}"
        if args_text:
            left += f" {args_text}"
        if tail:
            left += f" {tail}"
        width = self._width()
        return left if len(left) <= width else left[: width - 1] + "…"

    def _commit_live_tool_locked(self) -> None:
        if self._live_tool is None:
            return
        self._live_tool = None
        if self._col:
            self._raw(self._nl())
            self._col = 0
            self._line_started = False

    # -- events ----------------------------------------------------------

    def render_event(
        self, envelope: Dict[str, Any], own_client_id: Optional[str] = None
    ) -> None:
        if self.json_mode:
            self._raw(json.dumps(envelope, ensure_ascii=False) + "\n")
            return

        event = envelope.get("event")
        data = envelope.get("data") or {}
        if not isinstance(data, dict):
            data = {}
        turn_id = envelope.get("turn_id") or data.get("turn_id")
        run_id = data.get("run_id") or envelope.get("turn_id") or ""
        short_run = _short_id(run_id)

        if event == "user_message":
            content = _content_text(data.get("content"))
            if own_client_id and data.get("client_id") == own_client_id:
                if turn_id:
                    self._own_turn_ids.add(turn_id)
                self._write_labelled("you", "cyan", content)
            else:
                source = str(data.get("source") or "remote")
                self._write_labelled(source, "magenta", content)
            return

        if event == "turn_started":
            with self._lock:
                self._finish_block_locked()
                if data.get("model"):
                    self._model = str(data.get("model"))
                if turn_id and turn_id in self._own_turn_ids:
                    self._begin_turn("working")
                else:
                    self._begin_turn("remote", source=str(data.get("source") or "shared"))
            return

        if event == "token":
            text = str(data.get("text", ""))
            if not text:
                return
            with self._lock:
                width = self._width()
                if not self._block_open:
                    self._open_block_locked("agent", "green")
                self._saw_token = True
                self._chars += len(text)
                self._emit_text_locked(text, width)
                self._draw_bar()
            return

        if event == "tool_start":
            name = str(data.get("name") or "tool")
            args_text = _args_text(data.get("arguments"))
            with self._lock:
                self._finish_block_locked()
                self._tools += 1
                if not self.tty:
                    self._pending_tools.setdefault(name, []).append(args_text)
                    return
                self._erase_bar()
                self._commit_live_tool_locked()
                frames = SPINNER if self.unicode else ASCII_SPINNER
                frame = frames[self._frame % len(frames)]
                visible, styled = self._tool_line(frame, name, args_text, "dim")
                self._raw(styled)
                self._col = visible
                self._line_started = True
                self._live_tool = {
                    "name": name,
                    "args": args_text,
                    "t0": time.monotonic(),
                }
                self._draw_bar()
            return

        if event == "tool_end":
            name = str(data.get("name") or "tool")
            is_error = bool(data.get("is_error"))
            with self._lock:
                self._finish_block_locked()
                if not self.tty:
                    stack = self._pending_tools.get(name) or []
                    args_text = stack.pop(0) if stack else ""
                    if is_error:
                        output = _truncate(data.get("output", ""))
                        tail = f"error: {output}" if output else "[x]"
                        row = self._plain_tool_line("[x]", name, args_text, tail)
                        self._out(self._style(row, "red") + "\n")
                    else:
                        row = self._plain_tool_line("[ok]", name, args_text, "")
                        self._out(self._style(row, "green") + "\n")
                    return
                self._erase_bar()
                live = self._live_tool
                self._live_tool = None
                if self._col:
                    self._raw("\r\x1b[2K")
                    self._col = 0
                    self._line_started = False
                args_text = live["args"] if live else ""
                elapsed = time.monotonic() - live["t0"] if live else None
                if is_error:
                    output = _truncate(data.get("output", ""))
                    tail = f"error: {output}" if output else "error"
                    visible, styled = self._tool_line(
                        self._g("✗", "x"), name, args_text, "red", tail
                    )
                else:
                    tail = f"{elapsed:.1f}s" if elapsed is not None else ""
                    visible, styled = self._tool_line(
                        self._g("✓", "ok"), name, args_text, "green", tail
                    )
                self._raw(styled)
                self._col = visible
                self._line_started = True
                self._raw(self._nl())
                self._col = 0
                self._line_started = False
                self._draw_bar()
            return

        if event == "approval_required":
            approval_run_id = str(data.get("run_id") or short_run)
            calls = [
                call
                for call in (data.get("pending_tool_calls") or [])
                if isinstance(call, dict)
            ]
            names = ", ".join(str(call.get("name", "?")) for call in calls) or "unknown"
            first = str(calls[0].get("name", "tool")) if calls else "tool"
            rows = [
                self._style(
                    f"  {self._g('⚠', '!')} approval needed · run_{short_run} · {names}",
                    "yellow",
                )
            ]
            for call in calls:
                args_text = _args_text(call.get("arguments"))
                if args_text:
                    rows.append(
                        self._style(f"    $ {call.get('name', '?')} {args_text}", "dim")
                    )
            rows.append(
                self._style(
                    f"    /approve {approval_run_id} · /reject {approval_run_id}", "dim"
                )
            )
            with self._lock:
                self._finish_block_locked()
                self._out("\n".join(rows) + "\n")
                self._bar_state = "approval"
                self._bar_approval = {"run_id": approval_run_id, "name": first}
                self._stop_ticker()
                self._refresh_bar()
            return

        if event == "approval_resolved":
            decision = "approved" if data.get("approved") else "rejected"
            reason = data.get("reason")
            suffix = f" · {reason}" if reason else ""
            resolved = data.get("approval_run_id", short_run)
            glyph = self._g("✓", "ok") if data.get("approved") else self._g("✗", "x")
            style = "dim" if data.get("approved") else "yellow"
            with self._lock:
                self._finish_block_locked()
                self._out(
                    self._style(
                        f"  {glyph} {decision} · run_{_short_id(resolved)}{suffix}",
                        style,
                    )
                    + "\n"
                )
                if self._bar_state == "approval":
                    self._bar_state = "working"
                    self._bar_approval = None
                    self._ensure_ticker()
                    self._refresh_bar()
            return

        if event == "turn_complete":
            with self._lock:
                self._finish_block_locked()
                answer = _content_text(data.get("answer"))
                if answer and not self._saw_token:
                    self._open_block_locked("agent", "green")
                    self._emit_text_locked(answer, self._width())
                    self._finish_block_locked()
                stop = str(data.get("stop_reason") or "complete")
                elapsed = self._elapsed()
                steps = data.get("total_steps")
                if steps is None:
                    steps = self._tools
                tokens = _usage_tokens(data.get("usage")) or (self._chars // 4)
                bits = [short_run] if short_run else []
                if steps:
                    bits.append("1 step" if steps == 1 else f"{steps} steps")
                if tokens:
                    bits.append(f"{self._fmt_tokens(tokens)} tok")
                if elapsed >= 0.05:
                    bits.append(f"{elapsed:.1f}s")
                sep = " · " if self.unicode else " "
                if stop == "awaiting_approval":
                    marker = self._g("⏸ paused", "[paused]")
                    line = f"  {marker}{sep}" + sep.join(bits + ["awaiting approval"])
                    style = "yellow"
                else:
                    marker = self._g("✓ done", "[done]")
                    if stop not in ("complete", "completed", "stop", "end_turn"):
                        bits.append(f"stop={stop}")
                    line = f"  {marker}{sep}" + sep.join(bits)
                    style = "dim"
                self._end_turn()
                self._out(self._style(line, style) + "\n")
            return

        if event == "turn_cancelled":
            with self._lock:
                self._finish_block_locked()
                self._end_turn()
                marker = self._g("⏹ cancelled", "[cancelled]")
                sep = " · " if self.unicode else " "
                self._out(self._style(f"  {marker}{sep}{short_run}", "yellow") + "\n")
            return

        if event == "turn_error":
            with self._lock:
                self._finish_block_locked()
                self._end_turn()
                detail = data.get("detail", "unknown error")
                marker = self._g("✗ error", "[error]")
                sep = " · " if self.unicode else " "
                self._out(
                    self._style(f"  {marker}{sep}{short_run} · {detail}", "red") + "\n"
                )
            return

        # Unknown/new events are shown compactly rather than dropped.
        self._out(
            self._style(
                f"  [{event}] {_truncate(json.dumps(data, ensure_ascii=False))}", "dim"
            )
            + "\n"
        )
