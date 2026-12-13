"""Parse visitor-provided follow-up date/time strings into timezone-aware datetimes."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}

_TIME_RE = re.compile(
    r"(?i)\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b"
)
_DATE_RE = re.compile(
    r"(?i)\b(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?\b"
)
_SLASH_DATE_RE = re.compile(
    r"(?i)\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?:\s+(\d{1,2}):(\d{2})\s*(am|pm)?)?\b"
)


def parse_follow_up_time(
    value: Any,
    *,
    reference: Optional[datetime] = None,
) -> Optional[datetime]:
    """
    Parse a natural-language or ISO-like follow-up time into UTC.

    Returns None when the value cannot be parsed reliably.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return _ensure_utc(value)
    text = str(value).strip()
    if not text:
        return None

    iso = _parse_iso_datetime(text)
    if iso is not None:
        return iso

    ref = _ensure_utc(reference or datetime.now(timezone.utc))
    lowered = text.lower()

    if re.search(r"(?i)\bin\s+\d+\s+hours?\b", lowered):
        hours = int(re.search(r"(?i)\bin\s+(\d+)\s+hours?\b", lowered).group(1))
        return ref + timedelta(hours=hours)

    target_date = ref.date()
    if re.search(r"(?i)\btoday\b", lowered):
        target_date = ref.date()
    elif re.search(r"(?i)\btomorrow\b", lowered):
        target_date = (ref + timedelta(days=1)).date()
    else:
        weekday_match = re.search(
            r"(?i)\b(?:next\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
            lowered,
        )
        if weekday_match:
            weekday = _WEEKDAYS[weekday_match.group(1).lower()]
            days_ahead = (weekday - ref.weekday() + 7) % 7
            if days_ahead == 0 or "next" in weekday_match.group(0).lower():
                days_ahead = days_ahead or 7
            target_date = (ref + timedelta(days=days_ahead)).date()

    slash_match = _SLASH_DATE_RE.search(text)
    if slash_match:
        month = int(slash_match.group(1))
        day = int(slash_match.group(2))
        year_raw = slash_match.group(3)
        year = int(year_raw) if year_raw else ref.year
        if year_raw and len(year_raw) == 2:
            year = 2000 + year
        hour = int(slash_match.group(4) or 9)
        minute = int(slash_match.group(5) or 0)
        ampm = (slash_match.group(6) or "").lower()
        hour, minute = _normalize_hour(hour, minute, ampm)
        return _ensure_utc(datetime(year, month, day, hour, minute, tzinfo=timezone.utc))

    date_match = _DATE_RE.search(text)
    if date_match:
        year = int(date_match.group(1))
        month = int(date_match.group(2))
        day = int(date_match.group(3))
        hour = int(date_match.group(4) or 9)
        minute = int(date_match.group(5) or 0)
        return _ensure_utc(datetime(year, month, day, hour, minute, tzinfo=timezone.utc))

    hour = 9
    minute = 0
    time_match = _TIME_RE.search(text)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        ampm = (time_match.group(3) or "").lower()
        hour, minute = _normalize_hour(hour, minute, ampm)
    elif re.search(r"(?i)\bmorning\b", lowered):
        hour, minute = 10, 0
    elif re.search(r"(?i)\bafternoon\b", lowered):
        hour, minute = 14, 0
    elif re.search(r"(?i)\bevening\b", lowered):
        hour, minute = 18, 0

    return _ensure_utc(datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        hour,
        minute,
        tzinfo=timezone.utc,
    ))


def resolve_next_follow_up_at(collected: Mapping[str, Any]) -> Optional[datetime]:
    """Resolve a follow-up datetime from chat ``collected_fields``."""
    raw_at = collected.get("next_follow_up_at")
    if raw_at is not None:
        if isinstance(raw_at, datetime):
            return _ensure_utc(raw_at)
        parsed = _parse_iso_datetime(str(raw_at))
        if parsed is not None:
            return parsed

    raw_text = collected.get("best_time_to_contact")
    if raw_text in (None, ""):
        return None
    return parse_follow_up_time(raw_text)


def _parse_iso_datetime(text: str) -> Optional[datetime]:
    cleaned = text.strip()
    if cleaned.endswith("Z"):
        cleaned = f"{cleaned[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return _ensure_utc(parsed)


def _normalize_hour(hour: int, minute: int, ampm: str) -> tuple[int, int]:
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    return hour, minute


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
