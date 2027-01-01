# Telegram-ассистент «Добби» на базе DeepSeek Harness — архитектура

*Версия 3 от 2027-01-01 — актуализирована по факту работающей системы. Весь собственный код на Python; агент — DeepSeek Harness SDK; размещение — VPS reg.ru; эксплуатация — [deploy/README.md](deploy/README.md), пользователю — [README.md](README.md).*

**Статус:** в продакшене. Работают: ответы агентом в группе (модель `glm-5.3-flash`, reasoning `low`), напоминания (команда и естественным языком через MCP), веб-поиск/fetch, картинки, алиасы «Добби», память `memory/notes.md`, `/quota` (локальный учёт квоты), мониторинг в топик (CI, краши, health-check, сводка 09:00). Автодеплой на push в `main`. Секреты ротированы.

*Факты о DSH — из инспекции живого рантайма Desktop 0.3.0-rc.5 и документации установленной версии; о Python SDK — с PyPI (`deepseek-harness-sdk 0.3.0rc2`).*

---

## 1. Суть решения

DSH — «двигатель агента»: цикл агента, компактизация контекста, инструменты, журнал сессий. Наш код — тонкая обвязка, **целиком на Python**:

1. **Telegram-бот** (aiogram 3): polling, допуск, маршрутизация «чат/топик → сессия DSH», форматирование, картинки.
2. **Агентный клиент** — `deepseek-harness-sdk`: запускает `dsh --profile sdk` дочерним процессом, общение по JSON-RPC через stdio. Рантайм `dsh` — в wheel SDK, Node.js не нужен.
3. **MCP-сервер инструментов** (Python, FastMCP stdio): напоминания Telegram и веб-поиск/fetch; подключается YAML-патчем профиля (конфигурация, не код).
4. **Хранилище** — SQLite (WAL): чат→сессия, напоминания, учёт квоты.
5. **Мониторинг** — уведомления из бота, systemd и GitHub Actions в топик группы.

Почему не Host-плагин DSH: плагины пишутся только на JS/TS; IM-пакеты DSH (`dsh-im*`) в установленной сборке отсутствуют. SDK-подход — официальный контракт и обычная Python-отладка.

---

## 2. Схема

