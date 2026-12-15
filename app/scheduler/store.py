"""SQLite-backed scheduler job store with idempotent run slots."""
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.config import get_settings
from app.scheduler.models import JobCreate, ScheduleJob, utc_now_iso

_JOB_FIELDS = (
    "id", "name", "prompt", "cron", "interval_seconds", "one_shot", "enabled",
    "channel", "recipient", "session_id", "max_steps", "created_at", "updated_at",
    "last_run_at", "last_status", "last_error", "next_run_at",
)


def _row_to_job(row: sqlite3.Row) -> ScheduleJob:
    data: Dict[str, Any] = {field: row[field] for field in _JOB_FIELDS}
    data["enabled"] = bool(data["enabled"])
    data["one_shot"] = bool(data["one_shot"])
    return ScheduleJob(**data)


class SQLiteJobStore:
    """Persists scheduled jobs and their run history."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        settings = get_settings()
        self.db_path = Path(db_path) if db_path else settings.scheduler_db_path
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
                CREATE TABLE IF NOT EXISTS scheduler_jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    cron TEXT,
                    interval_seconds INTEGER,
                    one_shot INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    channel TEXT,
                    recipient TEXT,
                    session_id TEXT,
                    max_steps INTEGER NOT NULL DEFAULT 6,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_run_at TEXT,
                    last_status TEXT,
                    last_error TEXT,
                    next_run_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scheduler_runs (
                    job_id TEXT NOT NULL,
                    slot TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    answer TEXT,
                    error TEXT,
                    trace_id TEXT,
                    PRIMARY KEY (job_id, slot)
                )
                """
            )

            existing = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(scheduler_jobs)").fetchall()
            }
            if "one_shot" not in existing:
                conn.execute(
                    "ALTER TABLE scheduler_jobs ADD COLUMN one_shot INTEGER NOT NULL DEFAULT 0"
                )

    def add(self, payload: JobCreate, *, next_run_at: Optional[str] = None) -> ScheduleJob:
        now = utc_now_iso()
        job_id = uuid4().hex
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scheduler_jobs (
                    id, name, prompt, cron, interval_seconds, one_shot, enabled,
                    channel, recipient, session_id, max_steps, created_at,
                    updated_at, next_run_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    payload.name,
                    payload.prompt,
                    payload.cron,
                    payload.interval_seconds,
                    int(payload.one_shot),
                    int(payload.enabled),
                    payload.channel,
                    payload.recipient,
                    payload.session_id,
                    payload.max_steps,
                    now,
                    now,
                    next_run_at,
                ),
            )
        return self.get(job_id)  # type: ignore[return-value]

    def get(self, job_id: str) -> Optional[ScheduleJob]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM scheduler_jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return _row_to_job(row) if row else None

    def list_jobs(self, enabled_only: bool = False) -> List[ScheduleJob]:
        query = "SELECT * FROM scheduler_jobs"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY name COLLATE NOCASE, created_at"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [_row_to_job(row) for row in rows]

    def update(
        self,
        job_id: str,
        changes: Dict[str, Any],
        *,
        next_run_at: Optional[str] = None,
        clear_next_run: bool = False,
    ) -> Optional[ScheduleJob]:
        allowed = {
            "name", "prompt", "cron", "interval_seconds", "enabled", "channel",
            "recipient", "session_id", "max_steps",
        }
        assignments = []
        values: List[Any] = []
        for key, value in changes.items():
            if key not in allowed:
                continue
            assignments.append(f"{key} = ?")
            values.append(int(value) if key == "enabled" else value)
        if next_run_at is not None:
            assignments.append("next_run_at = ?")
            values.append(next_run_at)
        elif clear_next_run:
            assignments.append("next_run_at = NULL")
        if not assignments:
            return self.get(job_id)
        assignments.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(job_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE scheduler_jobs SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
        return self.get(job_id)

    def delete(self, job_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM scheduler_jobs WHERE id = ?", (job_id,))
        return cursor.rowcount > 0

    def due(self, now_iso: str) -> List[ScheduleJob]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM scheduler_jobs
                WHERE enabled = 1 AND next_run_at IS NOT NULL AND next_run_at <= ?
                ORDER BY next_run_at
                """,
                (now_iso,),
            ).fetchall()
        return [_row_to_job(row) for row in rows]

    def claim_slot(self, job_id: str, slot: str) -> bool:
        """Return True only for the first caller for this job+slot (idempotency)."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO scheduler_runs (job_id, slot, started_at, status)
                VALUES (?, ?, ?, 'running')
                """,
                (job_id, slot, utc_now_iso()),
            )
        return cursor.rowcount > 0

    def finish_run(
        self,
        job_id: str,
        slot: str,
        *,
        status: str,
        answer: Optional[str] = None,
        error: Optional[str] = None,
        trace_id: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE scheduler_runs
                SET finished_at = ?, status = ?, answer = ?, error = ?, trace_id = ?
                WHERE job_id = ? AND slot = ?
                """,
                (
                    utc_now_iso(),
                    status,
                    answer,
                    error,
                    trace_id,
                    job_id,
                    slot,
                ),
            )

    def set_state(
        self,
        job_id: str,
        *,
        last_run_at: str,
        last_status: str,
        last_error: Optional[str],
        next_run_at: Optional[str],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE scheduler_jobs
                SET last_run_at = ?, last_status = ?, last_error = ?,
                    next_run_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (last_run_at, last_status, last_error, next_run_at, utc_now_iso(), job_id),
            )

    def recent_runs(self, job_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT slot, started_at, finished_at, status, answer, error, trace_id
                FROM scheduler_runs WHERE job_id = ?
                ORDER BY started_at DESC LIMIT ?
                """,
                (job_id, max(1, min(200, int(limit)))),
            ).fetchall()
        return [dict(row) for row in rows]
