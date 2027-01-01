"""Точка входа: python -m app.main"""
from __future__ import annotations

import asyncio
import logging
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from pydantic import ValidationError

from app.agent.harness import AgentHarness, HarnessUnavailable
from app.agent.sessions import SessionStore
from app.agent.usage import UsageStore
from app.bot.admission import Admission
from app.bot.handlers import router
from app.bot.outbound import md_to_html, send_long
from app.config import Settings
from app.context import Context
from app.db import connect
from app.monitor import Monitor
from app.reminders.scheduler import ReminderScheduler
from app.reminders.store import ReminderStore
from app.timeutil import now_utc, tz

log = logging.getLogger("assistant")


def _make_sender(bot: Bot, zone):
    async def send(row, missed: bool) -> None:
        text = f"⏰ {row['text']}"
        by = row["created_by"] or ""
        if by and by != "agent":
            text += f"\n— {by}"
        if missed:
            text += "\n\n_(прислано с задержкой: бот был недоступен)_"
        await send_long(bot, row["chat_id"], md_to_html(text), thread_id=row["thread_id"] or None)

    return send


def _make_bot(token: str, proxy: str | None) -> Bot:
    """Без прокси — обычный Bot; с прокси — AiohttpSession(proxy=...) (для socks5 нужен пакет aiohttp-socks)."""
    if not proxy:
        return Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        from aiogram.client.session.aiohttp import AiohttpSession
        session = AiohttpSession(proxy=proxy)
    except ImportError as e:  # aiohttp-socks не установлен
        raise SystemExit(f"TELEGRAM_PROXY={proxy!r} требует пакет aiohttp-socks: pip install -e '.[proxy]' ({e})") from e
    except ValidationError as e:  # aiohttp без поддержки socks: "Only http proxies are allowed"
        raise SystemExit(f"Прокси {proxy!r} не принят aiogram (для socks5 нужен aiohttp-socks): pip install -e '.[proxy]' ({e})") from e
    return Bot(token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


async def main() -> None:
    settings = Settings()
    settings.resolve_paths()
    fmt = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    logging.basicConfig(level=settings.log_level.upper(), format=fmt)
    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(settings.log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(fmt))
    logging.getLogger().addHandler(file_handler)  # те же строки, что в консоли, — в файл
    logging.getLogger("deepseek_harness.runtime").setLevel(logging.INFO)  # stderr рантайма dsh
    if not settings.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN не задан в .env")
    if settings.https_proxy:
        import os
        os.environ["HTTPS_PROXY"] = os.environ["https_proxy"] = settings.https_proxy  # z.ai и поиск через прокси

    bot = _make_bot(settings.telegram_bot_token, settings.telegram_proxy)
    me = await bot.me()
    conn = connect(settings.db_path)
    zone = tz(settings.timezone)
    sessions = SessionStore(conn)
    reminders = ReminderStore(conn)
    usage = UsageStore(conn)
    admission = Admission(settings.allowed_user_ids, settings.group_chat_id, me.id, me.username or "", settings.aliases)

    harness = AgentHarness(settings)
    monitor = Monitor(settings, zone)
    agent_ok = False
    if settings.agent_enabled:
        try:
            await harness.start()
            agent_ok = True
        except HarnessUnavailable as e:
            log.error("Агент выключен: %s", e)
    else:
        log.warning("AGENT_ENABLED=false — бот работает без агента")

    ctx = Context(
        settings=settings,
        admission=admission,
        sessions=sessions,
        reminders=reminders,
        usage=usage,
        harness=harness,
        monitor=monitor,
        zone=zone,
        started_at=now_utc(),
        bot_username=me.username or "",
        agent_enabled=agent_ok,
    )
    scheduler = ReminderScheduler(reminders, send=_make_sender(bot, zone), zone=zone)
    await scheduler.start()
    await monitor.startup_report(bot)  # алерт, если прошлый процесс не завершился чисто
    monitor.start_digest(bot, reminders)

    dp = Dispatcher()
    dp["ctx"] = ctx
    dp.include_router(router)

    if not settings.allowed_user_ids:
        log.warning("ALLOWED_USER_IDS пуст: никто не пройдёт allowlist (кроме /start в личке)")
    await bot.delete_webhook(drop_pending_updates=True)
    log.info(
        "Бот @%s запущен (id=%s); агент: %s; лог: %s%s", me.username, me.id, "включён" if agent_ok else "выключен",
        settings.log_file, f"; прокси {settings.telegram_proxy}" if settings.telegram_proxy else "",
    )
    try:
        await dp.start_polling(bot)
    finally:
        monitor.stop_digest()
        await scheduler.stop()
        await harness.close()
        await bot.session.close()
        monitor.mark_clean_shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
