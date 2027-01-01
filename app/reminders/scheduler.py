"""Доставка напоминаний: цикл каждые N секунд берёт из SQLite всё наступившее."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from app.reminders.recurrence import next_occurrence
from app.timeutil import now_utc, parse_iso

if TYPE_CHECKING:
    import sqlite3

    from app.reminders.store import ReminderStore

log = logging.getLogger("assistant.reminders")

Send = Callable[["sqlite3.Row", bool], Awaitable[None]]


class ReminderScheduler:
    def __init__(
        self,
        store: "ReminderStore",
        send: Send,
        interval: float = 10.0,
        stale_after: timedelta = timedelta(minutes=3),
        max_catchup: timedelta = timedelta(hours=24),
        zone: ZoneInfo = ZoneInfo("Europe/Moscow"),
    ) -> None:
        self.store, self.send, self.interval = store, send, interval
        self.stale_after, self.max_catchup = stale_after, max_catchup
        self.zone = zone
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Ошибка цикла напоминаний")
            await asyncio.sleep(self.interval)

    async def tick(self) -> None:
        now = now_utc()
        for row in self.store.due(now):
            due = parse_iso(row["due_at"])
            if now - due > self.max_catchup:
                log.info("Напоминание %s просрочено больше %s — пропускаю", row["id"], self.max_catchup)
                self.store.expire(row["id"])
            else:
                try:
                    await self.send(row, missed=now - due > self.stale_after)
                except Exception:  # noqa: BLE001
                    log.exception("Не удалось отправить напоминание %s", row["id"])
                    continue  # повторим на следующем тике
                self.store.mark_sent(row["id"])
            if row["rrule"]:  # после отправки (или expire при долгом простое) планируем следующий повтор
                self._reschedule(row, due)

    def _reschedule(self, row, due) -> None:
        try:
            nxt = next_occurrence(row["rrule"], due, self.zone)
        except ValueError as e:
            log.warning("Напоминание %s: rrule «%s» не понят (%s) — цепочка прервана", row["id"], row["rrule"], e)
            return
        except Exception:  # noqa: BLE001
            log.exception("Напоминание %s: не удалось вычислить следующий повтор", row["id"])
            return
        new_id = self.store.add(row["chat_id"], row["thread_id"], nxt, row["text"], created_by=row["created_by"], rrule=row["rrule"])
        log.info("Напоминание %s повторится %s (новое №%s)", row["id"], nxt.isoformat(), new_id)
