"""Slash command handler for /remind — one-shot scheduler jobs (WhatsApp reminders)."""
import re
from datetime import datetime, time, timedelta, timezone
from typing import Dict, Optional, Tuple

from app.config import get_settings

# Channels where the sender's chat id can be reused as the reminder recipient.
_WHATSAPP_CHANNELS = {"whatsapp", "baileys"}

_USAGE = (
    "ใช้: `/remind <เวลา> <ข้อความ>`\n"
    "- `/remind in 30m ประชุม`\n"
    "- `/remind 08:00 ประชุม` (วันนี้)\n"
    "- `/remind tomorrow 08:00 ประชุม`\n"
    "จากเว็บให้ระบุผู้รับ: `/remind in 30m กินยา to 66812345678`\n"
    "ดูรายการ: `/remind list` · ยกเลิก: `/remind cancel <id>`"
)

_WEB_ONLY_REPLY = (
    "ใช้ /remind จาก WhatsApp เท่านั้น "
    "หรือระบุผู้รับ เช่น `/remind in 30m กินยา to 66812345678`"
)

_DURATION_TOKEN = re.compile(r"^(\d+)\s*([smhd])$", re.IGNORECASE)
_CLOCK_TOKEN = re.compile(r"^(\d{1,2}):(\d{2})$")
_TO_SUFFIX = re.compile(r"\s+to\s+(\S+)\s*$", re.IGNORECASE)


def parse_remind_spec(
    spec: str,
    *,
    tz_offset_hours: int,
    now: Optional[datetime] = None,
) -> Tuple[datetime, str, str]:
    """Parse ``<time> <message>`` into ``(due_utc, label, message)``.

    Accepted time forms: ``in 30m`` / ``in 1h 30m`` (s/m/h/d units), ``HH:MM``
    (today, local time at ``tz_offset_hours``) and ``tomorrow HH:MM``.
    Raises ``ValueError`` with a user-facing message when unparseable.
    """
    now = now or datetime.now(timezone.utc)
    tokens = (spec or "").strip().split()
    if tokens and tokens[0].lower() == "in":
        delta = timedelta(0)
        index = 1
        while index < len(tokens):
            match = _DURATION_TOKEN.match(tokens[index])
            if not match:
                break
            amount, unit = int(match.group(1)), match.group(2).lower()
            if amount <= 0:
                raise ValueError(f"จำนวนต้องมากกว่า 0: `{tokens[index]}`")
            delta += timedelta(
                seconds=amount
                * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
            )
            index += 1
        if index == 1:
            raise ValueError(f"ไม่เข้าใจเวลา `{tokens[1] if len(tokens) > 1 else ''}`")
        if delta.total_seconds() < 10:
            raise ValueError("เวลาเตือนต้องอยู่ในอนาคตอย่างน้อย 10 วินาที")
        message = " ".join(tokens[index:]).strip()
        if not message:
            raise ValueError("ใส่ข้อความที่จะเตือนด้วย เช่น `/remind in 30m ประชุม`")
        label = "in " + " ".join(tokens[1:index])
        return now + delta, label, message

    tomorrow = tokens and tokens[0].lower() in {"tomorrow", "พรุ่งนี้"}
    clock_index = 1 if tomorrow else 0
    match = (
        _CLOCK_TOKEN.match(tokens[clock_index])
        if len(tokens) > clock_index
        else None
    )
    if not match:
        raise ValueError(f"ไม่เข้าใจเวลา `{' '.join(tokens[:clock_index + 1])}`")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise ValueError(f"เวลาไม่ถูกต้อง: `{match.group(0)}`")

    local_tz = timezone(timedelta(hours=tz_offset_hours))
    local_now = now.astimezone(local_tz)
    target_local = datetime.combine(local_now.date(), time(hour, minute), tzinfo=local_tz)
    if tomorrow:
        target_local += timedelta(days=1)
    elif target_local <= local_now:
        raise ValueError(f"`{match.group(0)}` ผ่านไปแล้ววันนี้ ใช้ `tomorrow {match.group(0)}` แทน")

    message = " ".join(tokens[clock_index + 1:]).strip()
    if not message:
        raise ValueError("ใส่ข้อความที่จะเตือนด้วย เช่น `/remind 08:00 ประชุม`")
    day_prefix = "พรุ่งนี้ " if tomorrow else ""
    return target_local.astimezone(timezone.utc), f"{day_prefix}{match.group(0)}", message


