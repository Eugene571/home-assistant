"""Учёт квоты: окна, калибровка по 429."""
from __future__ import annotations

import unittest
from datetime import timedelta

from app.agent.usage import UsageStore
from app.db import connect
from app.timeutil import now_utc, to_utc_iso


def fresh() -> UsageStore:
    conn = connect(":memory:")
    return UsageStore(conn)


class UsageStoreTest(unittest.TestCase):
    def test_windows(self):
        u = fresh()
        u.record(10, 5, 15)
        self.assertEqual(u.tokens_since(timedelta(hours=1)), 15)
        self.assertEqual(u.tokens_since(timedelta(hours=5)), 15)
        self.assertEqual(u.tokens_since(timedelta(days=7)), 15)

    def test_old_records_not_counted(self):
        conn = connect(":memory:")
        u = UsageStore(conn)
        old = to_utc_iso(now_utc() - timedelta(hours=6))
        conn.execute("INSERT INTO usage(ts, total) VALUES (?, 100)", (old,))
        conn.commit()
        u.record(0, 0, 7)
        self.assertEqual(u.tokens_since(timedelta(hours=5)), 7)  # старые 100 не попадают в 5ч-окно
        self.assertEqual(u.tokens_since(timedelta(days=7)), 107)

    def test_calibration_keeps_max(self):
        u = fresh()
        u.calibrate("5h", 1000)
        self.assertEqual(u.calibrated("5h"), 1000)
        u.calibrate("5h", 800)
        self.assertEqual(u.calibrated("5h"), 1000)  # максимум из наблюдений
        u.calibrate("5h", 1200)
        self.assertEqual(u.calibrated("5h"), 1200)
        self.assertIsNone(u.calibrated("7d"))

    def test_note_limit_hit(self):
        u = fresh()
        u.note_limit_hit("Usage limit reached for 5 hour. reset at ...", 900, 5000)
        self.assertEqual(u.calibrated("5h"), 900)
        self.assertIsNone(u.calibrated("7d"))
        u.note_limit_hit("Usage limit reached for week", 0, 70000)
        self.assertEqual(u.calibrated("7d"), 70000)

    def test_zero_ignored(self):
        u = fresh()
        u.note_limit_hit("for 5 hour", 0, 0)
        self.assertIsNone(u.calibrated("5h"))


if __name__ == "__main__":
    unittest.main()
