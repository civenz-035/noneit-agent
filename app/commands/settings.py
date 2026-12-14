"""Slash command handlers for /thinking, /settings and /set."""
from typing import Dict, List, Optional

from app.config import get_settings
from app.memory import SQLiteSessionStore
from app.settings_store import (
    CATALOG,
    THINKING_LEVELS,
    clear_override,
    describe_settings,
    load_overrides,
    parse_value,
    set_override,
)

THINKING_SESSION_KEY = "thinking"


def resolve_thinking_level(session_id: Optional[str] = None) -> str:
    """Session override wins, then the THINKING_MODE setting, then off."""
    if session_id:
        stored = SQLiteSessionStore().get_session_setting(
            session_id, THINKING_SESSION_KEY
        )
        if stored in THINKING_LEVELS:
            return stored
    cfg = get_settings()
    return cfg.thinking_mode if cfg.thinking_mode in THINKING_LEVELS else "off"


def thinking_effort(level: str) -> Optional[str]:
    """`reasoning_effort` value for the provider payload; None = don't send."""
    return None if level == "off" else level


def handle_thinking_command(
    args: str,
    session_id: str,
    active_level: Optional[str] = None,
) -> str:
    """Show or set the thinking level for this session."""
    level = (active_level if active_level is not None else resolve_thinking_level(session_id))
    raw = args.strip().lower()
    if not raw:
        return (
            f"Thinking: `{level}`\n"
            "ตั้งค่า: `/thinking off|low|medium|high`, `/thinking default` = ตาม THINKING_MODE"
        )
    if raw == "default":
        SQLiteSessionStore().set_session_setting(session_id, THINKING_SESSION_KEY, "")
        default = get_settings().thinking_mode
        return f"Thinking กลับเป็นค่า default: `{default}`"
    if raw not in THINKING_LEVELS:
        return f"ระดับไม่ถูกต้อง: {raw}. ใช้ off, low, medium หรือ high"
    SQLiteSessionStore().set_session_setting(session_id, THINKING_SESSION_KEY, raw)
    note = {
        "off": "ไม่ส่ง reasoning_effort",
        "low": "ส่ง reasoning_effort=low",
        "medium": "ส่ง reasoning_effort=medium",
        "high": "ส่ง reasoning_effort=high",
    }[raw]
    hint = (
        "\nโน้ต: thinking กิน token ด้วย — ถ้าคำตอบว่างให้เพิ่ม max_tokens (เช่น 512+)"
        if raw != "off"
        else ""
    )
    return f"Thinking ของ session นี้: `{raw}` ({note}){hint}"


def handle_settings_command(args: str = "") -> str:
    """List every configurable setting with its current value and source."""
    cfg = get_settings()
    overrides = load_overrides()
    rows = describe_settings(cfg, overrides)
    query = args.strip().upper()
    if query:
        rows = [
            r
            for r in rows
            if query in r["key"] or query in r["group"].upper() or query in r["help"].upper()
        ]
        if not rows:
            return f"ไม่พบคีย์ที่ตรงกับ `{query}`"
    grouped: Dict[str, List[Dict[str, object]]] = {}
    for row in rows:
        grouped.setdefault(str(row["group"]), []).append(row)
    lines = ["**การตั้งค่าปัจจุบัน** (`/set <KEY> <value>`, `/set <KEY> reset`)"]
    for group, items in grouped.items():
        lines.append(f"\n*{group}*")
        for item in items:
            badge = ""
            if item["source"] == "override":
                badge = " [override]"
            elif item["restart"]:
                badge = " [restart]"
            lines.append(f"- `{item['key']}` = {item['value']}{badge}")
    return "\n".join(lines)


def handle_set_command(args: str) -> str:
    """Set one setting globally (persisted override) or reset it to env."""
    parts = args.strip().split(None, 1)
    if not parts:
        return (
            "ใช้: `/set <KEY> <value>` หรือ `/set <KEY> reset`\n"
            "ดูรายการทั้งหมด: `/settings`"
        )
    key = parts[0].strip().upper()
    value = parts[1].strip() if len(parts) > 1 else ""
    spec = next((s for s in CATALOG if s.env == key), None)
    if spec is None:
        return f"ไม่รู้จักคีย์ `{key}`. ดูรายการได้ที่ `/settings`"
    if spec.restart:
        return (
            f"`{key}` ต้องแก้ใน `.env` แล้วรีสตาร์ท — `/set` เปลี่ยนขณะรันไม่ได้"
        )
    if not value:
        return f"ใช้: `/set {key} <value>` — {spec.help}"
    if value.lower() == "reset":
        if clear_override(key):
            return f"รีเซ็ต `{key}` กลับไปตามค่า env แล้ว"
        return f"`{key}` ไม่มี override อยู่แล้ว (ใช้ค่าจาก env)"
    try:
        parsed = parse_value(spec, value)
    except ValueError as exc:
        return f"`{key}`: {exc}"
    except (TypeError, OverflowError):
        return f"`{key}`: ค่าไม่ถูกต้องสำหรับชนิด {spec.kind}"
    if spec.env == "MODEL_BASE_URL" and not str(parsed).startswith(("http://", "https://")):
        return "`MODEL_BASE_URL` ต้องขึ้นต้นด้วย http:// หรือ https://"
    if spec.env == "THINKING_MODE" and parsed not in THINKING_LEVELS:
        return "`THINKING_MODE` ต้องเป็น off, low, medium หรือ high"
    set_override(key, value)
    note = "ต้องรีสตาร์ทแอปจึงจะมีผล" if spec.restart else "มีผลทันทีใน request ถัดไป"
    shown = "(ตั้งไว้)" if spec.secret else str(parsed)
    return f"`{key}` = {shown} [{note}]"
