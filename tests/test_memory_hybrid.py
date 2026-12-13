"""Tests for semantic memory: embedders, vector index and hybrid RRF search."""
import asyncio
import math
from typing import List

import pytest

from app.memory.embeddings import EmbeddingIndex, HashingEmbedder, cosine
from app.memory.hybrid import HybridMemorySearch
from app.memory.long_term import SQLiteMemoryStore


class FixedEmbedder:
    """Deterministic embedder: maps known texts to hand-picked vectors."""

    name = "fixed"

    def __init__(self, mapping, default=(0.0, 0.0, 1.0)):
        self.mapping = mapping
        self.default = list(default)
        self.calls = 0

    async def embed(self, text: str) -> List[float]:
        self.calls += 1
        return list(self.mapping.get(text, self.default))


class BrokenEmbedder:
    name = "broken"

    async def embed(self, text: str) -> List[float]:
        raise RuntimeError("embedding endpoint down")


def make_store(tmp_path):
    return SQLiteMemoryStore(db_path=tmp_path / "memory.db")


def test_hashing_embedder_is_normalised_and_lexical():
    embedder = HashingEmbedder()
    a = asyncio.run(embedder.embed("deployment server runs on dice-lab"))
    b = asyncio.run(embedder.embed("deploying the server on dice-lab"))
    c = asyncio.run(embedder.embed("tomorrow afternoon meeting"))
    assert math.isclose(sum(v * v for v in a), 1.0, rel_tol=1e-6)
    assert cosine(a, b) > cosine(a, c)


def test_embedding_index_roundtrip(tmp_path):
    index = EmbeddingIndex(tmp_path / "memory.db")
    index.upsert("m1", [0.1, 0.2, 0.3], "fixed")
    index.upsert("m2", [1.0, 0.0, 0.0], "fixed")
    assert index.ids() == {"m1", "m2"}
    assert index.get("m1") == pytest.approx([0.1, 0.2, 0.3], rel=1e-6)
    assert index.stats()["count"] == 2

    reopened = EmbeddingIndex(tmp_path / "memory.db")
    assert reopened.get("m2") == pytest.approx([1.0, 0.0, 0.0], rel=1e-6)

    index.delete("m1")
    assert index.ids() == {"m2"}


def test_hybrid_finds_paraphrase_that_fts_misses(tmp_path):
    store = make_store(tmp_path)
    target = store.add(
        content="The Lightsail box in Tokyo hosts the agent.", memory_type="fact"
    )
    store.add(content="My favourite editor is Neovim.", memory_type="preference")

    query = "where do I host my assistant"
    keyword_only = store.search(query, limit=5)
    assert target.id not in {item.id for item in keyword_only}

    searcher = HybridMemorySearch(
        store, embedder=FixedEmbedder({query: [1.0, 0.0, 0.0]})
    )
    searcher.index.upsert(target.id, [1.0, 0.0, 0.0], "fixed")
    results = asyncio.run(searcher.search(query, limit=3, backfill=False))
    ids = [item.id for item in results]
    assert target.id in ids and ids.index(target.id) <= 1

    keyword_only_search = HybridMemorySearch(store, embedder=BrokenEmbedder())
    fallback_ids = [
        item.id
        for item in asyncio.run(
            keyword_only_search.search(query, limit=3, backfill=False)
        )
    ]
    assert target.id not in fallback_ids


def test_rrf_prefers_items_found_by_both_signals(tmp_path):
    store = make_store(tmp_path)
    both = store.add(content="alpha beta gamma delta app", memory_type="fact")
    lexical = store.add(content="alpha beta gamma epsilon app", memory_type="fact")
    vector_only = store.add(content="omega omega omega omega", memory_type="fact")

    searcher = HybridMemorySearch(
        store, embedder=FixedEmbedder({"alpha beta": [0.0, 1.0, 0.0]})
    )
    # Pretend the vector index ranks vector_only first, then `both`.
    searcher.index.upsert(vector_only.id, [0.0, 1.0, 0.0], "fixed")
    searcher.index.upsert(both.id, [0.0, 1.0, 0.0], "fixed")
    searcher.index.upsert(lexical.id, [1.0, 0.0, 0.0], "fixed")

    results = asyncio.run(searcher.search("alpha beta", limit=3, backfill=False))
    ids = [item.id for item in results]
    assert both.id in ids
    assert ids.index(both.id) <= ids.index(vector_only.id)
    assert lexical.id in ids


def test_search_filters_by_memory_type(tmp_path):
    store = make_store(tmp_path)
    preference = store.add(content="prefers dark mode interfaces", memory_type="preference")
    store.add(content="dark mode was discussed in a meeting", memory_type="episodic")
    searcher = HybridMemorySearch(store)
    results = asyncio.run(searcher.search("dark mode", limit=5, memory_type="preference"))
    assert [item.id for item in results] == [preference.id]


def test_backfill_indexes_existing_memories(tmp_path):
    store = make_store(tmp_path)
    store.add(content="one fact about SQLite backups", memory_type="fact")
    store.add(content="another fact about SQLite indexes", memory_type="fact")
    searcher = HybridMemorySearch(store, embedder=FixedEmbedder({}, default=(1, 0, 0)))
    added = asyncio.run(searcher.index_missing())
    assert added == 2
    assert len(searcher.index.ids()) == 2
    assert asyncio.run(searcher.index_missing()) == 0


def test_broken_embedder_falls_back_to_keywords(tmp_path):
    store = make_store(tmp_path)
    item = store.add(content="SQLite backups run every night", memory_type="fact")
    searcher = HybridMemorySearch(store, embedder=BrokenEmbedder())
    results = asyncio.run(searcher.search("SQLite backups", limit=3))
    assert [result.id for result in results] == [item.id]
