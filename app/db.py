"""SQLite (WAL): общая база бота и MCP-сервера инструментов."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
  chat_id     INTEGER NOT NULL,
  thread_id   INTEGER NOT NULL DEFAULT 0,
  session_id  TEXT    NOT NULL,
  generation  INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT    NOT NULL,
  updated_at  TEXT    NOT NULL,
  PRIMARY KEY (chat_id, thread_id)
);

CREATE TABLE IF NOT EXISTS reminders (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id     INTEGER NOT NULL,
  thread_id   INTEGER NOT NULL DEFAULT 0,
  due_at      TEXT    NOT NULL,   -- ISO 8601 в UTC
  text        TEXT    NOT NULL,
  created_by  TEXT,
  status      TEXT    NOT NULL DEFAULT 'active',  -- active | sent | cancelled | expired
  created_at  TEXT    NOT NULL,
  sent_at     TEXT,
  rrule       TEXT                -- повтор: 'monthly:23' | 'yearly:11-02' (см. app/reminders/recurrence.py)
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(status, due_at);

CREATE TABLE IF NOT EXISTS usage (
  ts     TEXT NOT NULL,           -- ISO UTC
  input  INTEGER NOT NULL DEFAULT 0,
  output INTEGER NOT NULL DEFAULT 0,
  total  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage(ts);

CREATE TABLE IF NOT EXISTS quota_calib (
  kind  TEXT PRIMARY KEY,          -- '5h' | '7d'
  total INTEGER NOT NULL,          -- потребление окна в момент 429 = лимит
  ts    TEXT NOT NULL
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(reminders)")}
    if "rrule" not in cols:  # миграция старой базы (roadmap: повторяющиеся напоминания)
        conn.execute("ALTER TABLE reminders ADD COLUMN rrule TEXT")
        conn.commit()
    return conn
