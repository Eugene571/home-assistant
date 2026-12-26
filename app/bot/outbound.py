"""Markdown ответа агента -> Telegram HTML; резка <=4096; отправка."""
from __future__ import annotations

import asyncio
import html
import logging
import re

TG_LIMIT = 4096

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+#.-]*)[ \t]*\r?\n(.*?)```", re.S)
_FENCE_INLINE = re.compile(r"```[ \t]*([A-Za-z0-9_+#.-]*)[ \t]*(.*?)```", re.S)
_INLINE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BOLD = re.compile(r"\*\*(?!\s)([^*]+?)(?<!\s)\*\*|__(?![\s_])([^_]+?)(?<!\s)__", re.S)
_ITALIC = re.compile(
    r"(?<![\w*\\])\*(?![\s*])([^*\n]+?)(?<![\s*])\*(?![\w*])"
    r"|(?<![\w_\\])_(?![\s_])([^_\n]+?)(?<![\s_])_(?![\w_])"
)
_STRIKE = re.compile(r"~~(?!\s)([^~]+?)(?<!\s)~~", re.S)
_HEADER = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)
_HR = re.compile(r"^[ \t]{0,3}(?:-[ \t]*){3,}$|^[ \t]{0,3}(?:\*[ \t]*){3,}$|^[ \t]{0,3}(?:_[ \t]*){3,}$", re.M)
_BULLET = re.compile(r"^([ \t]*)[-*+][ \t]+", re.M)
_PLACEHOLDER = re.compile("\x00(\\d+)\x00")


def _pre(lang: str, code: str) -> str:
    cls = f' class="language-{lang}"' if lang else ""
    return f"\n<pre><code{cls}>{_esc(code.rstrip('\n'))}</code></pre>\n"


def _esc(s: str) -> str:
    """Telegram понимает только &lt; &gt; &amp; &quot; — кавычки в тексте оставляем как есть."""
    return html.escape(s, quote=False)


def md_to_html(text: str) -> str:
    """Минимальный Markdown -> Telegram HTML. Блоки кода защищены от остальной разметки."""
    text = (text or "").replace("\r\n", "\n").replace("\u200b", "")
    saved: list[str] = []

    def keep(fragment: str) -> str:
        saved.append(fragment)
        return f"\x00{len(saved) - 1}\x00"

    text = _FENCE.sub(lambda m: keep(_pre(m.group(1), m.group(2))), text)
    text = _FENCE_INLINE.sub(lambda m: keep(_pre(m.group(1), m.group(2))), text)
    text = _INLINE.sub(lambda m: keep(f"<code>{_esc(m.group(1))}</code>"), text)
    text = _esc(text)
    text = _LINK.sub(lambda m: f'<a href="{m.group(2).replace(chr(34), "&quot;")}">{m.group(1)}</a>', text)
    text = _STRIKE.sub(lambda m: f"<s>{m.group(1)}</s>", text)
    text = _BOLD.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", text)
    text = _ITALIC.sub(lambda m: f"<i>{m.group(1) or m.group(2)}</i>", text)
    text = _HEADER.sub(lambda m: f"<b>{m.group(1).strip()}</b>", text)
    text = _HR.sub("―" * 12, text)
    text = _BULLET.sub(lambda m: f"{m.group(1)}• ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return _PLACEHOLDER.sub(lambda m: saved[int(m.group(1))], text)


def split_html(text: str, limit: int = TG_LIMIT) -> list[str]:
    """Режем по абзацам, затем по строкам; в крайнем случае — по словам."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    buf = ""
    for block in re.split(r"(\n[ \t]*\n)", text):
        if len(buf) + len(block) <= limit:
            buf += block
            continue
        if buf.strip():
            out.append(buf.strip())
        buf = ""
        if len(block) <= limit:
            buf = block.lstrip("\n")
            continue
        for line in re.split(r"(\n)", block):
            if len(buf) + len(line) <= limit:
                buf += line
                continue
            if buf.strip():
                out.append(buf.strip())
            buf = ""
            if len(line) <= limit:
                buf = line
                continue
            out.extend(_hard_split(line, limit))
        buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _hard_split(s: str, limit: int) -> list[str]:
    out: list[str] = []
    while len(s) > limit:
        cut = s.rfind(" ", 0, limit)
        if cut <= limit // 2:
            cut = limit
        out.append(s[:cut].rstrip())
        s = s[cut:].lstrip()
    if s:
        out.append(s)
    return out


async def send_long(bot, chat_id: int, text: str, *, reply_to: int | None = None, thread_id: int | None = None) -> list[int]:
    """Отправляем HTML-текст частями; при отказе парсера Telegram шлём как plain text."""
    from aiogram.enums import ParseMode
    from aiogram.exceptions import TelegramBadRequest

    chunks = split_html(text) or [" "]
    ids: list[int] = []
    for i, chunk in enumerate(chunks):
        kwargs: dict = {}
        if thread_id:
            kwargs["message_thread_id"] = thread_id
        if i == 0 and reply_to:
            kwargs["reply_to_message_id"] = reply_to
        msg = None
        for attempt in range(3):  # сетевая дрожь: повторяем с паузой, ответ не должен теряться
            try:
                msg = await bot.send_message(chat_id, chunk, parse_mode=ParseMode.HTML, disable_web_page_preview=True, **kwargs)
                break
            except TelegramBadRequest:
                plain = html.unescape(re.sub(r"<[^>]+>", "", chunk))
                msg = await bot.send_message(chat_id, plain, **kwargs)
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    raise
                logging.getLogger("assistant.bot").warning("Отправка не удалась (%s) — повтор %d", e, attempt + 1)
                await asyncio.sleep(1.5 * (attempt + 1))
        ids.append(msg.message_id)
        if i < len(chunks) - 1:
            await asyncio.sleep(0.5)
    return ids
