"""Обёртка над deepseek-harness-sdk: запуск рантайма DSH и обмен сообщениями с сессией."""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings

log = logging.getLogger("assistant.harness")


class HarnessUnavailable(RuntimeError):
    pass


@dataclass
class AgentResult:
    session_id: str
    text: str
    finish_reason: str | None
    error: str | None = None  # текст ошибки из turn/end (например, квота провайдера)
    usage_total: int = 0  # суммарно токенов за этот вызов (вход+выход, по событиям хода)

    @property
    def ok(self) -> bool:
        return self.finish_reason in (None, "completed") and bool(self.text.strip())


def render_patch(settings: Settings) -> Path:
    """YAML-патч профиля sdk из шаблона: абсолютные пути, python, chat_id по умолчанию."""
    template = settings.patch_template.read_text(encoding="utf-8")
    root = settings.project_root
    values = {
        "PYTHON": sys.executable,
        "MCP_SERVER": str((root / "mcp_tools" / "server.py").resolve()),
        "PROJECT_ROOT": str(root),
        "DB_PATH": str(settings.db_path),
        "DEFAULT_CHAT_ID": str(settings.default_chat_id or ""),
        "TZ": settings.timezone,
        "SEARCH_PROVIDER": settings.search_provider,
        "SEARCH_API_KEY": settings.search_api_key,
        "PERSONA": _persona(settings).strip(),
    }
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    out: Path = settings.patch_generated
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template, encoding="utf-8")
    return out


def _persona(settings: Settings) -> str:
    """Персона агента: dsh/persona/AGENTS.md -> плагин dsh-persona в профиле sdk."""
    text = (settings.project_root / "dsh" / "persona" / "AGENTS.md").read_text(encoding="utf-8")
    # YAML-блок: первая строка уже стоит с отступом в шаблоне, остальные выравниваем под неё
    lines = text.strip().split("\n")
    return "\n".join([lines[0]] + [(" " * 10 + line if line else line) for line in lines[1:]])


def deploy_persona(settings: Settings) -> None:
    """Совместимость: персона больше не копируется в workspace (подаётся через patch)."""
    dst = settings.workspace_dir / "AGENTS.md"
    if dst.exists():
        dst.unlink()


