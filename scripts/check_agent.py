"""Проверка агента DSH без Telegram: python scripts/check_agent.py ["промпт"]

Стартует рантайм через SDK с теми же настройками, что и бот, и отправляет короткий промпт.
Коды возврата: 0 — ответ получен, 1 — агент не стартовал, 2 — ошибка при выполнении.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.harness import AgentHarness  # noqa: E402
from app.config import Settings  # noqa: E402


async def main(prompt: str) -> int:
    settings = Settings()
    settings.resolve_paths()
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("deepseek_harness.runtime").setLevel(logging.INFO)
    print(f"dsh_home={settings.dsh_home}\ncwd={settings.workspace_dir}\nmodel={settings.zai_provider}/{settings.zai_model}")
    harness = AgentHarness(settings)
    try:
        await harness.start()
    except Exception as e:  # noqa: BLE001
        print(f"START FAILED: {type(e).__name__}: {e}")
        return 1
    print("AGENT STARTED")
    try:
        session_id = f"check-agent-{int(time.time())}"  # новый id при каждом запуске: существующую сессию SDK не даёт создать повторно
        result = await harness.run(prompt, session_id=session_id, time_zone=settings.timezone, is_new=True)
        print(f"finish_reason={result.finish_reason}\n---\n{result.text[:800]}")
        return 0 if result.ok else 2
    except Exception as e:  # noqa: BLE001
        print(f"RUN FAILED: {type(e).__name__}: {e}")
        return 2
    finally:
        await harness.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(" ".join(sys.argv[1:]) or "Ответь ровно одним словом: готово.")))
