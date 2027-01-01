"""Хендлеры Telegram: команды без LLM; текст, фото и картинки → агент → ответ."""
from __future__ import annotations

import asyncio
import base64
import html
import logging
import re
import time
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from app.agent.harness import HarnessUnavailable
from app.bot.images import prepare_image, save_inbox
from app.bot.outbound import md_to_html, send_long
from app.bot.typing import Typing
from app.context import Context
from app.reminders.recurrence import describe_rrule
from app.reminders.parse import ParseError, parse_reminder
from app.timeutil import fmt_local

log = logging.getLogger("assistant.bot")
router = Router(name="main")

MAX_IMAGES = 6  # альбомы до 10 фото — больше 6 за раз модели не шлём
ALBUM_WAIT = 1.2  # секунд ждём остальные фото альбома
NO_CAPTION = "(прислал изображение без подписи — кратко опиши, что на нём, и спроси, что нужно сделать)"
DOC_UNSUPPORTED = "Документы пока не умею читать — а вот картинки (jpg/png/webp/gif) вижу отлично, присылайте."

HELP = (
    "🧑‍💻 <b>Команды</b>\n"
    "/new — начать новый диалог (общий для чата)\n"
    "/remind &lt;когда&gt; &lt;текст&gt; — напомнить: 15:00, 1h30m, завтра 9:00, каждый месяц 23 12:00, каждый год 02.11\n"
    "/reminders — список напоминаний (🔁 — повторяющиеся)\n"
    "/quota — остаток квоты z.ai (5-часовое окно и 7 дней)\n"
    "/cancel &lt;№ или слово из текста&gt; — отменить напоминание\n"
    "/status — состояние бота\n\n"
    "Всё остальное — просто напишите боту (можно приложить картинки). В группе он отвечает на команды, "
    "@упоминания, ответы на свои сообщения и на «Добби, …» в начале сообщения; в личке — на всё."
)

# Альбомы: несколько сообщений с одним media_group_id собираем вместе
_albums: dict[str, list[Message]] = {}
_album_tasks: dict[str, asyncio.Task] = {}
_last_hint: dict[int, float] = {}  # chat -> monotonic последней подсказки про «голую» картинку
HINT_INTERVAL = 600
_RE_RESET = re.compile(r"reset at (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")


def _thread_id(m: Message) -> int:
    """Отдельная сессия на топик — только в группах с топиками (forum)."""
    return int(m.message_thread_id) if (m.chat.is_forum and m.message_thread_id) else 0


def _header(m: Message, ctx: Context) -> str:
    """Метаданные для агента: кто и когда написал (агент видит это в начале сообщения)."""
    name = ctx.settings.user_names.get(m.from_user.id) or m.from_user.first_name or m.from_user.full_name
    return f"[chat_id={m.chat.id}; от {name}; {datetime.now(ctx.zone):%d.%m.%Y %H:%M}]\n"