class AgentHarness:
    """Один процесс dsh на всех; сессии различаются по session_id."""

    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._h = None
        self._sessions: dict[str, object] = {}  # живые в этом процессе сессии (Session API)

    async def start(self) -> None:
        settings = self.s
        settings.dsh_home.mkdir(parents=True, exist_ok=True)
        settings.workspace_dir.mkdir(parents=True, exist_ok=True)
        deploy_persona(settings)
        patch = await asyncio.to_thread(render_patch, settings)
        try:
            self._h = await asyncio.to_thread(self._build, patch)
        except Exception as e:  # noqa: BLE001 — любая ошибка старта агента не должна ронять бота
            log.error("Агент DSH не запущен: %s", e)
            raise HarnessUnavailable(str(e)) from e
        log.info("Агент DSH готов: dsh_home=%s, модель %s/%s", settings.dsh_home, settings.zai_provider, settings.zai_model)

    def _build(self, patch: Path):
        try:
            from deepseek_harness import DeepSeekHarness
        except ImportError as e:
            raise HarnessUnavailable("не установлен deepseek-harness-sdk (pip install -e .)") from e
        if self.s.zai_api_key:
            os.environ["ZAI_API_KEY"] = self.s.zai_api_key
        elif not os.environ.get("ZAI_API_KEY"):
            raise HarnessUnavailable("не задан ZAI_API_KEY в .env")
        os.environ.setdefault("PYTHONIOENCODING", "utf-8")
        return DeepSeekHarness(
            dsh_home=str(self.s.dsh_home),
            cwd=str(self.s.workspace_dir),
            provider=self.s.zai_provider,
            model=self.s.zai_model,
            reasoning_effort=self.s.reasoning_effort or None,
            profile="sdk",
            patches=(str(patch),),
        )

    async def run(self, content, session_id: str, time_zone: str, *, is_new: bool = False) -> AgentResult:
        """is_new=True — сессия создаётся этим вызовом; иначе сначала пробуем восстановить persisted-сессию.

        content — строка или список content-блоков ([{"type": "text", ...}, {"type": "image", ...}]).
        Живая сессия продолжается через Session API, холодная — через resume_session.
        """
        if self._h is None:
            raise HarnessUnavailable("агент выключен")
        text = content
        session = await asyncio.to_thread(self._route, session_id, is_new)
        if session is not None:
            result = await asyncio.to_thread(self._run_session, session, text, time_zone)
        else:
            try:
                result = await asyncio.to_thread(self._h.run, text, session_id=session_id, time_zone=time_zone)
            except Exception as e:  # noqa: BLE001
                if "already exists" not in str(e):
                    raise
                session = await asyncio.to_thread(self._h.resume_session, session_id)
                self._sessions[session_id] = session
                result = await asyncio.to_thread(self._run_session, session, text, time_zone)
            else:
                self._sessions[session_id] = self._h.start_session(session_id)
        finish = getattr(result, "finish_reason", None)
        usage_in, usage_out, usage_total = _usage_from_events(getattr(result, "events", None))
        return AgentResult(
            session_id=str(getattr(result, "session_id", None) or session_id),
            text=str(getattr(result, "final_response", "") or ""),
            finish_reason=str(finish) if finish is not None else None,
            error=_turn_error(getattr(result, "events", None)),
            usage_total=usage_total,
        )

    def _route(self, session_id: str, is_new: bool):
        """Живую сессию отдаём сразу; холодную (после рестарта) — resume; новую — через harness.run()."""
        session = self._sessions.get(session_id)
        if session is not None:
            return session
        if is_new:
            return None
        try:
            session = self._h.resume_session(session_id)
        except Exception as e:  # noqa: BLE001 — не сохранена (например, очищен dsh-home): создадим заново
            log.info("Сессия %s не восстановлена (%s) — будет создана заново", session_id, e)
            return None
        self._sessions[session_id] = session
        log.info("Сессия %s восстановлена из журнала", session_id)
        return session

    def _run_session(self, session, text: str, time_zone: str):
        try:
            return session.run(text, time_zone=time_zone)
        except TypeError:  # старая версия SDK без time_zone в Session.run
            return session.run(text)

    async def close(self) -> None:
        if self._h is not None:
            try:
                await asyncio.to_thread(self._h.close)
            except Exception as e:  # noqa: BLE001
                log.warning("Ошибка при закрытии агента: %s", e)
            self._h = None


def _turn_error(events) -> str | None:
    """Текст ошибки последнего turn/end (события приходят словарями или объектами)."""
    message = None
    for ev in events or []:
        data = ev.get("data") if isinstance(ev, dict) else getattr(ev, "data", None)
        kind = ev.get("type") if isinstance(ev, dict) else getattr(ev, "type", None)
        if kind == "turn/end" and isinstance(data, dict):
            err = (data.get("reason") or {}).get("error")
            if err:
                message = str(err.get("message") if isinstance(err, dict) else err)
    return message


def _usage_from_events(events) -> tuple[int, int, int]:
    """Сумма TokenUsage по assistant/message этого интервала (дикты или объекты)."""
    total_in = total_out = total = 0
    for ev in events or []:
        kind = ev.get("type") if isinstance(ev, dict) else getattr(ev, "type", None)
        if kind != "assistant/message":
            continue
        data = ev.get("data") if isinstance(ev, dict) else getattr(ev, "data", None)
        usage = (data or {}).get("usage") if isinstance(data, dict) else getattr(data, "usage", None)
        if not usage:
            continue
        get = usage.get if isinstance(usage, dict) else (lambda k, u=usage: getattr(u, k, 0) or 0)
        total_in += int(get("inputTokens") or 0)
        total_out += int(get("outputTokens") or 0)
        total += int(get("totalTokens") or (get("inputTokens") or 0) + (get("outputTokens") or 0))
    return total_in, total_out, total
