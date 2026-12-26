"""Картинки из Telegram: пережим для модели и копия в workspace/inbox/."""
from __future__ import annotations

import logging
from datetime import datetime
from io import BytesIO
from pathlib import Path

log = logging.getLogger("assistant.images")

MAX_SIDE = 1600  # длинная сторона после пережима — достаточно для модели, экономит токены
JPEG_QUALITY = 85
_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def prepare_image(data: bytes, mime: str, max_side: int = MAX_SIDE, quality: int = JPEG_QUALITY) -> tuple[bytes, str]:
    """Приводит изображение к JPEG <= max_side по длинной стороне. Без Pillow отдаёт как есть."""
    try:
        from PIL import Image
    except ImportError:
        log.warning("Pillow не установлен — изображение уходит без пережима")
        return data, mime
    try:
        img = Image.open(BytesIO(data))
        if getattr(img, "is_animated", False):
            img.seek(0)  # первый кадр анимации
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail((max_side, max_side))
        buf = BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:  # noqa: BLE001 — битый/нестандартный файл: отдаём исходник
        log.warning("Не удалось пережать изображение (%s) — отдаю исходник", e)
        return data, mime


def save_inbox(workspace: Path, data: bytes, mime: str, chat_id: int, index: int) -> Path:
    inbox = workspace / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = inbox / f"{ts}_chat{abs(int(chat_id))}_{index}{_EXT.get(mime, '.jpg')}"
    path.write_bytes(data)
    return path
