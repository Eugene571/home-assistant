"""Напоминания в SQLite; единый store для бота и MCP-сервера."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from app.timeutil import fmt_local, now_utc, parse_iso, to_utc_iso


class ReminderStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def add(
        self, chat_id: int, thread_id: int | None, due_at: datetime, text: str,
        created_by: str | None = None, rrule: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO reminders(chat_id, thread_id, due_at, text, created_by, created_at, rrule) VALUES (?,?,?,?,?,?,?)",
            (int(chat_id), int(thread_id or 0), to_utc_iso(due_at), text.strip()[:1000], created_by, to_utc_iso(now_utc()), rrule),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def active(self, chat_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM reminders WHERE chat_id=? AND status='active' ORDER BY due_at", (int(chat_id),)
        ).fetchall()

    def active_all(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM reminders WHERE status='active' ORDER BY due_at").fetchall()

    def sent_since(self, delta: timedelta) -> int:
        since = to_utc_iso(now_utc() - delta)
        row = self.conn.execute("SELECT COUNT(*) AS n FROM reminders WHERE status='sent' AND sent_at >= ?", (since,)).fetchone()
        return int(row["n"])

    def due(self, now: datetime) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM reminders WHERE status='active' AND due_at <= ? ORDER BY due_at", (to_utc_iso(now),)
        ).fetchall()

    def cancel(self, reminder_id: int, chat_id: int | None = None) -> str | None:
        row = self.conn.execute("SELECT * FROM reminders WHERE id=?", (int(reminder_id),)).fetchone()
        if not row or row["status"] != "active":
            return None
        if chat_id is not None and row["chat_id"] != int(chat_id):
            return None
        self._set_status(row["id"], "cancelled")
        return row["text"]

    def cancel_by_text(self, chat_id: int, query: str) -> list[str]:
        q = query.lower().strip()
        if not q:
            return []
        hits = [r for r in self.active(chat_id) if q in r["text"].lower()]
        for r in hits:
            self._set_status(r["id"], "cancelled")
        return [r["text"] for r in hits]

    def mark_sent(self, reminder_id: int) -> None:
        self.conn.execute("UPDATE reminders SET status='sent', sent_at=? WHERE id=?", (to_utc_iso(now_utc()), int(reminder_id)))
        self.conn.commit()

    def expire(self, reminder_id: int) -> None:
        self._set_status(reminder_id, "expired")

    def _set_status(self, reminder_id: int, status: str) -> None:
        self.conn.execute("UPDATE reminders SET status=? WHERE id=?", (status, int(reminder_id)))
        self.conn.commit()

    @staticmethod
    def format(rows: Iterable[sqlite3.Row], zone: ZoneInfo) -> str:
        rows = list(rows)
        if not rows:
            return "Активных напоминаний нет."
        return "\n".join(
            f"{r['id']}. {fmt_local(parse_iso(r['due_at']), zone, with_year=True)} — {'🔁 ' if r['rrule'] else ''}{r['text']}"
            for r in rows
        )
