"""Чат/топик -> session_id DSH (одна общая сессия на чат)."""
from __future__ import annotations

import sqlite3

from app.timeutil import now_utc, to_utc_iso


class SessionStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def key(chat_id: int, thread_id: int | None = 0) -> str:
        return f"tg_{abs(int(chat_id))}_{int(thread_id or 0)}"

    def get(self, chat_id: int, thread_id: int | None = 0) -> str | None:
        row = self.conn.execute(
            "SELECT session_id FROM chats WHERE chat_id=? AND thread_id=?",
            (int(chat_id), int(thread_id or 0)),
        ).fetchone()
        return row["session_id"] if row else None

    def ensure(self, chat_id: int, thread_id: int | None = 0) -> tuple[str, bool]:
        """Возвращает (session_id, is_new). Новая сессия — первое обращение к чату."""
        sid = self.get(chat_id, thread_id)
        if sid:
            return sid, False
        gen = 1
        sid = f"{self.key(chat_id, thread_id)}_g{gen}"
        now = to_utc_iso(now_utc())
        self.conn.execute(
            "INSERT OR IGNORE INTO chats(chat_id, thread_id, session_id, generation, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (int(chat_id), int(thread_id or 0), sid, gen, now, now),
        )
        self.conn.commit()
        return self.get(chat_id, thread_id) or sid, True

    def reset(self, chat_id: int, thread_id: int | None = 0) -> str:
        """Новая сессия для чата (история старой остаётся в DSH_HOME)."""
        row = self.conn.execute(
            "SELECT generation FROM chats WHERE chat_id=? AND thread_id=?",
            (int(chat_id), int(thread_id or 0)),
        ).fetchone()
        gen = (row["generation"] if row else 0) + 1
        sid = f"{self.key(chat_id, thread_id)}_g{gen}"
        now = to_utc_iso(now_utc())
        self.conn.execute(
            "INSERT INTO chats(chat_id, thread_id, session_id, generation, created_at, updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(chat_id, thread_id) DO UPDATE SET session_id=excluded.session_id, generation=excluded.generation, updated_at=excluded.updated_at",
            (int(chat_id), int(thread_id or 0), sid, gen, now, now),
        )
        self.conn.commit()
        return sid
