"""Общее состояние, которое получают все хендлеры через dp["ctx"]."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from app.agent.harness import AgentHarness
from app.agent.sessions import SessionStore
from app.agent.usage import UsageStore
from app.bot.admission import Admission
from app.config import Settings
from app.monitor import Monitor
from app.reminders.store import ReminderStore


@dataclass
class Context:
    settings: Settings
    admission: Admission
    sessions: SessionStore
    reminders: ReminderStore
    harness: AgentHarness
    usage: UsageStore
    monitor: Monitor
    zone: ZoneInfo
    started_at: datetime
    bot_username: str
    agent_enabled: bool
    paused_until: datetime | None = None  # до этого времени агент не дёргаем (квота провайдера)
    _locks: dict[tuple[int, int], asyncio.Lock] = field(default_factory=dict, repr=False)

    def lock(self, chat_id: int, thread_id: int) -> asyncio.Lock:
        """Один запрос к агенту на чат одновременно."""
        return self._locks.setdefault((chat_id, thread_id), asyncio.Lock())
