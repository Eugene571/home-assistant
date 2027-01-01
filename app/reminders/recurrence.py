"""Повторяющиеся напоминания: простые правила в колонке reminders.rrule.

Формат rrule: 'monthly:DD' — каждый месяц DD-го; 'yearly:MM-DD' — каждый год MM-DD.
Следующее срабатывание считается в зоне пользователя: сохраняем локальное время дня,
а не «через 30 дней ровно» (привычнее для платежей: «23-го числа в 12:00»).
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

_RE_MONTHLY = re.compile(r"^monthly:(\d{1,2})$")
_RE_YEARLY = re.compile(r"^yearly:(\d{1,2})-(\d{1,2})$")


def normalize_rrule(value: str | None) -> str | None:
    """None/'' -> None; валидное правило -> канонический вид; иначе ValueError с подсказкой."""
    if value is None:
        return None
    s = value.strip().lower()
    if not s:
        return None
    if m := _RE_MONTHLY.match(s):
        day = int(m[1])
        if not 1 <= day <= 31:
            raise ValueError("день месяца должен быть 1–31")
        return f"monthly:{day}"
    if m := _RE_YEARLY.match(s):
        month, day = int(m[1]), int(m[2])
        if not 1 <= month <= 12:
            raise ValueError("месяц должен быть 1–12")
        if not 1 <= day <= 31:
            raise ValueError("день должен быть 1–31")
        return f"yearly:{month:02d}-{day:02d}"
    raise ValueError("rrule понимает только monthly:DD и yearly:MM-DD")


def describe_rrule(value: str | None) -> str | None:
    """Человекочитаемое правило: 'monthly:23' -> 'каждый месяц 23-го'."""
    if value is None or not value.strip():
        return None
    s = value.strip().lower()
    if m := _RE_MONTHLY.match(s):
        return f"каждый месяц {int(m[1])}-го"
    if m := _RE_YEARLY.match(s):
        return f"каждый год {int(m[2]):02d}.{int(m[1]):02d}"
    return s


def next_occurrence(rrule: str, due_at: datetime, zone: ZoneInfo) -> datetime:
    """Первое срабатывание правила строго после due_at, в зоне zone."""
    s = rrule.strip().lower()
    local = due_at.astimezone(zone)
    t = local.time()
    if m := _RE_MONTHLY.match(s):
        day = int(m[1])
        year, month = local.year, local.month
        while True:
            month += 1
            if month == 13:
                month, year = 1, year + 1
            cand = _combine(year, month, day, t, zone)
            if cand > due_at:
                return cand
    if m := _RE_YEARLY.match(s):
        month, day = int(m[1]), int(m[2])
        year = local.year
        while True:
            year += 1
            cand = _combine(year, month, day, t, zone)
            if cand > due_at:
                return cand
    raise ValueError(f"неизвестное правило повторения: {rrule!r} (monthly:DD | yearly:MM-DD)")


def _combine(year: int, month: int, day: int, t: dtime, zone: ZoneInfo) -> datetime:
    """Дата с clamp дня к длине месяца (31-е в феврале -> 28/29-е) и фиксированным временем."""
    d = date(year, month, min(day, calendar.monthrange(year, month)[1]))
    return datetime.combine(d, t, tzinfo=zone)
