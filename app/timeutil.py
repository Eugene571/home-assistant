"""Время: всё храним в UTC (ISO), показываем в зоне пользователя."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


def tz(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def now_utc() -> datetime:
    return datetime.now(UTC)


def to_utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("datetime должен быть с таймзоной")
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime:
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if " " in s and "T" not in s:
        s = s.replace(" ", "T", 1)
    return datetime.fromisoformat(s)


def fmt_local(dt: datetime, zone: ZoneInfo, with_year: bool = False) -> str:
    """'26.12 15:00' или '26.12.2026 15:00' в локальной зоне."""
    return dt.astimezone(zone).strftime("%d.%m.%Y %H:%M" if with_year else "%d.%m %H:%M")
