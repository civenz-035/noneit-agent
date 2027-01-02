"""Thread-safe queue for mid-run steering instructions.

Allows users to inject guidance into an active agent run at step boundaries
without canceling the run.
"""
import asyncio
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class SteerQueueConfig:
    """Configuration limits for the steer queue."""

    max_text_length: int = 2000
    max_queued_items: int = 10


@dataclass
class SteerQueueEntry:
    """A single steering instruction queued for a run."""

    text: str
    created_at: float = field(default_factory=lambda: asyncio.get_event_loop().time())


class SteerQueue:
    """Per-run queue for mid-run steering messages.

    Thread/async-safe operations using a single asyncio.Lock.
    Each run_id has its own list of queued messages.
    """

    def __init__(self, config: SteerQueueConfig = None) -> None:
        """Initialize with optional config."""
        self._config = config or SteerQueueConfig()
        self._queues: Dict[str, List[SteerQueueEntry]] = {}
        self._lock = asyncio.Lock()

    async def enqueue(self, run_id: str, text: str) -> bool:
        """Add a steering instruction to the queue for the given run_id.

        Returns True if enqueued successfully, False if limits exceeded.
        """
        if not text or not text.strip():
            return False

        trimmed = text.strip()[: self._config.max_text_length]

        async with self._lock:
            if run_id not in self._queues:
                self._queues[run_id] = []

            queue = self._queues[run_id]
            if len(queue) >= self._config.max_queued_items:
                return False

            queue.append(SteerQueueEntry(text=trimmed))
            return True

    async def drain(self, run_id: str) -> List[str]:
        """Retrieve and clear all queued messages for the given run_id."""
        async with self._lock:
            queue = self._queues.pop(run_id, None)
            if queue is None:
                return []
            return [entry.text for entry in queue]

    async def clear(self, run_id: str) -> None:
        """Remove all queued messages for the given run_id (cleanup)."""
        async with self._lock:
            self._queues.pop(run_id, None)

    async def has_pending(self, run_id: str) -> bool:
        """Check if there are pending steering messages for the run."""
        async with self._lock:
            queue = self._queues.get(run_id)
            return bool(queue and len(queue) > 0)


# Global singleton instance
_steer_queue: SteerQueue = None


def get_steer_queue() -> SteerQueue:
    """Return the global SteerQueue singleton."""
    global _steer_queue
    if _steer_queue is None:
        _steer_queue = SteerQueue()
    return _steer_queue


__all__ = ["SteerQueue", "SteerQueueConfig", "SteerQueueEntry", "get_steer_queue"]
