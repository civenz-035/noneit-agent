"""Terminal I/O helpers: safe UTF-8 setup, display width, grapheme buffering."""
from __future__ import annotations

import io
import re
import sys
import unicodedata
from typing import TextIO

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_JOINERS = {"\u200c", "\u200d"}
_COMBINING_CATEGORIES = {"Mn", "Mc", "Me"}


def configure_utf8_streams(*streams: TextIO | None) -> None:
    """Reconfigure real terminal streams to UTF-8, skipping capture streams."""
    targets = streams if streams else (sys.stdout, sys.stderr)
    for stream in targets:
        _reconfigure_one(stream)


def _reconfigure_one(stream: TextIO | None) -> None:
    if stream is None or not isinstance(stream, io.TextIOWrapper):
        return
    reconfigure = getattr(stream, "reconfigure", None)
    if not callable(reconfigure):
        return
    encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
    if encoding == "utf8" and getattr(stream, "errors", "") == "replace":
        return
    try:
        reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
        pass


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", str(text or ""))


def is_combining(ch: str) -> bool:
    if not ch:
        return False
    if ch in _JOINERS:
        return True
    return unicodedata.category(ch) in _COMBINING_CATEGORIES


def char_width(ch: str) -> int:
    if not ch:
        return 0
    if ch in "\n\r":
        return 0
    if is_combining(ch):
        return 0
    if unicodedata.category(ch) in ("Cc", "Cf"):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def display_width(text: str) -> int:
    return sum(char_width(ch) for ch in strip_ansi(text))


def truncate_display(text: str, width: int, ellipsis: str = "…") -> str:
    if width <= 0:
        return ""
    if display_width(text) <= width:
        return text
    budget = max(0, width - display_width(ellipsis))
    out: list[str] = []
    used = 0
    for ch in text:
        w = char_width(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    return "".join(out) + ellipsis


def pad_display(text: str, width: int) -> str:
    pad = width - display_width(text)
    return text + (" " * pad if pad > 0 else "")


class ClusterBuffer:
    """Hold the trailing grapheme cluster so combining marks stay attached."""

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, text: str) -> str:
        if not text:
            return ""
        self._pending += text
        clusters = _split_clusters(self._pending)
        if not clusters:
            return ""
        if self._pending[-1].isspace():
            self._pending = ""
            return "".join(clusters)
        if len(clusters) == 1:
            return ""
        self._pending = clusters[-1]
        return "".join(clusters[:-1])

    def flush(self) -> str:
        text = self._pending
        self._pending = ""
        return text


def _split_clusters(text: str) -> list[str]:
    clusters: list[str] = []
    for ch in text:
        if clusters and is_combining(ch):
            clusters[-1] += ch
        else:
            clusters.append(ch)
    return clusters
