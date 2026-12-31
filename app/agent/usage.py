"""Локальный учёт квоты z.ai: токены за скользящие окна + калибровка лимита по 429."""
from __future__ import annotations

import sqlite3
from datetime import timedelta

from app.timeutil import now_utc, to_utc_iso


class UsageStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def record(self, input_tokens: int, output_tokens: int, total_tokens: int) -> None:
        self.conn.execute(
            "INSERT INTO usage(ts, input, output, total) VALUES (?,?,?,?)",
            (to_utc_iso(now_utc()), int(input_tokens), int(output_tokens), int(total_tokens)),
        )
        self.conn.commit()

    def tokens_since(self, delta: timedelta) -> int:
        since = to_utc_iso(now_utc() - delta)
        row = self.conn.execute("SELECT COALESCE(SUM(total), 0) AS s FROM usage WHERE ts >= ?", (since,)).fetchone()
        return int(row["s"])

    def calibrate(self, kind: str, total: int) -> None:
        """Лимит окна = потребление в момент 429. Держим максимум из наблюдений."""
        if total <= 0:
            return
        self.conn.execute(
            "INSERT INTO quota_calib(kind, total, ts) VALUES (?,?,?) "
            "ON CONFLICT(kind) DO UPDATE SET total=MAX(total, excluded.total), ts=excluded.ts",
            (kind, int(total), to_utc_iso(now_utc())),
        )
        self.conn.commit()

    def calibrated(self, kind: str) -> int | None:
        row = self.conn.execute("SELECT total FROM quota_calib WHERE kind=?", (kind,)).fetchone()
        return int(row["total"]) if row else None

    def note_limit_hit(self, error_text: str, used_5h: int, used_7d: int) -> None:
        """429: потребление окна в момент исчерпания ≈ лимит этого окна."""
        text = (error_text or "").lower()
        if "week" in text:
            self.calibrate("7d", used_7d)
        elif "5 hour" in text or "5-hour" in text:
            self.calibrate("5h", used_5h)
