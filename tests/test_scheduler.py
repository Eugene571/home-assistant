"""Планировщик: после доставки напоминание с rrule порождает следующий повтор."""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.db import connect
from app.reminders.scheduler import ReminderScheduler
from app.reminders.store import ReminderStore

try:
    ZONE = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:
    ZONE = timezone(timedelta(hours=3))


def make_store():
    return ReminderStore(connect(":memory:"))


class SchedulerRecurrence(unittest.TestCase):
    def test_recurring_reschedules_after_send(self):
        store = make_store()
        sent: list[int] = []

        async def send(row, missed):
            sent.append(row["id"])

        sched = ReminderScheduler(store, send, zone=ZONE)
        due = datetime.now(timezone.utc) - timedelta(seconds=10)
        rid = store.add(1, 0, due, "пополнить VPS", rrule="monthly:23")

        asyncio.run(sched.tick())

        self.assertEqual(sent, [rid])
        active = store.active_all()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["text"], "пополнить VPS")
        self.assertEqual(active[0]["rrule"], "monthly:23")
        self.assertGreater(active[0]["id"], rid)  # новое активное напоминание
        # из 23 января -> 23 февраля (время дня сохраняется в зоне)
        from app.timeutil import parse_iso
        nxt = parse_iso(active[0]["due_at"]).astimezone(ZONE)
        prev = due.astimezone(ZONE)
        self.assertEqual((nxt.month, nxt.day, nxt.hour, nxt.minute), (2, 23, prev.hour, prev.minute))

    def test_single_shot_does_not_reschedule(self):
        store = make_store()
        sent: list[int] = []

        async def send(row, missed):
            sent.append(row["id"])

        sched = ReminderScheduler(store, send, zone=ZONE)
        due = datetime.now(timezone.utc) - timedelta(seconds=10)
        store.add(1, 0, due, "разовое")

        asyncio.run(sched.tick())

        self.assertEqual(len(sent), 1)
        self.assertEqual(store.active_all(), [])

    def test_bad_rrule_stops_chain_without_crash(self):
        store = make_store()
        sent: list[int] = []

        async def send(row, missed):
            sent.append(row["id"])

        sched = ReminderScheduler(store, send, zone=ZONE)
        due = datetime.now(timezone.utc) - timedelta(seconds=10)
        store.add(1, 0, due, "кривое правило", rrule="weekly:5")

        asyncio.run(sched.tick())  # не должно упасть

        self.assertEqual(len(sent), 1)
        self.assertEqual(store.active_all(), [])  # цепочка прервана, доставка не задвоена

    def test_long_overdue_recurring_reschedules_even_if_expired(self):
        # бот лежал больше max_catchup: напоминание помечается expired, но цепочка продолжается
        store = make_store()
        sent: list[int] = []

        async def send(row, missed):
            sent.append(row["id"])

        sched = ReminderScheduler(store, send, zone=ZONE)
        due = datetime.now(timezone.utc) - timedelta(days=2)
        rid = store.add(1, 0, due, "платёж", rrule="monthly:23")

        asyncio.run(sched.tick())

        self.assertEqual(sent, [])  # не отправлено
        row = store.conn.execute("SELECT status FROM reminders WHERE id=?", (rid,)).fetchone()
        self.assertEqual(row["status"], "expired")
        active = store.active_all()
        self.assertEqual(len(active), 1)  # следующий повтор создан


if __name__ == "__main__":
    unittest.main()
