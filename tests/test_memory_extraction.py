"""Tests for auto-memory extraction after a run."""
import asyncio
import json
from typing import Any, Dict, List, Optional

from app.memory.extraction import MemoryExtractor, parse_proposals
from app.memory.long_term import SQLiteMemoryStore
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse


class JsonProvider(BaseProvider):
    """Provider that returns canned assistant text and counts calls."""

    default_model = "extract-test"

    def __init__(self, reply: str):
        self.reply = reply
        self.calls = 0

    async def complete(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> ProviderResponse:
        self.calls += 1
        return ProviderResponse(
            message=ProviderMessage(role="assistant", content=self.reply),
            model=self.default_model,
            finish_reason="stop",
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )


def proposals(*rows) -> str:
    return json.dumps({"memories": list(rows)}, ensure_ascii=False)


def test_parse_proposals_tolerates_fences_and_prose():
    fenced = 'Here you go:\n```json\n{"memories": [{"type": "fact", "content": "x"}]}\n```'
    assert parse_proposals(fenced) == [{"type": "fact", "content": "x"}]
    assert parse_proposals('[{"content": "y"}]') == [{"content": "y"}]
    assert parse_proposals("not json at all") == []
    assert parse_proposals(None) == []


def test_extract_saves_deduplicated_auto_memories(tmp_path):
    store = SQLiteMemoryStore(db_path=tmp_path / "memory.db")
    provider = JsonProvider(
        proposals(
            {
                "type": "preference",
                "content": "The user prefers SQLite for small personal projects.",
                "importance": 8,
            },
            {
                "type": "fact",
                "content": "The user deploys the agent on a Lightsail box named dice-lab.",
                "importance": 6,
            },
            {"type": "fact", "content": "short", "importance": 9},
            {"type": "fact", "content": "API key is sk-abcdef123456", "importance": 9},
        )
    )
    extractor = MemoryExtractor(provider=provider, store=store)
    saved = asyncio.run(
        extractor.extract(
            "Remember I prefer SQLite, and I deploy to my Lightsail box dice-lab.",
            "Got it, I will remember both.",
            session_id="s1",
        )
    )
    assert len(saved) == 2
    assert all(item.tags == ["auto"] for item in saved)
    assert all(item.source_session_id == "s1" for item in saved)
    assert saved[0].memory_type == "preference"
    assert saved[0].importance == 8
    assert provider.calls == 1

    again = asyncio.run(
        extractor.extract(
            "Remember I prefer SQLite, and I deploy to my Lightsail box dice-lab.",
            "Got it again.",
            session_id="s1",
        )
    )
    assert again == []
    assert len(store.list_memories()) == 2


def test_extract_skips_trivial_exchanges_without_calling_provider(tmp_path):
    store = SQLiteMemoryStore(db_path=tmp_path / "memory.db")
    provider = JsonProvider(proposals())
    extractor = MemoryExtractor(provider=provider, store=store)

    assert asyncio.run(extractor.extract("hi", "hello!", session_id="s1")) == []
    assert asyncio.run(extractor.extract("", "something long enough", session_id="s1")) == []
    assert provider.calls == 0


def test_extract_accepts_plain_json_without_wrapper(tmp_path):
    store = SQLiteMemoryStore(db_path=tmp_path / "memory.db")
    provider = JsonProvider(
        '```json\n[{"type":"fact","content":"The user works in Bangkok time.",'
        '"importance":5}]\n```'
    )
    extractor = MemoryExtractor(provider=provider, store=store)
    saved = asyncio.run(
        extractor.extract(
            "I always work from Bangkok time.",
            "Understood, Bangkok time it is.",
            session_id="s2",
        )
    )
    assert len(saved) == 1
    assert saved[0].content == "The user works in Bangkok time."
