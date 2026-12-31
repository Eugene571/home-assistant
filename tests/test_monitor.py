"""Мониторинг: чистые функции формирования алертов и сводки."""
from __future__ import annotations

import unittest

from app.monitor import disk_info, format_log_tail, format_uptime, mem_info


class LogTail(unittest.TestCase):
    def test_prefers_error_lines_and_escapes(self):
        lines = ["INFO всё хорошо"] * 60 + ["ERROR boom <x> & y", "Traceback (most recent call last):"]
        out = format_log_tail(lines)
        self.assertIn("ERROR boom &lt;x&gt; &amp; y", out)
        self.assertNotIn("INFO всё хорошо", out)
        self.assertTrue(out.startswith("Последние строки лога:\n<pre>"))

    def test_falls_back_to_tail_and_empty(self):
        out = format_log_tail(["INFO a", "INFO b"])
        self.assertIn("INFO a", out)
        self.assertEqual(format_log_tail([]), "")


class Uptime(unittest.TestCase):
    def test(self):
        self.assertEqual(format_uptime(90061), "1д 1ч 1м")
        self.assertEqual(format_uptime(3661), "1ч 1м")
        self.assertEqual(format_uptime(59), "0ч 0м")


class SystemInfo(unittest.TestCase):
    def test_no_crash(self):
        from pathlib import Path
        self.assertIsInstance(disk_info(Path(".")), str)
        self.assertIsInstance(mem_info(), str)


if __name__ == "__main__":
    unittest.main()
