"""Мониторинг: уведомления в топик Telegram о сбоях и рестартах, ежедневная сводка."""
from __future__ import annotations

import asyncio
import html
import logging
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from aiogram import Bot

    from app.config import Settings
    from app.reminders.store import ReminderStore

log = logging.getLogger("assistant.monitor")

DIGEST_HOUR = 9  # локальное время ежедневной сводки
ALERT_COOLDOWN = 1800  # секунд между одинаковыми алертами
_INTERESTING = re.compile(r"ERROR|WARNING|Traceback|Error|Exception|restart|kill", re.I)


@dataclass
class Counters:
    messages: int = 0
    agent_calls: int = 0
    agent_errors: int = 0
    agent_timeouts: int = 0
    quota_pauses: int = 0


def format_log_tail(lines: list[str], n: int = 25, maxchars: int = 1500) -> str:
    """Хвост лога для алерта: приоритет ошибочным строкам, экранирование под Telegram HTML."""
    tail = lines[-400:]
    picked = [ln for ln in tail if _INTERESTING.search(ln)] or tail
    text = "\n".join(picked[-n:])[-maxchars:]
    return "Последние строки лога:\n<pre>" + html.escape(text) + "</pre>" if text else ""


def format_uptime(seconds: float) -> str:
    s = int(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, _ = divmod(s, 60)
    return (f"{d}д " if d else "") + f"{h}ч {m}м"


def mem_info() -> str:
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            info[k] = int(v.split()[0]) // 1024
        return f"RAM: {info['MemTotal'] - info['MemAvailable']}/{info['MemTotal']} МБ"
    except Exception:  # noqa: BLE001 — не Linux или нет файла
        return ""


def disk_info(root: Path) -> str:
    try:
        u = shutil.disk_usage(root)
        return f"Диск: {u.used * 100 // u.total}% ({u.used // 2**30:.0f} из {u.total // 2**30:.0f} ГБ)"
    except Exception:  # noqa: BLE001
        return ""


class Monitor:
    def __init__(self, settings: "Settings", zone: ZoneInfo) -> None:
        self.s = settings
        self.zone = zone
        self.counters = Counters()
        self.started_at = time.monotonic()
        self.marker = settings.db_path.parent / "running.marker"
        self._last_alert: dict[str, float] = {}
        self._digest_task: asyncio.Task | None = None

    @property
    def enabled(self) -> bool:
        return self.s.monitor_chat_id is not None

    # --- доставка ---

    async def send(self, bot: "Bot", text: str) -> None:
        if not self.enabled:
            log.info("monitor (без топика): %s", text)
            return
        try:
            await bot.send_message(
                self.s.monitor_chat_id, text[:4000], message_thread_id=self.s.monitor_topic_id,
                parse_mode="HTML", disable_web_page_preview=True,
            )
        except Exception:  # noqa: BLE001 — мониторинг никогда не должен ронять бота
            log.exception("Не удалось отправить уведомление мониторинга")

    async def alert(self, bot: "Bot", key: str, text: str) -> None:
        """Одноимённый алерт — не чаще раза в ALERT_COOLDOWN."""
        now = time.monotonic()
        if now - self._last_alert.get(key, 0.0) < ALERT_COOLDOWN:
            return
        self._last_alert[key] = now
        await self.send(bot, text)

    # --- жизненный цикл процесса ---

    def mark_clean_shutdown(self) -> None:
        self.marker.unlink(missing_ok=True)

    async def startup_report(self, bot: "Bot") -> None:
        """Маркер прошлого запуска на месте — прошлый процесс не завершился чисто (краш/kill)."""
        unclean = self.marker.exists()
        try:
            lines = self.s.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self.marker.write_text(datetime.now(self.zone).isoformat(), encoding="utf-8")
        if unclean:
            log.warning("Обнаружен нечистый перезапуск")
            await self.send(bot, "⚠️ <b>Добби перезапущен после сбоя</b>\n" + format_log_tail(lines))

    # --- события ---

    def record_message(self) -> None:
        self.counters.messages += 1

    async def record_agent_call(self) -> None:
        self.counters.agent_calls += 1

    async def record_agent_error(self, bot: "Bot", kind: str, detail: str = "") -> None:
        if kind == "timeout":
            self.counters.agent_timeouts += 1
            await self.alert(
                bot, "timeout",
                f"⚠️ <b>Агент не ответил за {self.s.agent_timeout // 60} мин</b> — очередь чата освобождена. {detail}",
            )
        elif kind == "quota":
            self.counters.quota_pauses += 1
            await self.alert(bot, "quota", f"⛔ <b>Квота z.ai исчерпана</b>{(' — ' + detail) if detail else ''}")
        else:
            self.counters.agent_errors += 1  # обычные ошибки агент сам пишет в чат

    # --- ежедневная сводка ---

    def start_digest(self, bot: "Bot", reminders: "ReminderStore", usage=None) -> None:
        self._digest_task = asyncio.create_task(self._digest_loop(bot, reminders, usage))

    def stop_digest(self) -> None:
        if self._digest_task:
            self._digest_task.cancel()
            self._digest_task = None

    async def _digest_loop(self, bot: "Bot", reminders: "ReminderStore", usage=None) -> None:
        while True:
            now = datetime.now(self.zone)
            target = now.replace(hour=DIGEST_HOUR, minute=0, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            await asyncio.sleep((target - now).total_seconds())
            try:
                await self.send(bot, await self.digest(reminders, usage))
            except Exception:  # noqa: BLE001
                log.exception("Ошибка сводки")

    async def digest(self, reminders: "ReminderStore", usage=None) -> str:
        c = self.counters
        day = (datetime.now(self.zone) - timedelta(days=1)).strftime("%d.%m")
        parts = [
            f"📊 <b>Сводка Добби за {day}</b>",
            f"• Uptime: {format_uptime(time.monotonic() - self.started_at)}; сообщений: {c.messages}; вызовов агента: {c.agent_calls}",
            f"• Ошибки агента: {c.agent_errors}; таймауты: {c.agent_timeouts}; паузы по квоте: {c.quota_pauses}",
        ]
        if usage is not None:
            parts.append(
                f"• Квота z.ai: 5ч {usage.tokens_since(timedelta(hours=5)):,} ток; 7д {usage.tokens_since(timedelta(days=7)):,} ток"
            )
        parts.append(
            f"• Напоминаний доставлено за сутки: {reminders.sent_since(timedelta(days=1))}; активных: {len(reminders.active_all())}"
        )
        extra = " • ".join(x for x in (disk_info(self.s.project_root), mem_info()) if x)
        if extra:
            parts.append(f"• {extra}")
        return "\n".join(parts)
