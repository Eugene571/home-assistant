"""Замер md_to_html/split_html на «неудобных» входах: не должно быть катастрофического бэктрекинга."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.bot.outbound import md_to_html, split_html  # noqa: E402

cases = {
    "stars": "*" * 20000,
    "underscores": "_" * 20000,
    "bold_pairs": "**" * 5000,
    "italic_words": " ".join(["*word*"] * 3000),
    "fences_unmatched": "```" * 3000,
    "fences_pairs": "```py\nx=1\n```\n" * 1000,
    "headers": "\n".join("# h%d" % i for i in range(3000)),
    "mixed": "**bold** *it* `code` [l](https://x.y) ~s~ - item\n" * 2000,
    "links_noclose": "[text](https://" * 2000,
}
for name, s in cases.items():
    t = time.perf_counter()
    out = md_to_html(s)
    dt = time.perf_counter() - t
    print(f"{name:16s} {len(s):7d} -> {dt * 1000:8.1f} ms")
t = time.perf_counter()
parts = split_html("слово " * 50000)
print("split 350k chars", len(parts), f"{(time.perf_counter() - t) * 1000:.1f} ms")
