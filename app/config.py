"""Настройки из .env (pydantic-settings). Относительные пути считаются от корня проекта."""
from __future__ import annotations

from pathlib import Path

from typing import Annotated
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # Telegram
    telegram_bot_token: str = ""
    # Если хостер режет Telegram: socks5://user:pass@host:port или http://host:port (нужен extra "proxy")
    telegram_proxy: str | None = None
    # Прокси для остальных исходящих (z.ai, поиск) — тот же или отдельный
    https_proxy: str | None = None
    # NoDecode: не пытаться json.loads значение из .env — парсим "123,456" сами
    allowed_user_ids: Annotated[set[int], NoDecode] = set()
    group_chat_id: int | None = None
    default_chat_id: int | None = None
    # Обращения к боту без @упоминания: "Добби, сколько времени?" (нужен privacy mode = Disable)
    aliases: Annotated[list[str], NoDecode] = Field(default=["добби"], validation_alias="BOT_ALIASES")
    # Как называть людей в заголовке сообщений агенту: "247176848:Женя,888919788:Имя"
    user_names: Annotated[dict[int, str], NoDecode] = {}
    # Топик мониторинга (форум-группа): уведомления о сбоях, рестартах, ежедневная сводка
    monitor_chat_id: int | None = None
    monitor_topic_id: int | None = None

    # Модель
    zai_api_key: str = ""
    zai_provider: str = "zai"
    zai_model: str = "glm-5.4"
    reasoning_effort: str | None = "high"
    agent_enabled: bool = True

    # DSH
    dsh_home: Path = ROOT / "dsh-home"
    workspace_dir: Path = ROOT / "workspace"
    patch_template: Path = ROOT / "dsh" / "patches" / "assistant.yml.tmpl"
    patch_generated: Path = ROOT / "dsh" / "patches" / "generated" / "assistant.yml"

    # Хранилище
    db_path: Path = ROOT / "data" / "assistant.db"
    log_file: Path = ROOT / "logs" / "assistant.log"
    timezone: str = "Europe/Moscow"
    # Сколько ждать ответа агента, секунд; после этого очередь чата освобождается
    agent_timeout: int = 600

    # Поиск
    search_provider: str = "ddgs"
    search_api_key: str = ""

    log_level: str = "INFO"

    @field_validator("allowed_user_ids", mode="before")
    @classmethod
    def _split_ids(cls, value: object) -> object:
        """'123, 456' из .env -> {123, 456}."""
        if isinstance(value, str):
            return {int(x) for x in value.replace(";", ",").split(",") if x.strip()}
        return value

    @field_validator("group_chat_id", "default_chat_id", "monitor_chat_id", "monitor_topic_id", mode="before")
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        """Пустая строка в .env -> None."""
        return None if (isinstance(value, str) and not value.strip()) else value

    @field_validator("telegram_proxy", "https_proxy", mode="before")
    @classmethod
    def _strip_proxy(cls, value: object) -> object:
        return (value or "").strip() or None if isinstance(value, str) else value

    @field_validator("aliases", mode="before")
    @classmethod
    def _split_aliases(cls, value: object) -> object:
        if isinstance(value, str):
            return [v.strip().lstrip("@").lower() for v in value.split(",") if v.strip()]
        return value

    @field_validator("user_names", mode="before")
    @classmethod
    def _parse_names(cls, value: object) -> object:
        if isinstance(value, str):
            out: dict[int, str] = {}
            for pair in value.split(","):
                if ":" in pair:
                    uid, name = pair.split(":", 1)
                    if uid.strip().isdigit() and name.strip():
                        out[int(uid)] = name.strip()
            return out
        return value

    @property
    def project_root(self) -> Path:
        return ROOT

    def resolve_paths(self) -> None:
        """Относительные пути .env приводим к корню проекта."""
        for name in ("dsh_home", "workspace_dir", "patch_template", "patch_generated", "db_path", "log_file"):
            p: Path = getattr(self, name)
            if not p.is_absolute():
                setattr(self, name, (ROOT / p).resolve())