def _resolve_recipient(
    to_arg: Optional[str], channel_name: str, context: Optional[Dict[str, str]]
) -> Tuple[str, str]:
    """Return ``(channel, recipient)`` or raise ``ValueError`` (user-facing)."""
    if to_arg:
        value = to_arg.strip()
        if "@" in value:
            return "baileys", value
        digits = re.sub(r"[^0-9]", "", value)
        if not digits:
            raise ValueError(f"ไม่เข้าใจผู้รับ `{to_arg}` (ใช้เบอร์ เช่น 66812345678)")
        return "whatsapp", digits
    chat_id = (context or {}).get("chat_id")
    if channel_name in _WHATSAPP_CHANNELS and chat_id:
        return channel_name, chat_id
    raise ValueError(_WEB_ONLY_REPLY)


def _list_reminders() -> str:
    from app.scheduler.store import SQLiteJobStore

    store = SQLiteJobStore()
    jobs = [job for job in store.list_jobs() if job.recipient]
    if not jobs:
        return "ยังไม่มีการตั้งเตือน"
    offset = get_settings().scheduler_utc_offset_hours
    local_tz = timezone(timedelta(hours=offset))
    lines = []
    for job in jobs:
        when = "—"
        if job.next_run_at:
            try:
                when = datetime.fromisoformat(job.next_run_at).astimezone(local_tz).strftime("%d/%m %H:%M")
            except ValueError:  # pragma: no cover - stored ISO should parse
                when = job.next_run_at
        state = "" if job.enabled else " (ยกเลิก/หยุดแล้ว)"
        lines.append(f"`{job.id[:4]}` · {when} · {job.name}{state}")
    return "รายการเตือน:\n" + "\n".join(lines)


def _cancel_reminder(token: str) -> str:
    from app.scheduler.store import SQLiteJobStore

    token = token.strip()
    if not token:
        return "ระบุ job id ด้วย เช่น `/remind cancel ab12` (ดูได้จาก `/remind list`)"
    store = SQLiteJobStore()
    matches = [job for job in store.list_jobs() if job.id.startswith(token.lower())]
    if not matches:
        return f"ไม่พบ job id `{token}` (ดูได้จาก `/remind list`)"
    if len(matches) > 1:
        ids = ", ".join(f"`{job.id[:4]}`" for job in matches)
        return f"job id `{token}` ตรงหลายรายการ: {ids} — ระบุให้ชัดขึ้น"
    store.delete(matches[0].id)
    return f"ยกเลิกเตือน `{matches[0].name}` แล้ว (job id {matches[0].id[:4]})"


def handle_remind_command(
    args: str,
    session_id: str,
    channel_name: str = "chat",
    context: Optional[Dict[str, str]] = None,
) -> str:
    """Create, list or cancel a one-shot reminder job."""
    # Imported here (not at module level) to avoid the
    # app.channels -> app.commands -> app.scheduler -> app.channels import cycle.
    from app.scheduler.models import JobCreate
    from app.scheduler.store import SQLiteJobStore

    raw = (args or "").strip()
    if not raw or raw in {"help", "?"}:
        return _USAGE
    if raw in {"list", "ls", "show"}:
        return _list_reminders()
    if raw.split(None, 1)[0].lower() in {"cancel", "rm", "delete"}:
        return _cancel_reminder(raw.split(None, 1)[1] if len(raw.split(None, 1)) > 1 else "")

    to_match = _TO_SUFFIX.search(raw)
    to_arg = to_match.group(1) if to_match else None
    spec = raw[: to_match.start()] if to_match else raw

    try:
        due_utc, label, message = parse_remind_spec(
            spec, tz_offset_hours=get_settings().scheduler_utc_offset_hours
        )
        channel, recipient = _resolve_recipient(to_arg, channel_name, context)
    except ValueError as exc:
        return str(exc)

    store = SQLiteJobStore()
    job = store.add(
        JobCreate(
            name=f"remind: {message[:60]}",
            prompt=(
                f"Scheduled reminder: {message}\n"
                "Reply with a short reminder message for the user that includes "
                "the text above; your final answer is delivered as-is."
            ),
            one_shot=True,
            channel=channel,
            recipient=recipient,
            session_id=session_id,
            max_steps=2,
        ),
        next_run_at=due_utc.isoformat(),
    )
    return f"ตั้งเตือนแล้ว: {label} — {message} (job id {job.id[:4]})"
