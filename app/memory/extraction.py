"""Auto-memory extraction: turn a finished exchange into a few durable facts.

One cheap model call reads the last user/assistant turn and proposes at most a
handful of long-term memories. Proposals are validated, secret-checked and
deduplicated against what the store already knows before being saved.
"""
import json
import re
from typing import Any, Dict, List, Optional

from app.memory.long_term import MemoryItem, SQLiteMemoryStore
from app.providers.base import BaseProvider

EXTRACTION_PROMPT = """You maintain the long-term memory of a personal assistant.
Read the exchange and extract only durable facts worth remembering next week:
stable preferences, identity facts, ongoing projects, explicit "remember this"
requests, and decisions with their reasons.

Rules:
- Skip small talk, one-off questions, calculations and anything the assistant merely explained.
- Never store secrets, credentials, tokens, passwords or API keys.
- Write each memory as one short standalone sentence in the user's language.
- type is "fact", "preference" or "episodic"; importance is 1-10 (5 = useful, 9 = critical).
- Return at most 3 memories. If nothing is worth keeping, return {"memories": []}.

Return only JSON: {"memories": [{"type": "fact", "content": "...", "importance": 6}]}"""

_ALLOWED_TYPES = {"fact", "preference", "episodic"}
_SECRET = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|bearer\s+[a-z0-9]|sk-[a-z0-9]{8})", re.I
)
_TRIVIAL = {"ok", "okay", "thanks", "thank you", "yes", "no", "hi", "hello"}


def _normalise(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\u0e00-\u0e7f\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_proposals(raw: Optional[str]) -> List[Dict[str, Any]]:
    """Parse the model's JSON reply, tolerating fences and surrounding prose."""
    text = (raw or "").strip()
    if not text:
        return []
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    payload: Any = None
    for candidate in _json_candidates(text):
        try:
            payload = json.loads(candidate)
            break
        except json.JSONDecodeError:
            continue
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        rows = payload.get("memories", [])
    else:
        return []
    return [row for row in rows if isinstance(row, dict)]


def _json_candidates(text: str) -> List[str]:
    """Whole text first, then the outermost [...] or {...} span."""
    candidates = [text]
    for opener, closer in (("[", "]"), ("{", "}")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            candidates.append(text[start : end + 1])
    return candidates


def _clean_proposal(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    content = str(row.get("content", "")).strip()
    if len(content) < 8 or len(content) > 500:
        return None
    if _normalise(content) in _TRIVIAL or _SECRET.search(content):
        return None
    memory_type = str(row.get("type", "fact")).strip().lower()
    if memory_type not in _ALLOWED_TYPES:
        memory_type = "fact"
    try:
        importance = int(row.get("importance", 5))
    except (TypeError, ValueError):
        importance = 5
    return {
        "content": content,
        "memory_type": memory_type,
        "importance": max(1, min(10, importance)),
    }


class MemoryExtractor:
    """Ask the model for durable facts, then save the non-duplicates."""

    def __init__(
        self,
        provider: BaseProvider,
        store: SQLiteMemoryStore,
        max_items: int = 3,
        timeout_sec: float = 20.0,
    ) -> None:
        self.provider = provider
        self.store = store
        self.max_items = max_items
        self.timeout_sec = timeout_sec

    async def extract(
        self,
        user_message: str,
        assistant_answer: str,
        session_id: Optional[str] = None,
    ) -> List[MemoryItem]:
        user_message = (user_message or "").strip()
        assistant_answer = (assistant_answer or "").strip()
        if len(user_message) < 8 or len(assistant_answer) < 12:
            return []
        transcript = (
            f"User: {user_message[:2000]}\n"
            f"Assistant: {assistant_answer[:4000]}"
        )
        response = await self.provider.complete(
            messages=[
                {"role": "system", "content": EXTRACTION_PROMPT},
                {"role": "user", "content": transcript},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        content = response.message.content if response.message else ""
        proposals = [
            cleaned
            for cleaned in (_clean_proposal(row) for row in parse_proposals(content))
            if cleaned
        ]
        existing = [_normalise(item.content) for item in self.store.list_memories()]
        saved: List[MemoryItem] = []
        for proposal in proposals:
            if len(saved) >= self.max_items:
                break
            norm = _normalise(proposal["content"])
            if not norm or self._is_known(norm, existing):
                continue
            saved.append(
                self.store.add(
                    content=proposal["content"],
                    memory_type=proposal["memory_type"],
                    tags=["auto"],
                    source_session_id=session_id,
                    importance=proposal["importance"],
                )
            )
            existing.append(norm)
        return saved

    @staticmethod
    def _is_known(norm: str, existing: List[str]) -> bool:
        for known in existing:
            if not known:
                continue
            if known == norm:
                return True
            if len(norm) >= 24 and len(known) >= 24 and (norm in known or known in norm):
                return True
        return False
