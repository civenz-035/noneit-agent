"""Hybrid memory search: FTS5 keywords fused with vector similarity via RRF."""
from typing import Dict, List, Optional

from app.memory.embeddings import (
    EmbeddingIndex,
    build_embedder,
    cosine,
)
from app.memory.long_term import MemoryItem, SQLiteMemoryStore

RRF_K = 60


class HybridMemorySearch:
    """Recall memories by keyword *and* meaning, then fuse both rankings (RRF).

    FTS5 supplies exact terms (names, ids, Thai keywords); the vector side
    supplies paraphrases. Reciprocal rank fusion keeps both usable without
    score normalisation: score = w_fts/(k+rank_fts) + w_vec/(k+rank_vec).
    """

    def __init__(
        self,
        store: SQLiteMemoryStore,
        embedder=None,
        index: Optional[EmbeddingIndex] = None,
        fts_weight: float = 0.6,
        vector_weight: float = 0.4,
    ) -> None:
        self.store = store
        self.embedder = embedder or build_embedder()
        self.index = index or EmbeddingIndex(store.db_path)
        self.fts_weight = fts_weight
        self.vector_weight = vector_weight
        self._backfilled = False

    async def _embed(self, text: str) -> Optional[List[float]]:
        try:
            vector = await self.embedder.embed(text)
        except Exception:
            return None
        return vector or None

    async def index_missing(self, limit: int = 200) -> int:
        """Embed memories that have no vector yet; returns how many were added."""
        indexed = self.index.ids()
        missing = [item for item in self.store.list_memories() if item.id not in indexed]
        added = 0
        for item in missing[:limit]:
            vector = await self._embed(item.content)
            if vector:
                self.index.upsert(item.id, vector, self.embedder.name)
                added += 1
        return added

    async def search(
        self,
        query: str,
        limit: int = 5,
        memory_type: Optional[str] = None,
        backfill: bool = True,
    ) -> List[MemoryItem]:
        """Return fused results; falls back to FTS alone if embedding fails."""
        query = (query or "").strip()
        if not query:
            return []
        safe_limit = max(1, min(50, int(limit)))
        keyword_hits = self.store.search(query, limit=safe_limit * 2, memory_type=memory_type)
        if backfill and not self._backfilled:
            await self.index_missing(limit=100)
            self._backfilled = True

        query_vector = await self._embed(query)
        vector_hits = self._rank_vectors(query_vector) if query_vector else []

        scores: Dict[str, float] = {}
        items: Dict[str, MemoryItem] = {}
        for rank, item in enumerate(keyword_hits):
            scores[item.id] = scores.get(item.id, 0.0) + self.fts_weight / (RRF_K + rank + 1)
            items[item.id] = item
        for rank, (memory_id, similarity) in enumerate(vector_hits):
            if memory_id in items:
                item = items[memory_id]
            else:
                item = self.store.get(memory_id)
                if item is None:
                    continue
            if memory_type is not None and item.memory_type != memory_type:
                continue
            items[item.id] = item
            scores[item.id] = scores.get(item.id, 0.0) + self.vector_weight / (
                RRF_K + rank + 1
            )
            # Keep the similarity visible for debugging without changing rank order.
            _ = similarity
        ordered = sorted(
            scores.items(),
            key=lambda pair: (pair[1], items[pair[0]].importance, items[pair[0]].updated_at),
            reverse=True,
        )
        return [items[memory_id] for memory_id, _score in ordered[:safe_limit]]

    def _rank_vectors(self, query_vector: Optional[List[float]]) -> List[tuple]:
        if not query_vector:
            return []
        scored = [
            (memory_id, cosine(query_vector, vector))
            for memory_id, vector in self.index.vectors()
        ]
        scored = [pair for pair in scored if pair[1] > 0.0]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:100]
