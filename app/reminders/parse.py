"""Детерминированный разбор '/remind <когда> <текст>' без LLM.

Поддерживается: 15:00 | 23:30 · 1h / 45m / 2d / 1h30m / 1.5ч / 30мин · сегодня|завтра|послезавтра [ЧЧ:ММ]
· вт 10:00 / во вторник · 31.12 [12:00] / 31.12.2027 12:00 · 2026-12-26 [15:00] / 2026-12-26T15:00
"""
from __future__ import annotations

import re
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

USAGE = "Формат: /remind <когда> <текст>. Например: /remind 15:00 купить хлеб, /remind 1h30m позвонить, /remind завтра 9:00 собрание"
DEFAULT_TIME = dtime(9, 0)

_RE_TIME = re.compile(r"^\d{1,2}:\d{2}$")
_RE_ISO = re.compile(r"^(?P<d>\d{4}-\d{1,2}-\d{1,2})[T ](?P<t>\d{1,2}:\d{2})$")
_RE_ISO_DATE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")
_RE_REL = re.compile(
    r"^(?:(?P<d>\d+(?:\.\d+)?)\s*(?:дн|день|д|d|day))?"
    r"(?:(?P<h>\d+(?:\.\d+)?)\s*(?:час|ч|h|hr))?"
    r"(?:(?P<m>\d+)\s*(?:мин|м|min|m))?$",
    re.I,
)
_RE_DATE = re.compile(r"^(?P<dd>\d{1,2})\.(?P<mm>\d{1,2})(?:\.(?P<yyyy>\d{4}))?$")
_RE_WORD = re.compile(r"^[a-zа-яё]+$", re.I)
_DAYWORDS = {"сегодня": 0, "завтра": 1, "послезавтра": 2, "today": 0, "tomorrow": 1}
_WEEKDAYS = {
    "пн": 0, "понедельник": 0, "вт": 1, "вторник": 1, "ср": 2, "среда": 2, "чт": 3, "четверг": 3,
    "пт": 4, "пятница": 4, "сб": 5, "суббота": 5, "вс": 6, "воскресенье": 6,
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "wed": 2, "thu": 3, "thur": 3, "thurs": 3,
    "fri": 4, "sat": 5, "sun": 6,
}


class ParseError(ValueError):
    pass


def parse_reminder(args: str | None, now: datetime, zone: ZoneInfo) -> tuple[datetime, str]:
    """Возвращает (due_at с зоной, текст). Бросает ParseError с подсказкой."""
    s = (args or "").strip().replace("\u00a0", " ")
    if not s:
        raise ParseError(USAGE)
    # время без зоны считаем временем пользователя, а не системной зоны (на сервере это UTC)
    now = now.replace(tzinfo=zone) if now.tzinfo is None else now.astimezone(zone)

    parts = s.split(maxsplit=1)
    tok, rest = parts[0], (parts[1].strip() if len(parts) > 1 else "")
    if tok.lower() in {"во", "в", "on"} and rest:  # «во вторник 10:00 …»
        sub = rest.split(maxsplit=1)
        tok, rest = sub[0], (sub[1].strip() if len(sub) > 1 else "")

    due: datetime | None = None
    if m := _RE_ISO.match(tok):
        due = _at(datetime.strptime(m["d"], "%Y-%m-%d").date(), datetime.strptime(m["t"], "%H:%M").time(), zone)
    elif _RE_TIME.match(tok):
        t = datetime.strptime(tok, "%H:%M").time()
        due = _at(now.date(), t, zone)
        if due <= now:
            due = _at(now.date() + timedelta(days=1), t, zone)
    elif (m := _RE_REL.match(tok)) and any(v is not None for v in m.groups()):
        delta = timedelta(days=float(m["d"] or 0), hours=float(m["h"] or 0), minutes=float(m["m"] or 0))
        if delta <= timedelta(0):
            raise ParseError(USAGE)
        due = now + delta
    elif tok.lower() in _DAYWORDS:
        rest, t = _take_time(rest)
        due = _at(now.date() + timedelta(days=_DAYWORDS[tok.lower()]), t, zone)
    elif _RE_ISO_DATE.match(tok):
        rest, t = _take_time(rest)
        due = _at(datetime.strptime(tok, "%Y-%m-%d").date(), t, zone)
    elif _RE_WORD.match(tok) and tok.lower() in _WEEKDAYS:
        rest, t = _take_time(rest)
        day = now.date() + timedelta(days=(_WEEKDAYS[tok.lower()] - now.weekday()) % 7)
        due = _at(day, t, zone)
        if due <= now:
            due = _at(day + timedelta(days=7), t, zone)
    elif m := _RE_DATE.match(tok):
        rest, t = _take_time(rest)
        year = int(m["yyyy"]) if m["yyyy"] else now.year
        try:
            day = datetime(int(year), int(m["mm"]), int(m["dd"])).date()
        except ValueError as e:
            raise ParseError(f"Некорректная дата «{tok}». {USAGE}") from e
        due = _at(day, t, zone)
    else:
        raise ParseError(USAGE)

    if due <= now:
        raise ParseError("Это время уже прошло. " + USAGE)
    if not rest:
        raise ParseError("Не хватает текста напоминания. " + USAGE)
    return due, rest


def _take_time(rest: str) -> tuple[str, dtime]:
    """Если следующий токен — ЧЧ:ММ, забираем его."""
    if not rest:
        return rest, DEFAULT_TIME
    head, _, tail = rest.partition(" ")
    if _RE_TIME.match(head):
        return tail.strip(), datetime.strptime(head, "%H:%M").time()
    return rest, DEFAULT_TIME


def _at(day, t: dtime, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, t, tzinfo=zone)
