"""Stateful sanitizer stripping leaked raw LLM function-call markup."""
from __future__ import annotations

import re

_TAG_RE = re.compile(r"<\s*/?\s*[|｜]?\s*/?\s*DSML\s*[|｜][^>]*>", re.IGNORECASE)
_NAME_RE = re.compile(
    r"^<\s*(/?)\s*[|｜]?\s*(/?)\s*DSML\s*[|｜]\s*(/?)\s*([A-Za-z_]*)",
    re.IGNORECASE,
)
_UNCLOSED_RE = re.compile(
    r"<\s*[|｜]\s*DSML\s*[|｜]\s*(?:function_calls?|tool_calls?|invoke|parameter)\b[^>]*",
    re.IGNORECASE,
)
_ROOT_NAMES = ("function_calls", "function_call", "tool_calls", "tool_call")
_NESTED_NAMES = ("invoke", "parameter")
_TAIL_NAMES = ("function_calls", "function_call", "tool_calls", "tool_call", "invoke", "parameter")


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
            match = _TAG_RE.match(data, index)
            if match:
                self._in_container = self._update_depth(match.group(0))
                index = match.end()
                continue
            unclosed = _UNCLOSED_RE.match(data, index)
            if unclosed:
                self._in_container += 1
                index = unclosed.end()
                continue
            if self._is_partial_tag_start(data[index:]):
                self._hold = data[index:]
                break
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
        found = _NAME_RE.match(tag)
        if not found:
            return self._in_container
        closing = any(part == "/" for part in found.groups()[:3])
        name = (found.group(4) or "").lower()
        is_root = any(name == root for root in _ROOT_NAMES)
        is_nested = any(name == nested for nested in _NESTED_NAMES)
        if closing:
            if is_root or not name:
                self._in_container = 0
            elif is_nested or self._in_container:
                self._in_container = max(0, self._in_container - 1)
            return self._in_container
        if tag.rstrip().endswith("/>"):
            return self._in_container
        if is_root or is_nested:
            return self._in_container + 1
        return self._in_container

    def _is_partial_tag_start(self, tail: str) -> bool:
        if len(tail) > 80 or not tail.startswith("<") or ">" in tail:
            return False
        compact = re.sub(r"\s+", "", tail[1:]).lower().replace("｜", "|")
        if not compact:
            return True
        marker = "|dsml|"
        if marker.startswith(compact):
            return True
        if not compact.startswith(marker):
            return False
        after = compact[len(marker) :]
        if not after:
            return True
        if after.startswith("/"):
            return True
        return any(name.startswith(after) or after.startswith(name) for name in _TAIL_NAMES)


def clean_text(text: str) -> str:
    cleaner = StreamCleaner()
    return cleaner.feed(text) + cleaner.flush()
