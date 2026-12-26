"""Допуск и распознавание обращения (алиас «Добби», @упоминание, ответ боту)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.bot.admission import Admission

A = Admission({1, 2}, -100, 99, "im_dobby_home_bot", ["Добби", "dobby", "@добби"])


def msg(text, uid=1, chat=-100, ctype="supergroup", reply_to_bot=False):
    replied = SimpleNamespace(from_user=SimpleNamespace(id=99 if reply_to_bot else 5)) if reply_to_bot else None
    return SimpleNamespace(
        text=text, caption=None, reply_to_message=replied,
        from_user=SimpleNamespace(id=uid, is_bot=False, full_name="X"),
        chat=SimpleNamespace(id=chat, type=ctype),
    )


class Addressed(unittest.TestCase):
    def test_alias(self):
        self.assertTrue(A.addressed_text("Добби, сколько сейчас времени?"))
        self.assertTrue(A.addressed_text("добби? погода"))
        self.assertTrue(A.addressed_text("Dobby! привет"))
        self.assertFalse(A.addressed_text("Доббист"))
        self.assertFalse(A.addressed_text("привет, добби"))

    def test_mentions_and_commands(self):
        self.assertTrue(A.addressed_text("@IM_Dobby_home_bot привет"))
        self.assertTrue(A.addressed_text("/status"))
        self.assertFalse(A.addressed_text("просто текст"))

    def test_strip(self):
        self.assertEqual(A.strip_address("Добби, сколько времени?"), "сколько времени?")
        self.assertEqual(A.strip_address("@im_dobby_home_bot привет, кто ты?"), "привет, кто ты?")
        self.assertEqual(A.strip_address("dobby! погода?"), "погода?")
        self.assertEqual(A.strip_address("Добби"), "")
        self.assertEqual(A.strip_address("Доббист"), "Доббист")


class Decide(unittest.TestCase):
    def test_group_rules(self):
        d = A.decide(msg("Добби, время?"))
        self.assertTrue(d.allowed and d.addressed)
        d = A.decide(msg("просто болтовня в группе"))
        self.assertTrue(d.allowed and not d.addressed)
        d = A.decide(msg("Добби, время?", uid=3))
        self.assertFalse(d.allowed)
        d = A.decide(msg("Добби, время?", chat=-200))
        self.assertFalse(d.allowed)
        self.assertTrue(d.reason.startswith("other chat"))

    def test_reply_to_bot_counts(self):
        self.assertTrue(A.decide(msg("а сейчас?", reply_to_bot=True)).addressed)

    def test_private(self):
        self.assertTrue(A.decide(msg("привет", chat=1, ctype="private")).allowed)
        self.assertTrue(A.decide(msg("/start", uid=7, chat=7, ctype="private")).allowed)
        self.assertFalse(A.decide(msg("привет", uid=7, chat=7, ctype="private")).allowed)


if __name__ == "__main__":
    unittest.main()