```
                    VPS reg.ru, systemd «tg-assistant» (Ubuntu 26.04, 1 vCPU / 2 ГБ)
┌────────────────────────────────────────────────────────────────────────────────┐
│ Python 3.14, asyncio                                                            │
│  Telegram ◀─▶ aiogram ─ admission (allowlist, алиас, адресованность)            │
│    ▲            │  команды без LLM: /start /help /new /remind /reminders       │
│    │            │  /cancel /quota /status                                       │
│    │            │  outbound: markdown→HTML, ≤4096, reply, «печатает…»          │
│    │            │  images: download → Pillow 1600px → content-блоки + inbox/   │
│    │            ▼  sessions.py: chat/thread → session_id (SQLite)               │
│    │            harness.py: DeepSeekHarness.run(..., is_new) → resume_session   │
│    │            ▼   stdio JSON-RPC                                              │
│    │   dsh --profile sdk (wheel SDK)                                            │
│    │     ├─ агент: z.ai glm-5.3-flash, компактизация                            │
│    │     ├─ инструменты: fs (workspace-write), MCP ◀──────────────────┐         │
│    │     └─ сессии JSONL в dsh-home                                   │         │
│    │   mcp_tools/server.py (FastMCP) ◀────────────────────────────────┘         │
│    │     create_reminder / list / cancel · web_search / web_fetch               │
│    │            ▼ SQLite (reminders, chats, usage)                               │
│    └─ scheduler: цикл 10 с → ⏰ в чат                                            │
│  monitor.py → топик «monitoring» (алерты, сводка 09:00)                          │
│  systemd: OnFailure→alert · health-check timer 10 мин · pin-IP timer 1 сут       │
│  GitHub Actions: push→pytest→SSH deploy→notify в топик                           │
└────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Компоненты

| Модуль | Что делает |
|---|---|
| `app/main.py` | точка входа: bot + harness + scheduler + monitor; лог в файл+консоль; graceful shutdown |
| `app/config.py` | `pydantic-settings` из `.env` (NoDecode для списков, алиасы переменных) |
| `app/context.py` | общий Context для хендлеров: admission, sessions, reminders, usage, harness, monitor, лок чата |
| `app/bot/admission.py` | allowlist user_id, id группы, адресованность (команды/@упоминания/ответы/алиас), strip_address |
| `app/bot/handlers.py` | команды без LLM; текст/картинки → агент; `/quota`; подсказки (чужой чат, голая картинка, занятая очередь) |
| `app/bot/outbound.py` | markdown→HTML (fence-safe), резка ≤4096, 3 повтора отправки, fallback plain |
| `app/bot/typing.py` | «печатает…» каждые 4 с |
| `app/bot/images.py` | Pillow: пережим до 1600 px JPEG, прозрачность→белый фон, копия в `workspace/inbox/` |
| `app/agent/harness.py` | DeepSeekHarness: старт/резюм сессий (`is_new`), рендер YAML-патча из шаблона, извлечение ошибки хода и TokenUsage, таймаут сверху |
| `app/agent/sessions.py` | `(chat_id, thread_id) → session_id`, `/new` = generation+1 |
| `app/agent/usage.py` | учёт токенов за скользящие окна; калибровка лимита по 429 |
| `app/reminders/parse.py` | детерминированный парсер `/remind` (время/относительно/день-слово/дата/повторы), наивное время = зона пользователя |
| `app/reminders/store.py` + `scheduler.py` | SQLite, цикл каждые 10 с, catch-up <24 ч с пометкой о задержке |
| `app/reminders/recurrence.py` | повторы: rrule `monthly:23` / `yearly:11-02`, следующее срабатывание в зоне пользователя, clamp дня к длине месяца |
| `app/monitor.py` | уведомления в топик: нечистый рестарт, таймаут, квота (cooldown), сводка 09:00, счётчики |
| `mcp_tools/server.py` | FastMCP stdio: `create_reminder/list/cancel`, `web_search`, `web_fetch` (переменные через env патча) |
| `mcp_tools/search.py` | ddgs (без ключа) / Tavily / Brave + httpx fetch → текст |
| `dsh/patches/assistant.yml.tmpl` | провайдер z.ai, отключение shell, MCP-сервер, persona → генерируется в `generated/` |
| `dsh/persona/AGENTS.md` | персона: Добби, GLM/z.ai, стиль, нейтральные формулировки |
| `deploy/*` | см. [deploy/README.md](deploy/README.md): install, remote, units, alert, health, pin, diag |

---

## 4. Профиль DSH и настройка

Полный профиль `sdk` (права `read-only` / `workspace-write` / `danger-full-access`); `sdk-minimal` не берём. Настройка — YAML-патчи поверх профиля (`DeepSeekHarness(patches=...)`): провайдер z.ai через `llm-pi-ai` (`apiKeyEnv: ZAI_API_KEY`, список моделей), `tool-bash`/`tool-pwsh` → `disabled`, MCP stdio-сервер (`@deepseek-ai/dsh-mcp-client`), persona через `dsh-persona`. Права: первая команда новой сессии — `/permission workspace-write` (сохраняется в сессии).

---

## 5. Потоки

* **Сообщение → ответ:** admission (топик monitoring = служебный) → сессия (первый ход: `/permission workspace-write`) → `harness.run` под локом чата с таймаутом → `final_response` → HTML в Telegram (3 повтора). Ошибки: `finish_reason` + текст хода; 429 → пауза до сброса + алерт + калибровка.
* **Напоминание:** `/remind` детерминированно или естественным языком через MCP `create_reminder` (агент переводит в ISO с зоной); доставка циклом 10 с; catch-up с пометкой «прислано с задержкой»; напоминания с rrule после доставки (или expire при простое >24 ч) порождают следующее срабатывание.
* **Картинки:** альбомы склеиваются (media_group_id, окно 1.2 с), до 6 штук, подпись из любого сообщения альбома; адресованность по подписи/ответу/личке.
* **Квота (`/quota`):** TokenUsage каждого хода → `usage` таблица; окна 5 ч / 7 дней; при 429 потребление окна калибрует лимит (max наблюдений); показываем бар и остаток.
* **Мониторинг:** маркер чистого завершения; нечистый рестарт → алерт+хвост лога; systemd OnFailure; health-check 10 мин (сервис/диск/RAM/pin-IP, алерт по смене состояния); сводка 09:00.
* **Деплой:** push `main` → pytest → SSH: reset→pip→units→restart→notify.
* **Перезапуск:** сессии JSONL в `dsh-home` — продолжение через `resume_session` (живые — через Session API); SQLite переживает всё остальное.

---

## 6. Раскладка и локальная отладка

Раскладка — в корневом README (раздел «Раскладка»). Локально (Windows x64): venv вне OneDrive, тестовый токен бота (боевой — один поллер), `AGENT_ENABLED=false` для онбординга; `DSH_HOME`/`DB_PATH` — вне OneDrive.

---

## 7. Дорожная карта (бэклог, по ценности/усилиям)

* Быстро: `/model` из чата; список покупок; утренний брифинг; watch-page (diff страниц); `/digest now`; ночная тишина; `/export`.
* Средне: голосовые → faster-whisper (и ответ голосом); документы PDF/DOCX/XLSX (pandas в MCP, office-kit для конвертации); `/remember`/`/forget`; конвенция «топик = сессия».
* Крупно: календарь (Google/CaldDAV MCP), Home Assistant MCP, проактивные подписки (RSS) с фильтрацией без LLM, web-панель.
* Полировка: inline-кнопки (⏰+15м, ✅) — groundwork для approvals; `/undo`.

---

## 8. Риски и меры

| Риск | Мера |
|---|---|
| Блокировка Telegram хостером | pin IP в `/etc/hosts` + таймер переподбора; запас: прокси, смена площадки (подробно в deploy/README) |
| Агент с файловыми тулзами | `workspace-write`, shell отключён патчем, cwd `workspace/`, allowlist до LLM |
| Квота z.ai | `glm-5.3-flash`/`low`, понимание 429 + пауза до сброса, `/quota`, калибровка |
| Секреты | только `.env` (chmod 600) и GitHub secrets; ротация проведена 31.12 |
| rc-версии SDK/DSH | версии закреплены в `pyproject.toml`; рантайм — тем же wheel |
| Лимиты Telegram | резка ≤4096, очередь, повторы отправки, `retry_after` |
| Потеря сообщений при рестарте | деплой держит окно ~8 с; `drop_pending_updates` — накопленный хвост не обрабатывается (намеренно) |
| Пропущенные напоминания | catch-up <24 ч при старте; повторяющиеся после expire создают следующий повтор — цепочка не рвётся |
| Веб-поиск | свой MCP (ddgs/Tavily), не DeepSeek Search API |

---

## 9. Решения (хронология)

1. Отвергнут план «Host-плагин DSH» (JS-only; `dsh-im*` не в сборке 0.3.0-rc.5) → Python + SDK.
2. Код — только Python; YAML-патчи DSH — конфигурация. Модель — z.ai/GLM (ключ переносим).
3. Группа «2 человека + ассистент»; общая сессия на чат/топик; без shell/computer-use (патчем).
4. Размещение — VPS reg.ru; один поллер Telegram.
5. Блокировка reg.ru → pin IP Bot API + таймер (прокси/WARP отвергнуты как не сработавшие/лишние).
6. Мониторинг — телеграм-топик как единственная панель: CI, systemd, ботовые алерты, сводка.
7. Квота — локальный учёт токенов + калибровка по 429 (usage-эндпоинта у z.ai не нашли: 22 пути, два раунда).

---

## Приложение. Проверенные факты (2026-12 / 2027-01)

**Python SDK `deepseek-harness-sdk 0.3.0rc2`** (PyPI, 2026-12-15): Python ≥3.10; wheel `deepseek-harness-runtime-bin==0.3.0rc2` (Linux x64/arm64, macOS arm64, Windows x64); `DeepSeekHarness(dsh_home, cwd, provider, model, reasoning_effort, base_url, api_key, profile, patches, approval_requests, on_user_question)`; `run(...)` → `RunResult(final_response, finish_reason, events)`; повторный вызов с существующим `session_id` без resume → «session already exists» (мы маршрутизируем сами); `resume_session(id, {permission_mode})`; профили `sdk` / `sdk-minimal` / `sdk-preset`; нативные `/compact /permission /plan /goal`; картинки content-блоками; логи — logger `deepseek_harness.runtime`; rантайм на Windows x64 — один SEA-экзешник.

**DSH Desktop 0.3.0-rc.5**: смонтированы `schedule`, `web*`, `credentials-local`, `storage-domain/json`, `session-persistence-jsonl`, `fs-sandbox`, `permission-presets`, `mcp-manager`; в протоколе, но не в сборке — `im`, `imConnector`, `webhookRuntime`; провайдер `zai` в Desktop настроен через `llm-pi-ai` (`apiKeyEnv: ZAI_API_KEY`, glm-5.x, дефолт glm-5.4/high); `web_search` DSH — DeepSeek Search API, отдельный биллинг (наблюдали 402).

**Сервер**: reg.ru KVM, Ubuntu 26.04.1, 1 vCPU / 2 ГБ / 10 ГБ; reg.ru режет исходящие к диапазонам Telegram (трассировка: `!H` на хопе 9, `195.22.214.135`), но `149.154.167.220:443` пропускает — настоящий Bot API (TLS 1.3, `CN=api.telegram.org`, GoDaddy, до 2027-05); Cloudflare WARP-туннель из этой сети не поднимается (WireGuard/MASQUE).
