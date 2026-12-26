"""Markdown -> Telegram HTML и резка по 4096."""
from __future__ import annotations

import unittest

from app.bot.outbound import TG_LIMIT, md_to_html, split_html


class MdToHtml(unittest.TestCase):
    def test_inline(self):
        self.assertEqual(md_to_html("**жирный** и *курсив*, `код`"), "<b>жирный</b> и <i>курсив</i>, <code>код</code>")

    def test_escape(self):
        self.assertEqual(md_to_html("a < b & c > d"), "a &lt; b &amp; c &gt; d")

    def test_fence_protects_markup(self):
        out = md_to_html("Текст\n```python\nprint('<b>')  # **не жирный**\n```\nконец")
        self.assertIn('<pre><code class="language-python">print(\'&lt;b&gt;\')  # **не жирный**</code></pre>', out)
        self.assertTrue(out.startswith("Текст"))
        self.assertTrue(out.endswith("конец"))

    def test_inline_code_keeps_markdown(self):
        self.assertEqual(md_to_html("`**x**`"), "<code>**x**</code>")

    def test_header_and_bullets(self):
        self.assertEqual(md_to_html("# Заголовок\n- один\n- два"), "<b>Заголовок</b>\n• один\n• два")

    def test_link_escapes_ampersand(self):
        self.assertEqual(
            md_to_html("[пример](https://example.com/?a=1&b=2)"),
            '<a href="https://example.com/?a=1&amp;b=2">пример</a>',
        )

    def test_strike_and_hr(self):
        self.assertIn("<s>старое</s>", md_to_html("~~старое~~"))
        self.assertNotIn("---", md_to_html("текст\n---\nещё"))

    def test_empty(self):
        self.assertEqual(md_to_html(""), "")
        self.assertEqual(md_to_html(None), "")


class SplitHtml(unittest.TestCase):
    def test_short(self):
        self.assertEqual(split_html("привет"), ["привет"])
        self.assertEqual(split_html(""), [])

    def test_paragraphs(self):
        a, b = "а" * 3000, "б" * 3000
        parts = split_html(a + "\n\n" + b)
        self.assertEqual(parts, [a, b])

    def test_long_line_split_by_words(self):
        words = ("слово " * 2000).strip()  # ~12k символов
        parts = split_html(words)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= TG_LIMIT for p in parts))
        self.assertEqual(" ".join(parts).split(), words.split())

    def test_hard_split_unbreakable(self):
        parts = split_html("x" * 10000)
        self.assertEqual([len(p) for p in parts], [4096, 4096, 1808])


if __name__ == "__main__":
    unittest.main()
