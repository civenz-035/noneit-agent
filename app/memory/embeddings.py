"""Embedding clients and a SQLite vector index for long-term memory.

The default embedder is a deterministic, offline hashing embedder so hybrid
search works without an embeddings endpoint. Setting EMBEDDINGS_MODEL switches
to an OpenAI-compatible POST {base}/embeddings call, with the hashing embedder
still used as a fallback when the endpoint fails.
"""
import hashlib
import math
import re
import sqlite3
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Set, Tuple

import httpx

from app.config import get_settings

HASH_DIM = 256
_WORD = re.compile(r"[a-z0-9_]+")
_SPACE = re.compile(r"\s+")


def _bucket(token: str) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).hexdigest()
    return int(digest, 16) % HASH_DIM


class HashingEmbedder:
    """Offline fallback embedder: hashed words plus character trigrams."""

    name = "hash-v1"
    dim = HASH_DIM

    async def embed(self, text: str) -> List[float]:
        vector = [0.0] * self.dim
        lowered = (text or "").lower()
        for token in _WORD.findall(lowered):
            vector[_bucket(token)] += 1.0
        compact = _SPACE.sub(" ", lowered)
        for index in range(max(0, len(compact) - 2)):
            vector[_bucket("3:" + compact[index : index + 3])] += 0.5
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class RemoteEmbedder:
    """OpenAI-compatible embeddings client; the model name identifies it."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: Optional[str] = None,
        timeout_sec: float = 20.0,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_sec = timeout_sec
        self.transport = transport

    @property
    def name(self) -> str:
        return self.model

    async def embed(self, text: str) -> List[float]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        async with httpx.AsyncClient(
            timeout=self.timeout_sec, transport=self.transport
        ) as client:
            response = await client.post(
                f"{self.base_url}/embeddings",
                json={"model": self.model, "input": text},
                headers=headers,
            )
            response.raise_for_status()
            payload = response.json()
        vector = payload["data"][0]["embedding"]
        if not isinstance(vector, list) or not vector:
            raise ValueError("embeddings endpoint returned no vector")
        return [float(value) for value in vector]


def build_embedder(transport: Optional[httpx.BaseTransport] = None):
    """Return the configured embedder, or the offline hashing fallback."""
    settings = get_settings()
    if settings.embeddings_model:
        return RemoteEmbedder(
            base_url=settings.embeddings_base_url or settings.model_base_url,
            model=settings.embeddings_model,
            api_key=settings.model_api_key,
            timeout_sec=settings.embeddings_timeout_sec,
            transport=transport,
        )
    return HashingEmbedder()


class EmbeddingIndex:
    """Stores one float32 vector per memory id in the memory SQLite database."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else get_settings().memory_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=10.0)
        connection.row_factory = sqlite3.Row
        return connection

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_embeddings (
                    memory_id TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    dim INTEGER NOT NULL,
                    vector BLOB NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _pack(vector: List[float]) -> bytes:
        return struct.pack(f"<{len(vector)}f", *vector)

    @staticmethod
    def _unpack(blob: bytes) -> List[float]:
        count = len(blob) // 4
        return list(struct.unpack(f"<{count}f", blob))

    def upsert(self, memory_id: str, vector: List[float], model: str) -> None:
        if not vector:
            raise ValueError("refusing to store an empty vector")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_embeddings (memory_id, model, dim, vector, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    model = excluded.model,
                    dim = excluded.dim,
                    vector = excluded.vector,
                    updated_at = excluded.updated_at
                """,
                (
                    memory_id,
                    model,
                    len(vector),
                    self._pack(vector),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def get(self, memory_id: str) -> Optional[List[float]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT vector FROM memory_embeddings WHERE memory_id = ?", (memory_id,)
            ).fetchone()
        return self._unpack(row["vector"]) if row else None

    def ids(self) -> Set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT memory_id FROM memory_embeddings").fetchall()
        return {row["memory_id"] for row in rows}

    def vectors(self) -> List[Tuple[str, List[float]]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT memory_id, vector FROM memory_embeddings"
            ).fetchall()
        return [(row["memory_id"], self._unpack(row["vector"])) for row in rows]

    def delete(self, memory_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM memory_embeddings WHERE memory_id = ?", (memory_id,)
            )

    def stats(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count, COALESCE(AVG(dim), 0) AS dim FROM memory_embeddings"
            ).fetchone()
        return {"count": int(row["count"]), "dim": int(row["dim"] or 0)}


def cosine(left: List[float], right: List[float]) -> float:
    """Cosine similarity; 0.0 when the vectors cannot be compared."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)
