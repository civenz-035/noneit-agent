"""Rich terminal markdown rendering (code fences, bullets, headings, inline)."""
from __future__ import annotations

import re
from typing import Any

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED_RE = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


class MarkdownTty:
    """Render markdown for an interactive colour terminal."""

    def __init__(self, renderer: Any) -> None:
        self.r = renderer

    def inline(self, text: str) -> str:
        text = _BOLD_RE.sub(lambda m: self.r.bold(m.group(1)), text)
        return _INLINE_CODE_RE.sub(lambda m: self.r.cyan(m.group(1)), text)

    def plain_inline(self, text: str) -> str:
        text = _BOLD_RE.sub(lambda m: m.group(1), text)
        return _INLINE_CODE_RE.sub(lambda m: m.group(1), text)

    def render(self, text: str) -> str:
        lines: list[str] = []
        lang = ""
        in_code = False
        for raw_line in str(text or "").splitlines():
            stripped = raw_line.strip()
            if stripped.startswith("```"):
                if in_code:
                    lines.append(self.r.dim("  ╰─"))
                    in_code = False
                    lang = ""
                else:
                    lang = stripped[3:].strip()
                    header = f"  ╭─ {lang}" if lang else "  ╭─"
                    lines.append(self.r.dim(header))
                    in_code = True
                continue
            lines.append(
                self._code_line(raw_line) if in_code else self._line(raw_line)
            )
        if in_code:
            lines.append(self.r.dim("  ╰─"))
        return "\n".join(lines)

    def _code_line(self, line: str) -> str:
        return self.r.dim("  │ ") + line

    def _line(self, line: str) -> str:
        match = _HEADING_RE.match(line)
        if match:
            title = match.group(2).strip()
            level = len(match.group(1))
            if level <= 2:
                return self.r.bold(self.r.blue(title))
            return self.r.bold(title)
        bullet = _BULLET_RE.match(line)
        if bullet:
            indent = "  " * (len(bullet.group(1).expandtabs(4)) // 2)
            return f"{indent}{self.r.cyan('•')} {self.inline(bullet.group(2))}"
        ordered = _ORDERED_RE.match(line)
        if ordered:
            indent = "  " * (len(ordered.group(1).expandtabs(4)) // 2)
            marker = self.r.cyan(f"{ordered.group(2)}.")
            return f"{indent}{marker} {self.inline(ordered.group(3))}"
        stripped = line.lstrip()
        if stripped.startswith("> "):
            return self.r.dim("│ " + stripped[2:])
        if stripped.startswith("---") and stripped.strip("-") == "":
            return self.r.dim("─" * 40)
        return self.inline(line)


def render_plain_markdown(text: str) -> str:
    """Strip markdown syntax without styling, matching the original plain output."""
    lines: list[str] = []
    in_code = False
    for raw_line in str(text or "").splitlines():
        if raw_line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            lines.append("    " + raw_line)
            continue
        match = _HEADING_RE.match(raw_line)
        if match:
            lines.append(match.group(2).strip())
            continue
        stripped = raw_line.lstrip()
        if stripped.startswith("> "):
            lines.append(stripped[2:])
            continue
        plain = _BOLD_RE.sub(lambda m: m.group(1), raw_line)
        plain = _INLINE_CODE_RE.sub(lambda m: m.group(1), plain)
        lines.append(plain)
    return "\n".join(lines)
