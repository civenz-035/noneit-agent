"""Turn an agent answer into text a speech engine can read out loud."""
from __future__ import annotations

import re

_CODE_FENCE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE = re.compile(r"`([^`]*)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?:https?://|www\.)[^\s\u0E00-\u0E7F]+", re.IGNORECASE)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_QUOTE = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
_BULLET = re.compile(r"^\s{0,3}[-*+]\s+", re.MULTILINE)
_NUMBERED = re.compile(r"^\s{0,3}\d+[.)]\s+", re.MULTILINE)
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", re.MULTILINE)
_TABLE_PIPE = re.compile(r"\s*\|\s*")
_BOLD = re.compile(r"(\*\*|__)(.*?)\1")
_ITALIC = re.compile(r"(\*|_)(.*?)\1")
_STRIKE = re.compile(r"~~(.*?)~~")
_RULE = re.compile(r"^\s*[-*_]{3,}\s*$", re.MULTILINE)
_EMOJI = re.compile(
    "[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f1e6-\U0001f1ff\u2b00-\u2bff\ufe0f\u200d]+"
)
_SPACES = re.compile(r"[ \t]+")


def text_for_speech(text: str) -> str:
    """Strip markdown, URLs and emoji so the result reads well aloud."""
    if not text:
        return ""
    clean = str(text)
    clean = _CODE_FENCE.sub(" ", clean)
    clean = _INLINE_CODE.sub(r"\1", clean)
    clean = _IMAGE.sub(r"\1", clean)
    clean = _LINK.sub(r"\1", clean)
    clean = _URL.sub(" ", clean)
    clean = _HEADING.sub("", clean)
    clean = _QUOTE.sub("", clean)
    clean = _BULLET.sub("", clean)
    clean = _NUMBERED.sub("", clean)
    clean = _TABLE_RULE.sub(" ", clean)
    clean = _TABLE_PIPE.sub(" ", clean)
    clean = _BOLD.sub(r"\2", clean)
    clean = _ITALIC.sub(r"\2", clean)
    clean = _STRIKE.sub(r"\1", clean)
    clean = _RULE.sub(" ", clean)
    clean = _EMOJI.sub("", clean)
    clean = _SPACES.sub(" ", clean)
    lines = [line.strip() for line in clean.splitlines()]
    return "\n".join(line for line in lines if line).strip()
