"""SQLite-backed session store for persistent multi-turn agent memory."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional
from app.config import get_settings

WORKSPACE_SETTING_KEY = "workspace_target"
TITLE_SETTING_KEY = "title"


def _parse_workspace_json(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    """Parse a stored ``workspace_target`` JSON string into a normalized dict."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    kind = str(data.get("kind") or "").strip().lower()
    root = str(data.get("root") or "").strip()
    node = str(data.get("node") or "").strip() or None
    if kind not in ("local", "ssh") or not root:
        return None
    if kind == "ssh" and not node:
        return None
    display_uri = f"ssh://{node}:{root}" if kind == "ssh" else root
    return {"kind": kind, "node": node, "root": root, "display_uri": display_uri}


class SQLiteSessionStore:
    """Persist and retrieve OpenAI-compatible conversation history per session_id."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else get_settings().sessions_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT,
                    tool_calls_json TEXT,
                    tool_call_id TEXT,
                    name TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_session_seq
                ON messages(session_id, seq);

                CREATE TABLE IF NOT EXISTS session_models (
                    session_id TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_settings (
                    session_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (session_id, key)
                );
                """
            )

    def get_history(self, session_id: str) -> List[Dict[str, Any]]:
        """Load ordered conversation history for a session."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, content, tool_calls_json, tool_call_id, name
                FROM messages
                WHERE session_id = ?
                ORDER BY seq ASC, id ASC
                """,
                (session_id,),
            ).fetchall()

        history: List[Dict[str, Any]] = []
        for row in rows:
            msg: Dict[str, Any] = {"role": row["role"]}
            if row["content"] is not None:
                msg["content"] = row["content"]
            if row["tool_calls_json"]:
                msg["tool_calls"] = json.loads(row["tool_calls_json"])
            if row["tool_call_id"] is not None:
                msg["tool_call_id"] = row["tool_call_id"]
            if row["name"] is not None:
                msg["name"] = row["name"]
            history.append(msg)
        return history

    def ensure_session(self, session_id: str) -> None:
        """Create an empty session row if it does not exist yet."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, created_at, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO NOTHING
                """,
                (session_id, now, now),
            )

    def session_exists(self, session_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ? LIMIT 1",
                (session_id,),
            ).fetchone()
        return row is not None

    def append_messages(
        self, session_id: str, messages: List[Dict[str, Any]]
    ) -> None:
        """Append new messages to a session, creating the session if needed."""
        if not messages:
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, created_at, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (session_id, now, now),
            )
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM messages WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            next_seq = (row["max_seq"] if row else 0) + 1

            for offset, msg in enumerate(messages):
                tool_calls = msg.get("tool_calls")
                conn.execute(
                    """
                    INSERT INTO messages (
                        session_id, seq, role, content, tool_calls_json,
                        tool_call_id, name, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        next_seq + offset,
                        msg["role"],
                        msg.get("content"),
                        json.dumps(tool_calls) if tool_calls else None,
                        msg.get("tool_call_id"),
                        msg.get("name"),
                        now,
                    ),
                )

    def list_sessions(self) -> List[Dict[str, Any]]:
        """List all sessions with message counts, timestamps, and workspace binding."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.session_id, s.created_at, s.updated_at,
                       COUNT(m.id) AS message_count,
                       ws.value AS workspace_json,
                       tt.value AS custom_title
                FROM sessions s
                LEFT JOIN messages m ON s.session_id = m.session_id
                LEFT JOIN session_settings ws
                  ON s.session_id = ws.session_id AND ws.key = ?
                LEFT JOIN session_settings tt
                  ON s.session_id = tt.session_id AND tt.key = ?
                GROUP BY s.session_id
                ORDER BY s.updated_at DESC
                """,
                (WORKSPACE_SETTING_KEY, TITLE_SETTING_KEY),
            ).fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw_ws = item.pop("workspace_json", None)
            item["workspace"] = _parse_workspace_json(raw_ws)
            item["custom_title"] = item.get("custom_title") or ""
            results.append(item)
        return results

    def clear_session(self, session_id: str) -> bool:
        """Delete a session, its messages, and its per-session settings/model."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM session_settings WHERE session_id = ?", (session_id,)
            )
            conn.execute(
                "DELETE FROM session_models WHERE session_id = ?", (session_id,)
            )
            cur = conn.execute(
                "DELETE FROM sessions WHERE session_id = ?", (session_id,)
            )
            return cur.rowcount > 0

    def get_session_setting(self, session_id: str, key: str) -> Optional[str]:
        """Return a per-session setting value, or None when unset."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM session_settings WHERE session_id = ? AND key = ?",
                (session_id, key),
            ).fetchone()
        return str(row["value"]) if row else None

    def set_session_setting(self, session_id: str, key: str, value: str) -> None:
        """Persist a per-session setting; an empty value clears it."""
        with self._connect() as conn:
            if not value:
                conn.execute(
                    "DELETE FROM session_settings WHERE session_id = ? AND key = ?",
                    (session_id, key),
                )
                return
            conn.execute(
                """
                INSERT INTO session_settings (session_id, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (session_id, key, value, datetime.now(timezone.utc).isoformat()),
            )

    def get_session_title(self, session_id: str) -> str:
        """Return the operator-set session title, or an empty string when unset."""
        return (self.get_session_setting(session_id, TITLE_SETTING_KEY) or "").strip()

    def set_session_title(self, session_id: str, title: Optional[str]) -> None:
        """Persist or clear an operator-visible session title."""
        self.ensure_session(session_id)
        self.set_session_setting(session_id, TITLE_SETTING_KEY, (title or "").strip())

    def get_session_workspace(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Return the per-session workspace binding dict, or None when unset."""
        raw = self.get_session_setting(session_id, WORKSPACE_SETTING_KEY)
        return _parse_workspace_json(raw)

    def set_session_workspace(
        self, session_id: str, target_dict: Dict[str, Any]
    ) -> None:
        """Persist a per-session ``WorkspaceTarget`` dict, ensuring the session exists."""
        kind = str(target_dict.get("kind") or "").strip().lower()
        root = str(target_dict.get("root") or "").strip()
        node = str(target_dict.get("node") or "").strip() or None
        if kind not in ("local", "ssh") or not root:
            raise ValueError("workspace target requires valid kind ('local'|'ssh') and root")
        if kind == "ssh" and not node:
            raise ValueError("ssh workspace target requires a node name")
        self.ensure_session(session_id)
        payload = json.dumps(
            {"kind": kind, "node": node, "root": root},
            separators=(",", ":"),
        )
        self.set_session_setting(session_id, WORKSPACE_SETTING_KEY, payload)

    def delete_session_workspace(self, session_id: str) -> None:
        """Clear any custom workspace binding for a session."""
        self.set_session_setting(session_id, WORKSPACE_SETTING_KEY, "")

    def get_session_model(self, session_id: str) -> Optional[str]:
        """Return the per-session model override, or None if using default."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT model FROM session_models WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return str(row["model"]) if row else None

    def set_session_model(self, session_id: str, model: Optional[str]) -> None:
        """Persist or clear a per-session model override."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            if not model or not model.strip():
                conn.execute(
                    "DELETE FROM session_models WHERE session_id = ?",
                    (session_id,),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO session_models (session_id, model, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        model = excluded.model,
                        updated_at = excluded.updated_at
                    """,
                    (session_id, model.strip(), now),
                )
