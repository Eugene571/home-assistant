"""Компактная timeline журнала сессии DSH (*.jsonl.zstd) без тяжёлых данных (картинки, длинные тексты).

python scripts/dump_session.py <путь к session.v4.jsonl.zstd> [--tail N] [--grep текст]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import zstandard


def main() -> int:
    args = sys.argv[1:]
    path = next((a for a in args if not a.startswith("--")), None)
    if not path:
        print(__doc__)
        return 1
    tail = int(args[args.index("--tail") + 1]) if "--tail" in args else 60
    needle = args[args.index("--grep") + 1].lower() if "--grep" in args else None

    rows: list[str] = []
    with open(path, "rb") as fh:
        reader = zstandard.ZstdDecompressor().stream_reader(fh)
        import io

        for raw in io.TextIOWrapper(reader, encoding="utf-8"):
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            t = ev.get("type", "?")
            data = ev.get("data") or {}
            ts = ev.get("time")
            when = datetime.fromtimestamp(ts / 1000).strftime("%d.%m %H:%M:%S") if isinstance(ts, (int, float)) else "--:--"
            info = ""
            if t in ("user/message", "assistant/message", "tool/result"):
                msg = data.get("message") or data
                content = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(content, str):
                    info = content[:160].replace("\n", " ")
                elif isinstance(content, list):
                    kinds = [c.get("type", "?") for c in content if isinstance(c, dict)]
                    texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
                    info = f"[{','.join(kinds)}] " + " ".join(texts)[:150].replace("\n", " ")
                if t == "tool/result":
                    info = f"tool={msg.get('toolCallId', '?')[:12]} error={'yes' if msg.get('isError') else 'no'} " + info[:80]
            elif t == "tool/call":
                info = f"{data.get('name')} {str(data.get('arguments'))[:120]}"
            elif t == "turn/end":
                info = json.dumps(data.get("reason"), ensure_ascii=False)[:200]
            elif t in ("turn/start", "step/start", "step/end"):
                info = f"turn={data.get('turn')} step={data.get('step', '')}"
            elif t in ("request/header",):
                cfg = (data.get("header") or {}).get("config") or {}
                info = f"{cfg.get('provider')}/{cfg.get('model')} tools={len((data.get('header') or {}).get('tools') or [])}"
            elif t.startswith("session/") or t in ("request/context",):
                info = json.dumps(data, ensure_ascii=False)[:120]
            else:
                info = json.dumps(data, ensure_ascii=False)[:160]
            line = f"{ev.get('seq', '?'):>5} {when} {t:22s} {info}"
            if needle and needle not in line.lower():
                continue
            rows.append(line)
    for line in rows[-tail:]:
        print(line)
    print(f"-- events: {len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
