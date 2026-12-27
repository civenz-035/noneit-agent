"""Stateful sanitizer stripping leaked raw LLM function-call markup."""
from __future__ import annotations

import re

_OPEN_MARKERS = ("<｜DSML｜", "<|DSML|")
_TAG_RE = re.compile(r"</?\s*[|｜]\s*DSML\s*[|｜][^>]*>")
_CONTAINER_NAMES = ("function_calls", "function_call", "tool_calls", "tool_call")


class StreamCleaner:
    """Remove DSML markup even when a tag is split across stream chunks."""

    def __init__(self) -> None:
        self._hold = ""
        self._in_container = 0

    def feed(self, text: str) -> str:
        if not text:
            return ""
        data = self._hold + text
        self._hold = ""
        out: list[str] = []
        index = 0
        length = len(data)
        while index < length:
            char = data[index]
            if char != "<":
                if not self._in_container:
                    out.append(char)
                index += 1
                continue
            if self._is_partial_tag_start(data[index:]):
                self._hold = data[index:]
                break
            match = _TAG_RE.match(data, index)
            if match:
                tag = match.group(0)
                self._in_container = self._update_depth(tag)
                index = match.end()
                continue
            if not self._in_container:
                out.append(char)
            index += 1
        return "".join(out)

    def flush(self) -> str:
        rest = self._hold
        self._hold = ""
        if self._in_container:
            rest = ""
            self._in_container = 0
        return rest

    def _update_depth(self, tag: str) -> int:
        raw = tag.strip().lower()
        body = raw[1:-1] if raw.startswith("<") and raw.endswith(">") else raw
        body = body.removeprefix("<")
        for marker in ("｜dsml｜", "|dsml|", "｜/dsml｜", "|/dsml|", "/dsml"):
            if body.startswith(marker):
                body = body[len(marker) :]
                break
        closing = raw.startswith(("</", "<｜/dsml", "<|/dsml", "</dsml")) or body.startswith("/")
        name = body.strip("/ ").split()[0] if body.strip() else ""
        has_container = any(container in name for container in _CONTAINER_NAMES)
        if closing:
            if has_container or self._in_container:
                self._in_container = max(0, self._in_container - 1)
            return self._in_container
        if has_container and not raw.endswith("/>"):
            return self._in_container + 1
        return self._in_container

    def _is_partial_tag_start(self, tail: str) -> bool:
        if len(tail) > 80:
            return False
        for marker in _OPEN_MARKERS:
            if tail.startswith(marker):
                return ">" not in tail
            if marker.startswith(tail):
                return True
        return False


def clean_text(text: str) -> str:
    cleaner = StreamCleaner()
    return cleaner.feed(text) + cleaner.flush()