def _uptime(seconds: float) -> str:
    s = int(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, _ = divmod(s, 60)
    return (f"{d}д " if d else "") + f"{h}ч {m}м"


async def _admit(m: Message, ctx: Context) -> tuple[bool, bool]:
    """Допуск сообщения. Возвращает (allowed, addressed); при «чужом» чате подсказывает id."""
    if (
        ctx.settings.monitor_topic_id
        and m.message_thread_id == ctx.settings.monitor_topic_id
        and not (m.text or "").startswith("/")
    ):
        return False, False  # служебный топик мониторинга — только уведомления бота
    decision = ctx.admission.decide(m)
    log.info(
        "Сообщение chat=%s thread=%s user=%s allowed=%s addressed=%s %s",
        m.chat.id, _thread_id(m), m.from_user and m.from_user.id, decision.allowed, decision.addressed,
        decision.reason or "",
    )
    if not decision.allowed:
        if decision.reason.startswith("other chat"):
            await m.reply(
                "Этот чат не в списке разрешённых. Впишите в .env:\n"
                f"<code>GROUP_CHAT_ID={m.chat.id}</code>\n<code>DEFAULT_CHAT_ID={m.chat.id}</code>\nи перезапустите бота."
            )
        return False, False
    return True, decision.addressed


# --- команды -------------------------------------------------------------------

@router.message(CommandStart())
async def cmd_start(m: Message, ctx: Context) -> None:
    ctx.admission.decide(m)  # /start доступен всем — чтобы узнать свой id
    await m.reply(
        HELP
        + f"\n\n🆔 ваш <b>user_id</b>: <code>{m.from_user.id}</code>"
        + f"\n💬 <b>chat_id</b>: <code>{m.chat.id}</code> ({html.escape(m.chat.type)})"
    )


@router.message(Command("help"))
async def cmd_help(m: Message, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    await m.reply(HELP)


@router.message(Command("new"))
async def cmd_new(m: Message, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    sid = ctx.sessions.reset(m.chat.id, _thread_id(m))
    await m.reply(f"🆕 Новый диалог начат. Прошлый контекст забыт (сессия <code>{html.escape(sid)}</code>).")


@router.message(Command("status"))
async def cmd_status(m: Message, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    tid = _thread_id(m)
    sid = ctx.sessions.get(m.chat.id, tid) or "—"
    now = datetime.now(timezone.utc)
    busy = ctx.lock(m.chat.id, tid).locked()
    await m.reply(
        f"⚙️ <b>Статус</b>\n"
        f"Агент: {'✅ включён' if ctx.agent_enabled else '❌ выключен'} "
        f"({html.escape(ctx.settings.zai_provider)}/{html.escape(ctx.settings.zai_model)})\n"
        f"Очередь чата: {'⏳ занята — агент обрабатывает запрос' if busy else 'свободна'}\n"
        f"Uptime: {_uptime((now - ctx.started_at).total_seconds())}\n"
        f"Сессия: <code>{html.escape(sid)}</code>\n"
        f"Напоминаний активно: {len(ctx.reminders.active(m.chat.id))}\n"
        f"chat_id: <code>{m.chat.id}</code>, thread: <code>{tid}</code>"
    )


@router.message(Command("quota"))
async def cmd_quota(m: Message, ctx: Context) -> None:
    """Остаток квоты z.ai: локальный учёт токенов за окна + калибровка лимита по 429."""
    if not ctx.admission.decide(m).allowed:
        return
    from datetime import timedelta

    def fmt(n: int) -> str:
        return f"{n:,}".replace(",", " ")

    lines = ["📈 <b>Квота z.ai (учёт по токенам)</b>"]
    for label, kind, delta in (("5-часовое окно", "5h", timedelta(hours=5)), ("7 дней", "7d", timedelta(days=7))):
        used = ctx.usage.tokens_since(delta)
        limit = ctx.usage.calibrated(kind)
        if limit:
            left, pct = max(0, limit - used), 100 * max(0, limit - used) // limit
            filled = min(10, 10 * used // max(1, limit))
            lines.append(f"• {label}: {fmt(used)} / ~{fmt(limit)} ток\n  {'▰' * filled}{'▱' * (10 - filled)} осталось ~{pct}%")
        else:
            lines.append(f"• {label}: {fmt(used)} ток (лимит появится после первого исчерпания)")
    if ctx.paused_until:
        lines.append(f"⛔ Лимит исчерпан, сброс ~{fmt_local(ctx.paused_until, ctx.zone, True)}")
    lines.append("<i>приближение: точные лимиты провайдер не публикует — калибруем по факту 429</i>")
    await m.reply("\n".join(lines))


@router.message(Command("remind"))
async def cmd_remind(m: Message, command: CommandObject, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    try:
        due, text, rrule = parse_reminder(command.args, datetime.now(ctx.zone), ctx.zone)
    except ParseError as e:
        await m.reply(f"⚠️ {html.escape(str(e))}")
        return
    rid = ctx.reminders.add(m.chat.id, _thread_id(m), due, text, created_by=m.from_user.full_name, rrule=rrule)
    reply = f"⏰ Напомню {fmt_local(due, ctx.zone, with_year=True)}: {html.escape(text)} (№{rid})"
    if rrule and (d := describe_rrule(rrule)):
        reply += f"\n🔁 Повтор: {d}"
    await m.reply(reply)


@router.message(Command("reminders"))
async def cmd_reminders(m: Message, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    await m.reply("📅 <b>Напоминания</b>\n" + html.escape(ctx.reminders.format(ctx.reminders.active(m.chat.id), ctx.zone)))


@router.message(Command("cancel"))
async def cmd_cancel(m: Message, command: CommandObject, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    arg = (command.args or "").strip()
    if not arg:
        await m.reply("Укажите номер или слово из текста: /cancel 12 или /cancel хлеб")
        return
    if arg.isdigit():
        text = ctx.reminders.cancel(int(arg), m.chat.id)
        if text:
            await m.reply(f"❌ Отменил: {html.escape(text)}")
        else:
            await m.reply(f"Напоминания №{arg} нет среди активных.")
        return
    cancelled = ctx.reminders.cancel_by_text(m.chat.id, arg)
    if not cancelled:
        await m.reply(f"Активных напоминаний со словом «{html.escape(arg)}» не нашлось.")
        return
    await m.reply("❌ Отменил:\n" + "\n".join("• " + html.escape(t) for t in cancelled))


@router.message(Command("stop"))
async def cmd_stop(m: Message, ctx: Context) -> None:
    if not ctx.admission.decide(m).allowed:
        return
    await m.reply("Остановка выполнения пока не поддерживается — дождитесь ответа или используйте /new.")


# --- общий путь к агенту ---------------------------------------------------------

async def _run_agent(m: Message, ctx: Context, content) -> None:
    """Сессия, блокировка чата, вызов агента, ответ. content — str или список content-блоков."""
    chat_id, tid = m.chat.id, _thread_id(m)
    lock = ctx.lock(chat_id, tid)
    if lock.locked():
        await m.reply("⏳ Предыдущий запрос ещё выполняю — подождите ответа.")
        return
    async with lock:
        if not ctx.agent_enabled:
            await m.reply("⚙️ Агент не настроен: нет ключа ZAI_API_KEY или SDK. Команды работают; текст — нет.")
            return
        if ctx.paused_until and datetime.now(ctx.zone) < ctx.paused_until:
            await m.reply(f"⛔ Квота z.ai исчерпана — Добби снова сможет отвечать после {fmt_local(ctx.paused_until, ctx.zone, True)}. Команды (/remind, /reminders) работают.")
            return
        session_id, is_new = ctx.sessions.ensure(chat_id, tid)
        tz_name = str(ctx.zone.key)
        started = time.monotonic()
        async with Typing(m.bot, chat_id, thread_id=tid or None):
            try:
                if is_new:
                    # файловые операции агента ограничены рабочей папкой; настройка сохраняется в сессии
                    await asyncio.wait_for(
                        ctx.harness.run("/permission workspace-write", session_id, tz_name, is_new=True),
                        timeout=ctx.settings.agent_timeout,
                    )
                    is_new = False
                result = await asyncio.wait_for(
                    ctx.harness.run(content, session_id, tz_name, is_new=is_new),
                    timeout=ctx.settings.agent_timeout,
                )
            except asyncio.TimeoutError:
                log.error("Агент не ответил за %d с (сессия %s) — освобождаю очередь", ctx.settings.agent_timeout, session_id)
                await ctx.monitor.record_agent_error(m.bot, "timeout", f"чат {chat_id}")
                await m.reply(
                    f"⚠️ Агент не ответил за {ctx.settings.agent_timeout // 60} мин — отпускаю очередь. "
                    "Попробуйте ещё раз или начните новый диалог: /new"
                )
                return
            except HarnessUnavailable as e:
                await m.reply(f"⚙️ Агент недоступен: {html.escape(str(e))}")
                return
            except Exception as e:  # noqa: BLE001
                log.exception("Ошибка агента")
                await ctx.monitor.record_agent_error(m.bot, "error")
                await m.reply(f"⚠️ Ошибка при обращении к агенту ({type(e).__name__}). Подробности в логах.")
                return
        await ctx.monitor.record_agent_call()
        if result.usage_total:
            ctx.usage.record(0, 0, result.usage_total)
        log.info("Агент ответил за %.1f с (finish=%s, %d симв.)", time.monotonic() - started, result.finish_reason, len(result.text))

    if result.finish_reason not in (None, "completed"):
        log.warning("Агент завершился со статусом %s: %s", result.finish_reason, result.text[:300])
        if result.error and "limit" in result.error.lower():
            # квота провайдера: до её сброса не дёргаем модель, а сразу объясняем
            m_reset = _RE_RESET.search(result.error)
            if m_reset:
                try:
                    ctx.paused_until = datetime.strptime(m_reset.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ctx.zone)
                except ValueError:
                    pass
            until = f" Сброс примерно в {fmt_local(ctx.paused_until, ctx.zone, True)}." if ctx.paused_until else ""
            if ctx.paused_until:
                await ctx.monitor.record_agent_error(m.bot, "quota", f"сброс {fmt_local(ctx.paused_until, ctx.zone, True)}")
            from datetime import timedelta

            ctx.usage.note_limit_hit(
                result.error or "",
                ctx.usage.tokens_since(timedelta(hours=5)),
                ctx.usage.tokens_since(timedelta(days=7)),
            )
            await m.reply(f"⛔ Исчерпан лимит использования z.ai — Ответить не смог.{until} Команды работают.")
            return
        detail = f": {html.escape(result.error[:300])}" if result.error else ""
        await ctx.monitor.record_agent_error(m.bot, "error")
        await m.reply(f"⚠️ Агент не закончил ответ (статус: {html.escape(str(result.finish_reason))}){detail}")
        return
    await send_long(m.bot, chat_id, md_to_html(result.text.strip() or "🤷 Пустой ответ."), reply_to=m.message_id, thread_id=tid or None)


# --- текст -----------------------------------------------------------------------

@router.message(F.text)
async def on_text(m: Message, ctx: Context) -> None:
    ok, addressed = await _admit(m, ctx)
    if not ok or not addressed:
        return
    text = ctx.admission.strip_address(m.text or "")
    if not text:
        return
    if text.startswith("/"):
        await m.reply("Не знаю такую команду. Список — /help")
        return
    ctx.monitor.record_message()
    await _run_agent(m, ctx, _header(m, ctx) + text)


# --- картинки (фото и файлы изображений, включая альбомы) ------------------------

@router.message(F.photo)
async def on_photo(m: Message, ctx: Context) -> None:
    await _on_image(m, ctx)


@router.message(F.document)
async def on_document(m: Message, ctx: Context) -> None:
    mime = (m.document.mime_type or "").lower()
    if not mime.startswith("image/") and not (m.document.file_name or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        ok, _ = await _admit(m, ctx)
        if ok:
            await m.reply(DOC_UNSUPPORTED)
        return
    await _on_image(m, ctx)


async def _on_image(m: Message, ctx: Context) -> None:
    ok, _ = await _admit(m, ctx)
    if not ok:
        return
    if m.media_group_id:
        key = f"{m.chat.id}:{m.media_group_id}"
        _albums.setdefault(key, []).append(m)
        if key not in _album_tasks:
            _album_tasks[key] = asyncio.create_task(_flush_album(key, ctx))
        return
    await _process_images(m, ctx, [m])


async def _flush_album(key: str, ctx: Context) -> None:
    await asyncio.sleep(ALBUM_WAIT)
    msgs = _albums.pop(key, [])
    _album_tasks.pop(key, None)
    if msgs:
        await _process_images(msgs[0], ctx, msgs)


async def _download(bot, file_id: str) -> bytes:
    f = await bot.get_file(file_id)
    buf = await bot.download_file(f.file_path)
    return buf.getvalue() if hasattr(buf, "getvalue") else bytes(buf)


async def _process_images(m: Message, ctx: Context, msgs: list[Message]) -> None:
    # адресованность: подпись с алиасом/@упоминанием/командой хотя бы у одного сообщения альбома, ответ боту или личка
    addressed = m.chat.type == "private" or any(
        ctx.admission.addressed_text(msg.caption or "") or ctx.admission.is_reply_to_bot(msg) for msg in msgs
    )
    if not addressed:
        last = _last_hint.get(m.chat.id, 0.0)
        if time.monotonic() - last > HINT_INTERVAL:
            _last_hint[m.chat.id] = time.monotonic()
            await m.reply("Вижу картинку. Чтобы я её посмотрел, добавьте подпись с обращением («Добби, что это?») или ответьте на моё сообщение.")
        return
    files: list[tuple[str, str]] = []
    for msg in msgs:
        if msg.photo:
            files.append((msg.photo[-1].file_id, "image/jpeg"))  # Telegram хранит фото как JPEG
        elif msg.document:
            files.append((msg.document.file_id, msg.document.mime_type or "image/jpeg"))
    files = files[:MAX_IMAGES]
    caption = next((c for c in (ctx.admission.strip_address(msg.caption or "") for msg in msgs) if c), "")
    text = _header(m, ctx) + (caption or NO_CAPTION)

    blocks: list[dict] = [{"type": "text", "text": text}]
    async with Typing(m.bot, m.chat.id, thread_id=_thread_id(m) or None):
        for i, (file_id, mime) in enumerate(files, 1):
            try:
                data = await _download(m.bot, file_id)
                data, mime = await asyncio.to_thread(prepare_image, data, mime)
                await asyncio.to_thread(save_inbox, ctx.settings.workspace_dir, data, mime, m.chat.id, i)
            except Exception:  # noqa: BLE001
                log.exception("Не удалось скачать изображение %s", file_id)
                continue
            blocks.append({"type": "image", "data": base64.b64encode(data).decode("ascii"), "mimeType": mime})
    if len(blocks) == 1:
        await m.reply("⚠️ Не удалось получить изображения — попробуйте ещё раз или пришлите файлом.")
        return
    log.info("К агенту идёт %d изображ., подпись: %r", len(blocks) - 1, caption[:80])
    ctx.monitor.record_message()
    await _run_agent(m, ctx, blocks)
