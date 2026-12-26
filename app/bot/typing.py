"""Telegram «печатает…» пока агент работает."""
from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiogram import Bot


class Typing:
    def __init__(self, bot: "Bot", chat_id: int, thread_id: int | None = None, interval: float = 4.0) -> None:
        self.bot, self.chat_id, self.thread_id, self.interval = bot, chat_id, thread_id, interval
        self._task: asyncio.Task | None = None

    async def __aenter__(self) -> "Typing":
        self._task = asyncio.create_task(self._loop())
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _loop(self) -> None:
        kwargs = {"message_thread_id": self.thread_id} if self.thread_id else {}
        while True:
            try:
                await self.bot.send_chat_action(self.chat_id, action="typing", **kwargs)
            except Exception:
                pass
            await asyncio.sleep(self.interval)
