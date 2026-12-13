"""Minimal five-field cron parsing and next-run computation (no dependency).

Fields: minute hour day-of-month month day-of-week(0=Sunday). Supports `*`,
`a`, `a-b`, `a-b/n`, `*/n` and comma lists. Standard cron day semantics apply:
when both day-of-month and day-of-week are restricted, either may match.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Set

_FIELD_BOUNDS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day", 1, 31),
    ("month", 1, 12),
    ("weekday", 0, 7),
)


class CronError(ValueError):
    """Raised for an invalid or unsatisfiable cron expression."""


def _parse_int(raw: str, low: int, high: int) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise CronError(f"'{raw}' is not a number") from None
    if value < low or value > high:
        raise CronError(f"{value} is outside {low}-{high}")
    return value


def _parse_field(expr: str, low: int, high: int) -> Set[int]:
    values: Set[int] = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            raise CronError("empty list item")
        step = 1
        if "/" in part:
            part, raw_step = part.split("/", 1)
            step = _parse_int(raw_step, 1, high - low + 1)
        if part == "*":
            start, end = low, high
        elif "-" in part:
            raw_start, raw_end = part.split("-", 1)
            start, end = _parse_int(raw_start, low, high), _parse_int(raw_end, low, high)
            if start > end:
                raise CronError(f"range {part} is reversed")
        else:
            start = end = _parse_int(part, low, high)
        values.update(range(start, end + 1, step))
    return values


class CronExpression:
    """A parsed cron expression, evaluated in the caller's timezone."""

    def __init__(self, text: str) -> None:
        fields = (text or "").split()
        expected = len(_FIELD_BOUNDS)
        if len(fields) != expected:
            names = " ".join(name for name, _, _ in _FIELD_BOUNDS)
            raise CronError(f"cron needs {expected} fields: {names}")
        self.text = " ".join(fields)
        parsed = [
            _parse_field(field, low, high)
            for field, (_, low, high) in zip(fields, _FIELD_BOUNDS)
        ]
        self.minutes, self.hours, self.days, self.months, raw_weekdays = parsed
        _, _, weekday_ceiling = _FIELD_BOUNDS[-1]
        # Cron allows day-of-week up to the Sunday alias (7); wrap it back to 0.
        self.weekdays = {value % weekday_ceiling for value in raw_weekdays}
        self.dom_restricted = fields[2] != "*"
        self.dow_restricted = fields[4] != "*"

    def matches(self, moment: datetime) -> bool:
        if moment.minute not in self.minutes or moment.hour not in self.hours:
            return False
        if moment.month not in self.months:
            return False
        day_ok = moment.day in self.days
        weekday_ok = ((moment.weekday() + 1) % 7) in self.weekdays
        if self.dom_restricted and self.dow_restricted:
            return day_ok or weekday_ok
        return day_ok and weekday_ok

    def next_after(self, moment: datetime) -> datetime:
        """First matching minute strictly after `moment`, searched up to a year."""
        base = moment.replace(second=0, microsecond=0)
        for offset in range(0, 367):
            day = (base + timedelta(days=offset)).date()
            if day.month not in self.months or not self._day_matches(day):
                continue
            for hour in sorted(self.hours):
                for minute in sorted(self.minutes):
                    candidate = datetime(
                        day.year,
                        day.month,
                        day.day,
                        hour,
                        minute,
                        tzinfo=base.tzinfo,
                    )
                    if candidate > base:
                        return candidate
        raise CronError(f"'{self.text}' never fires within a year")

    def _day_matches(self, day: date) -> bool:
        day_ok = day.day in self.days
        weekday_ok = ((day.weekday() + 1) % 7) in self.weekdays
        if self.dom_restricted and self.dow_restricted:
            return day_ok or weekday_ok
        return day_ok and weekday_ok


def next_run_iso(
    cron: Optional[str],
    interval_seconds: Optional[int],
    after: Optional[datetime] = None,
    tz_offset_hours: int = 0,
) -> str:
    """Compute the next UTC ISO timestamp for a cron or interval schedule."""
    now = (after or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if interval_seconds:
        return (now + timedelta(seconds=max(30, int(interval_seconds)))).isoformat()
    if not cron:
        raise CronError("job needs a cron expression or interval_seconds")
    local_tz = timezone(timedelta(hours=tz_offset_hours))
    expression = CronExpression(cron)
    next_local = expression.next_after(now.astimezone(local_tz))
    return next_local.astimezone(timezone.utc).isoformat()
