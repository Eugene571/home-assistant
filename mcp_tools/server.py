"""MCP-сервер (stdio) — инструменты агента DSH: напоминания Telegram и веб-поиск.

Запускается DSH по команде из dsh/patches/assistant.yml (transport: stdio).
Инструменты видны агенту как mcp__tg__create_reminder, mcp__tg__web_search и т.д.
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import connect  # noqa: E402
from app.reminders.recurrence import describe_rrule, normalize_rrule  # noqa: E402
from app.reminders.store import ReminderStore  # noqa: E402
from app.timeutil import fmt_local, parse_iso  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp_tools import search  # noqa: E402


def _int(value: str | None) -> int | None:
    value = (value or "").strip()
    return int(value) if value else None


ZONE = ZoneInfo(os.environ.get("ASSISTANT_TZ", "Europe/Moscow"))
DB_PATH = os.environ.get("ASSISTANT_DB") or str(ROOT / "data" / "assistant.db")
DEFAULT_CHAT_ID = _int(os.environ.get("ASSISTANT_DEFAULT_CHAT_ID"))
SEARCH_PROVIDER = os.environ.get("SEARCH_PROVIDER", "ddgs")
SEARCH_API_KEY = os.environ.get("SEARCH_API_KEY", "")

store = ReminderStore(connect(DB_PATH))
mcp = FastMCP("telegram-assistant-tools")

_REL = re.compile(r"^\+(?:(?:(\d+(?:\.\d+)?)d)?(?:(\d+(?:\.\d+)?)h)?(?:(\d+)m)?)$", re.I)
_WEEKDAYS_RU = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


def _now_str() -> str:
    now = datetime.now(ZONE)
    return f"{now:%Y-%m-%d %H:%M} ({now:%z}), {_WEEKDAYS_RU[now.weekday()]}"


def _resolve_when(when: str, now: datetime) -> datetime:
    s = when.strip()
    if s.startswith("+"):
        m = _REL.match(s)
        if not m:
            raise ValueError("bad relative")
        d, h, mi = m.groups()
        delta = timedelta(days=float(d or 0), hours=float(h or 0), minutes=float(mi or 0))
        if delta <= timedelta(0):
            raise ValueError("empty relative")
        return now + delta
    s = s.replace(" ", "T", 1) if " " in s and "T" not in s else s
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError as e:
        raise ValueError("bad iso") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZONE)
    if len(s) == 10:  # только дата -> 09:00
        dt = dt.replace(hour=9, minute=0)
    return dt


def _target(chat_id: int | None) -> int | None:
    return chat_id if chat_id is not None else DEFAULT_CHAT_ID


@mcp.tool()
async def create_reminder(when: str, text: str, chat_id: int | None = None, rrule: str | None = None) -> str:
    """Создать напоминание, которое бот пришлёт в чат Telegram в указанное время.

    when — абсолютное время ISO 8601 с зоной (например 2026-12-26T15:00:00+03:00) или относительное (+90m, +2h, +1d).
    «Сейчас» берите из заголовка сообщения; часовой пояс пользователей Europe/Moscow.
    chat_id — id чата из заголовка сообщения (chat_id=...); если не указан, используется чат по умолчанию.
    rrule — повтор: "monthly:23" (каждый месяц 23-го) или "yearly:11-02" (каждый год 2 ноября);
    when при этом — ближайшее срабатывание. Без rrule напоминание одноразовое.
    """
    now = datetime.now(ZONE)
    try:
        due = _resolve_when(when, now)
    except ValueError:
        return f"Ошибка: не понял время «{when}». Сейчас {_now_str()}. Используйте ISO 8601 с зоной (+03:00) или +90m."
    if due <= now:
        return f"Ошибка: время в прошлом. Сейчас {_now_str()}."
    try:
        rrule = normalize_rrule(rrule)
    except ValueError as e:
        return f"Ошибка: {e}. Форматы: monthly:23 (каждый месяц 23-го), yearly:11-02 (каждый год 2 ноября)."
    target = _target(chat_id)
    if target is None:
        return "Ошибка: не указан chat_id и нет чата по умолчанию."
    rid = store.add(target, 0, due, text, created_by="agent", rrule=rrule)
    msg = f"Напоминание №{rid} создано на {fmt_local(due, ZONE, True)} (Europe/Moscow)."
    if rrule:
        msg += f" Повтор: {describe_rrule(rrule)}."
    return msg


@mcp.tool()
async def list_reminders(chat_id: int | None = None) -> str:
    """Активные напоминания чата: номер, время (Europe/Moscow), текст."""
    target = _target(chat_id)
    if target is None:
        return "Ошибка: не указан chat_id и нет чата по умолчанию."
    rows = store.active(target)
    if not rows:
        return "Активных напоминаний нет."
    lines = []
    for r in rows:
        line = f"{r['id']}. {fmt_local(parse_iso(r['due_at']), ZONE, True)} — {r['text']}"
        if r["rrule"]:
            line += f" (🔁 {describe_rrule(r['rrule'])})"
        lines.append(line)
    return "\n".join(lines)


@mcp.tool()
async def cancel_reminder(reminder_id: int | None = None, query: str | None = None, chat_id: int | None = None) -> str:
    """Отменить напоминание по номеру reminder_id или по части текста query (в пределах chat_id)."""
    target = _target(chat_id)
    if target is None:
        return "Ошибка: не указан chat_id и нет чата по умолчанию."
    if reminder_id is not None:
        text = store.cancel(reminder_id, target)
        return f"Отменено: {text}" if text else f"Напоминание №{reminder_id} не найдено среди активных."
    if query:
        cancelled = store.cancel_by_text(target, query)
        return ("Отменено: " + "; ".join(cancelled)) if cancelled else f"Ничего не нашлось по «{query}»."
    return "Ошибка: укажите reminder_id или query."


@mcp.tool()
async def web_search(query: str, max_results: int = 5) -> str:
    """Поиск в интернете: заголовки, URL и краткие описания. Для чтения страницы используйте web_fetch."""
    return await asyncio.to_thread(search.web_search, query, max(1, min(max_results, 10)), SEARCH_PROVIDER, SEARCH_API_KEY)


@mcp.tool()
async def web_fetch(url: str, max_chars: int = 6000) -> str:
    """Скачать страницу и вернуть её текст (обрезается до max_chars)."""
    return await search.web_fetch(url, max(500, min(max_chars, 20000)))


if __name__ == "__main__":
    mcp.run()
