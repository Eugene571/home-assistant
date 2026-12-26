"""Допуск: кто и при каких условиях может обращаться к агенту (проверка до LLM)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiogram.types import Message


@dataclass
class Decision:
    allowed: bool
    addressed: bool = True  # в группе: сообщение адресовано боту
    reason: str = ""


class Admission:
    def __init__(
        self,
        allowed: set[int],
        group_chat_id: int | None,
        bot_id: int,
        bot_username: str,
        aliases: list[str] | tuple[str, ...] = (),
    ) -> None:
        self.allowed = set(allowed)
        self.group_chat_id = group_chat_id
        self.bot_id = bot_id
        self.bot_username = (bot_username or "").lower()
        self.aliases = sorted({a.strip().lstrip("@").lower() for a in aliases if a and a.strip()}, key=len, reverse=True)

    def decide(self, m: "Message") -> Decision:
        user = m.from_user
        if user is None or user.is_bot:
            return Decision(False, reason="no user / bot")

        is_allowed = user.id in self.allowed

        if m.chat.type == "private":
            # /start доступен всем — чтобы человек узнал свой user_id для allowlist
            if not is_allowed and not (m.text or "").startswith("/start"):
                return Decision(False, reason=f"user {user.id} not in allowlist")
            return Decision(True)

        if self.group_chat_id is not None and m.chat.id != self.group_chat_id:
            return Decision(False, reason=f"other chat {m.chat.id}")
        if not is_allowed:
            return Decision(False, reason=f"user {user.id} not in allowlist")
        addressed = self._addressed(m)
        return Decision(True, addressed, "" if addressed else "not addressed")

    def _addressed(self, m: "Message") -> bool:
        if self.is_reply_to_bot(m):
            return True
        return self.addressed_text(m.text or m.caption or "")

    def is_reply_to_bot(self, m: "Message") -> bool:
        replied = m.reply_to_message
        return bool(replied and replied.from_user and replied.from_user.id == self.bot_id)

    def addressed_text(self, text: str) -> bool:
        """Команда, @упоминание или алиас в начале («Добби, …»)."""
        t = (text or "").lower().strip()
        if t.startswith("/"):
            return True
        for alias in self.aliases:
            if t.startswith(alias) and (len(t) == len(alias) or not t[len(alias)].isalnum()):
                return True
        if self.bot_username and f"@{self.bot_username}" in t:
            return True
        return False

    def strip_address(self, text: str) -> str:
        """Убирает алиас/@упоминание в начале, чтобы агент получил только смысл сообщения."""
        t = (text or "").strip()
        low = t.lower()
        for alias in self.aliases:
            if low.startswith(alias) and (len(t) == len(alias) or not t[len(alias)].isalnum()):
                t = t[len(alias):].lstrip(" \t,;:.!-–—?") if len(t) > len(alias) else ""
                break
        if self.bot_username:
            t = re.sub(f"@{re.escape(self.bot_username)}", "", t, count=1, flags=re.I)
        return t.strip()
