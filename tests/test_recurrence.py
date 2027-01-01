"""Правила повторения monthly/yearly: нормализация, описание, следующее срабатывание."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.reminders.recurrence import describe_rrule, next_occurrence, normalize_rrule

try:
    ZONE = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:  # Windows без пакета tzdata: у Москвы нет DST, фиксированный сдвиг эквивалентен
    ZONE = timezone(timedelta(hours=3))


class Normalize(unittest.TestCase):
    def test_ok(self):
        self.assertIsNone(normalize_rrule(None))
        self.assertIsNone(normalize_rrule("   "))
        self.assertEqual(normalize_rrule("monthly:23"), "monthly:23")
        self.assertEqual(normalize_rrule("MONTHLY:5"), "monthly:5")
        self.assertEqual(normalize_rrule("yearly:11-02"), "yearly:11-02")
        self.assertEqual(normalize_rrule("Yearly:2-11"), "yearly:02-11")

    def test_bad(self):
        for bad in ("weekly:1", "monthly:0", "monthly:32", "monthly:x", "yearly:13-01", "yearly:01-32", "каждый день"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                normalize_rrule(bad)

    def test_describe(self):
        self.assertEqual(describe_rrule("monthly:23"), "каждый месяц 23-го")
        self.assertEqual(describe_rrule("yearly:11-02"), "каждый год 02.11")
        self.assertIsNone(describe_rrule(None))


class NextOccurrence(unittest.TestCase):
    def at(self, y, m, d, h=12, mi=0):
        return datetime(y, m, d, h, mi, tzinfo=ZONE)

    def test_monthly(self):
        nxt = next_occurrence("monthly:23", self.at(2027, 1, 23), ZONE)
        self.assertEqual(nxt, self.at(2027, 2, 23))

    def test_monthly_from_other_zone(self):
        due_utc = datetime(2027, 1, 23, 9, 0, tzinfo=timezone.utc)  # 12:00 MSK
        nxt = next_occurrence("monthly:23", due_utc, ZONE)
        self.assertEqual(nxt, self.at(2027, 2, 23, 12, 0))
        self.assertEqual(nxt.utcoffset(), ZONE.utcoffset(nxt))

    def test_monthly_clamp_short_month(self):
        nxt = next_occurrence("monthly:31", self.at(2027, 1, 31), ZONE)
        self.assertEqual(nxt, self.at(2027, 2, 28))
        nxt2 = next_occurrence("monthly:31", nxt, ZONE)
        self.assertEqual(nxt2, self.at(2027, 3, 31))

    def test_monthly_year_rollover(self):
        nxt = next_occurrence("monthly:23", self.at(2027, 12, 23), ZONE)
        self.assertEqual(nxt, self.at(2028, 1, 23))

    def test_yearly(self):
        nxt = next_occurrence("yearly:10-30", self.at(2027, 10, 30), ZONE)
        self.assertEqual(nxt, self.at(2028, 10, 30))

    def test_yearly_feb29_clamped(self):
        nxt = next_occurrence("yearly:02-29", self.at(2028, 2, 29), ZONE)
        self.assertEqual(nxt, self.at(2029, 2, 28))

    def test_strictly_after(self):
        # та же дата/время не считается следующим срабатыванием
        due = self.at(2027, 2, 23)
        self.assertGreater(next_occurrence("monthly:23", due, ZONE), due)

    def test_unknown_rrule(self):
        with self.assertRaises(ValueError):
            next_occurrence("weekly:5", self.at(2027, 1, 23), ZONE)


if __name__ == "__main__":
    unittest.main()
