"""Парсер '/remind <когда> <текст>'. now = пятница 2026-12-25 22:00 Moscow."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.reminders.parse import ParseError, parse_reminder

try:
    ZONE = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:  # Windows без пакета tzdata: у Москвы нет DST, фиксированный сдвиг эквивалентен
    ZONE = timezone(timedelta(hours=3))

NOW = datetime(2026, 12, 25, 22, 0, tzinfo=ZONE)


def at(day, month, h, m, year=2026) -> datetime:
    return datetime(year, month, day, h, m, tzinfo=ZONE)


class ParseReminder(unittest.TestCase):
    def check(self, args: str, due: datetime, text: str) -> None:
        self.assertEqual(parse_reminder(args, NOW, ZONE), (due, text))

    def test_time_today_and_tomorrow(self):
        self.check("15:00 купить хлеб", at(26, 12, 15, 0), "купить хлеб")  # 15:00 уже прошло
        self.check("23:30 позвонить", at(25, 12, 23, 30), "позвонить")

    def test_relative(self):
        self.check("1h чай", at(25, 12, 23, 0), "чай")
        self.check("1h30m x y", at(25, 12, 23, 30), "x y")
        self.check("45m x", at(25, 12, 22, 45), "x")
        self.check("2d x", at(27, 12, 22, 0), "x")
        self.check("1.5ч x", at(25, 12, 23, 30), "x")
        self.check("30мин x", at(25, 12, 22, 30), "x")

    def test_day_words(self):
        self.check("завтра 9:00 собрание", at(26, 12, 9, 0), "собрание")
        self.check("послезавтра x", at(27, 12, 9, 0), "x")
        self.check("сегодня 23:00 x", at(25, 12, 23, 0), "x")

    def test_weekdays(self):
        self.check("вт 10:00 x", at(29, 12, 10, 0), "x")  # первый вторник после пятницы 25.12
        self.check("понедельник x", at(28, 12, 9, 0), "x")
        self.check("во вторник 10:00 x", at(29, 12, 10, 0), "x")
        self.check("пт 10:00 x", at(1, 1, 10, 0, 2027), "x")  # сегодня пятница, но время прошло

    def test_dates(self):
        self.check("31.12 12:00 x", at(31, 12, 12, 0), "x")
        self.check("31.12.2027 x", at(31, 12, 9, 0, 2027), "x")
        self.check("2026-12-26 15:00 x", at(26, 12, 15, 0), "x")
        self.check("2026-12-26T15:00 x", at(26, 12, 15, 0), "x")
        self.check("2027-01-01 x", at(1, 1, 9, 0, 2027), "x")

    def test_errors(self):
        for args in (None, "", "   ", "15:00", "foo bar", "30.02.2027 x", "сегодня 10:00 x", "0m x"):
            with self.assertRaises(ParseError, msg=repr(args)):
                parse_reminder(args, NOW, ZONE)

    def test_naive_now_is_localized(self):
        due, text = parse_reminder("1h x", NOW.replace(tzinfo=None), ZONE)
        self.assertEqual((due, text), (at(25, 12, 23, 0), "x"))


if __name__ == "__main__":
    unittest.main()
