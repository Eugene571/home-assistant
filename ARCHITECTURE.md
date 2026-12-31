# Telegram-ассистент на базе DeepSeek Harness — архитектура

*Версия 2 от 2026-12-25 — **весь собственный код на Python**. Решения: VPS на reg.ru, группа «2 человека + ассистент», MVP только текст, без shell/computer-use.*

**Статус (25.12.2026, 23:17):** этап 0 (MVP) реализован и проверен локально на Windows — ответы агента в группе, напоминания через MCP, веб-поиск, shell отключён, память диалога. Далее: ротация секретов, деплой на VPS (`deploy/install.sh`), проверка cold-resume после рестарта.

**Статус (31.12.2026):** развёрнут на VPS reg.ru (Ubuntu 26.04, 1 vCPU / 2 ГБ) через GitHub Actions (ручной запуск); reg.ru режет исходящие к Telegram — обойдено закреплением рабочего IP Bot API в `/etc/hosts` (`deploy/pin_telegram_ip.sh` + таймер проверки). Бот работает с сервера. Открыто: ротация секретов, включение автодеплоя, cold-resume после рестарта.

*Факты о DSH получены инспекцией живого рантайма Desktop 0.3.0-rc.5 (`cordis_inspect`) и документацией установленной версии; факты о Python SDK — с PyPI (`deepseek-harness-sdk 0.3.0rc2`, README пакета).*

---

## 1. Суть решения

DSH — «двигатель агента»: LLM-роутинг, цикл агента, инструменты (файлы, поиск, MCP), компактизация контекста, журнал сессий. Наш код — тонкая обвязка вокруг него, **целиком на Python**:

1. **Telegram-бот** (aiogram 3): polling, допуск, маршрутизация «чат → сессия DSH», форматирование ответов.
2. **Агентный клиент** — официальный `deepseek-harness-sdk`: запускает `dsh --profile sdk` как дочерний процесс и общается с ним по JSON-RPC через stdio. Рантайм `dsh` приезжает вместе с SDK (wheel `deepseek-harness-runtime-bin`), Node.js не нужен.
3. **MCP-сервер инструментов** (Python, FastMCP): даёт агенту «телеграмные» способности — напоминания, веб-поиск/fetch — и подключается к профилю DSH YAML-патчем (конфигурация, не код).
4. **Хранилище** — SQLite: привязки чат→сессия, напоминания, настройки.

Почему не Host-плагин DSH (как в первой версии документа): плагины DSH пишутся только на JS/TS — это противоречит требованию «код на Python». Кроме того, IM-пакеты DSH (`dsh-im*`), на которые опирался тот план, в установленной сборке отсутствуют. SDK-подход даёт официальный, стабильный контракт и отлаживается обычными Python-средствами.

---

## 2. Схема

```
                         VPS (reg.ru), один systemd-юнит «tg-assistant»
┌──────────────────────────────────────────────────────────────────────────────────┐
│  Python 3.12, asyncio                                                            │
│                                                                                  │
│  Telegram ◀──▶ aiogram bot ──▶ admission (allowlist, адресованность в группе)   │
│     ▲               │                                                            │
│     │               ├─ /start /help /new /remind /reminders /status  (без LLM)  │
│     │               ├─ outbound: markdown→HTML, ≤4096, reply, «печатает…»       │
│     │               ▼                                                            │
│     │        sessions.py: chat/thread → session_id (SQLite)                     │
│     │               │   harness.run(text, session_id, time_zone, on_notification)│
│     │               ▼                                                            │
│     │   deepseek_harness.DeepSeekHarness(profile="sdk", patches=(…))            │
│     │               │  stdio JSON-RPC                                           │
│     │               ▼                                                            │
│     │   dsh --profile sdk (дочерний процесс из wheel SDK)                       │
│     │     ├─ агент: модель z.ai (glm), цикл, компактизация                       │
│     │     ├─ инструменты: fs (workspace-write), MCP ←───────────────┐           │
│     │     └─ журнал сессий JSONL в DSH_HOME                          │           │
│     │                                                                │           │
│     │   mcp_tools/server.py (Python, FastMCP stdio) ◀───────────────┘           │
│     │     ├─ create_reminder / list_reminders / cancel_reminder                 │
│     │     └─ web_search / web_fetch                                            │
│     │               │ SQLite (reminders)                                       │
│     │               ▼                                                           │
│     └── APScheduler: в срок шлёт «⏰ текст» в нужный чат                       │
│                                                                                  │
│  SQLite: chats, sessions, reminders     .env: TELEGRAM_BOT_TOKEN, ZAI_API_KEY…  │
└──────────────────────────────────────────────────────────────────────────────────┘
  Расширение (фаза 2): approvals и ask_user_question → inline-кнопки в Telegram
```

---

## 3. Компоненты

| Модуль (Python) | Что делает | На чём |
|---|---|---|
| `app/main.py` | точка входа: lifecycle aiogram + APScheduler + `DeepSeekHarness`; graceful shutdown | asyncio |
| `app/bot/admission.py` | allowlist `user_id` (оба участника), id группы; в группе — только команды, @упоминания, ответы боту; в личке — всё | aiogram filters |
| `app/bot/handlers.py` | команды без LLM; текст → агент; голос/фото — фаза 1 | aiogram |
| `app/bot/outbound.py` | markdown → HTML (экранирование `& < >`), резка ≤4096 по абзацам, `reply_to_message_id`, очередь ~1 msg/s | — |
| `app/bot/typing.py` | `sendChatAction(typing)` каждые 5 с, пока идёт `run()` | aiogram |
| `app/agent/sessions.py` | `(chat_id, thread_id) → session_id`; `/new` выдаёт новый id; одно выполнение на чат (asyncio.Lock) | SQLite |
| `app/agent/harness.py` | обёртка над `DeepSeekHarness`: `run(...)`, `resume_session`, передача `time_zone="Europe/Moscow"`, `on_notification` → typing/статусы | `deepseek-harness-sdk` |
| `app/reminders/store.py` | таблица `reminders(id, chat_id, thread_id, due_at, rrule, text, created_by, status)` | sqlite3 (WAL) |
| `app/reminders/scheduler.py` | при старте планирует всё из БД; проверка каждые 30 с; пропущенные <24 ч шлёт сразу | APScheduler |
| `app/reminders/parse.py` | детерминированный `/remind 15:00`, `/remind 1h30m`, `/remind завтра 9:00 текст` | `dateparser` |
| `mcp_tools/server.py` | FastMCP stdio: `create_reminder`, `list_reminders`, `cancel_reminder`, `web_search`, `web_fetch` | `mcp` (FastMCP) |
| `mcp_tools/search.py` | поиск (DuckDuckGo / Tavily / Brave — по ключу), fetch (httpx + trafilatura) | Python |
| `app/config.py` | `pydantic-settings` из `.env` | — |
| `dsh/patches/*.yml` | YAML-патчи к профилю `sdk`: отключить shell, подключить MCP-сервер, persona | Cordis YAML |
| `workspace/AGENTS.md` | инструкции агента (persona, правила) — DSH читает AGENTS.md из cwd | `dsh-agent-instructions` |

---

## 4. Профиль DSH `sdk` и настройка без кода

SDK по умолчанию запускает полный профиль `sdk` (через `dsh_base`: файловые тулзы, настройки, креденшелы, Web-тулзы, сабагенты). `sdk-minimal` не берём: там нет режимов прав и закреплён `danger-full-access` с persistent-shell.

Настройка — YAML-патчи, передаваемые в `DeepSeekHarness(patches=(...))` (pnpm/`dsh plugin` не нужны):

| Задача | Как |
|---|---|
| **Отключить shell** (решение «без computer-use и shell») | патч: строки `tool-bash` / `tool-pwsh` → `disabled: true` (точные id строк — по `dsh --profile sdk --dump-config` при установке) |
| **Права** | `resume_session(id, {"permission_mode": "workspace-write"})` или команда `/permission workspace-write` — файлы только в `workspace/` |
| **Модель z.ai** | `provider="deepseek-official", base_url=<OpenAI-совместимый endpoint z.ai>, api_key=<ключ>`; либо патч с `llm-pi-ai` и провайдером z.ai из каталога pi-ai (как в вашем Desktop) — проверяем при запуске |
| **MCP-инструменты** | патч с stdio-сервером `python /opt/home-assistant/mcp_tools/server.py` (формат — `references/mcp-bundle.md`); альтернатива — через mcp-manager |
| **Persona** | `workspace/AGENTS.md` (русский, кратко, Europe/Moscow, подтверждение перед необратимым, «вопросы задавай текстом») |
| **Веб-поиск** | MCP-тулзы Python (не DeepSeek Search API — у него отдельный биллинг и сейчас нулевой баланс) |

---

## 5. Потоки

### 5.1 Сообщение → ответ

1. Telegram → aiogram → `admission`.
2. `/команда` → без LLM (`/new` — новая сессия, `/remind …` — детерминированно, `/compact` и другие нативные — пробрасываем в `session.run()`).
3. `session_id = sessions.get_or_create(chat_id, thread_id)`; в группу — заголовок `[Имя, 25.12 22:05]` перед текстом.
4. `await harness.run(text, session_id=…, time_zone="Europe/Moscow", on_notification=typing)` — пока идёт, шлём `typing` каждые 5 с.
5. `result.final_response` → `outbound` → `sendMessage(reply_to=…)`. `finish_reason != completed` → короткое сообщение об ошибке с id.

### 5.2 Напоминание

* Явное: `/remind 15:00 купить хлеб` → `parse.py` → SQLite → подтверждение.
* Естественным языком: «напомни в 15:00 купить хлеб» → агент вызывает MCP-тул `create_reminder(when, text, chat_id)` → MCP-сервер пишет в ту же SQLite → подтверждение от агента.
* В срок APScheduler шлёт `⏰ купить хлеб` в чат (без LLM). `/reminders` — список, «отмени про хлеб» → агент → `cancel_reminder`.

### 5.3 Перезапуск

Сессии лежат в `DSH_HOME` (JSONL): повторный `run()` с тем же `session_id` продолжает диалог. Напоминания и привязки — в SQLite; APScheduler перепланирует из БД.

### 5.4 Подтверждение / вопрос агента (фаза 2)

`approval_requests=True` + фоновый поток `next_request()` → `approval/request` → inline-кнопки «Разрешить / Отклонить» → `client.respond(...)`. `on_user_question` → кнопки с вариантами → `UserQuestionAnswer`.

### 5.5 Фото (фаза 1)

`getFile` → base64 → `session.run([{"type":"text",…},{"type":"image","data":…,"mimeType":…}])` при модели с поддержкой изображений.

---

## 6. Раскладка репозитория

```
home-assistant/
├─ ARCHITECTURE.md / README.md
├─ pyproject.toml               # deepseek-harness-sdk, aiogram, apscheduler, mcp, httpx, trafilatura, pydantic-settings, dateparser
├─ .env.example                 # TELEGRAM_BOT_TOKEN, ZAI_API_KEY, ZAI_BASE_URL, ZAI_MODEL, ALLOWED_USER_IDS, GROUP_CHAT_ID, TZ
├─ app/                         # см. таблицу §3 (main.py, config.py, bot/, agent/, reminders/)
├─ mcp_tools/                   # server.py, search.py
├─ dsh/patches/                 # assistant.yml (shell off, MCP), AGENTS.md → копируется в workspace/
├─ workspace/                   # cwd агента: AGENTS.md, memory/, inbox/
└─ deploy/                      # install.sh, tg-assistant.service, README.md (шаги на VPS)
```

Локальная отладка: SDK поддерживает Windows x64 — бот можно запускать на своём ПК с тестовым токеном бота и отдельным `DSH_HOME`.

---

## 7. Этапы

| Этап | Содержание |
|---|---|
| **0 — MVP** | каркас проекта, `.env`, `DeepSeekHarness` + профиль/патчи, модель z.ai; aiogram: allowlist, группа, chat→session, текст вход/выход, «печатает…»; `/start /help /new /status`; `/remind` + SQLite + APScheduler; MCP-сервер с напоминаниями и `web_search`/`web_fetch`; `deploy/` |
| **1 — удобство** | фото, голос → текст (whisper.cpp/faster-whisper локально), голосовые ответы?, `/reminders` кнопки, статусы инструмента («🔍 ищу…») из `on_notification`, метрики |
| **2 — интеграции** | approvals/questions → кнопки, ежедневные сводки, Home Assistant / календарь как MCP-тулзы, Office (`deepseek_harness.office`) для присланных документов |

---

## 8. Риски и меры

| Риск | Мера |
|---|---|
| Агент с файловыми тулзами | `workspace-write`, shell отключён патчем, cwd = `workspace/`, allowlist до LLM |
| Токен бота / ключ z.ai | только в `.env` (chmod 600), не в логах; ротация |
| SDK и DSH — rc-версии | версии закреплены в `pyproject.toml`; DSH-рантайм приезжает тем же wheel; перед обновлением — прогон на локальном DSH_HOME |
| Латентность LLM | «печатает…», фазы из `on_notification` |
| Лимиты Telegram | резка ≤4096, очередь исходящих, `retry_after` |
| Группы: privacy mode | бот получает только команды/упоминания/ответы — совпадает с нашей политикой |
| Пропущенные напоминания при простое | шлём всё, что <24 ч, при старте |
| Веб-поиск | свой MCP (DuckDuckGo/Tavily), не DeepSeek Search API |

---

## 9. Размещение: VPS на reg.ru

* **ОС:** Ubuntu 24.04 LTS (Python 3.12 из apt — подходит, SDK требует ≥3.10).
* **Ресурсы:** 1–2 vCPU, **2 ГБ RAM**, 20 ГБ SSD, swap 1–2 ГБ.
* **KVM** предпочтительно, но с отключённым shell песочница bubblewrap не нужна — требования мягче, чем в первой версии.
* **Node.js не нужен** — рантайм `dsh` внутри wheel `deepseek-harness-runtime-bin` (Linux x64/arm64).
* **Сеть:** `api.telegram.org`, API z.ai, PyPI.
* **Процессы:** один systemd-юнит `tg-assistant` (бот сам стартует `dsh` и MCP-сервер); `DSH_HOME=/opt/home-assistant/dsh-home`; `Restart=always`; логи в journald.
* **Браузерный UI DSH** (по желанию): `dsh --profile web` на том же `DSH_HOME` через SSH-туннель — смотреть сессии; он не обслуживает SDK-клиента.
* **Бэкапы:** `dsh-home/sessions` + `data/*.db` + `.env`.

---

## 10. Решения

* Код — **только Python**. YAML-патчи DSH — конфигурация, не код.
* Сценарий: группа «2 человека + ассистент»; MVP — текст; без shell/computer-use.
* Модель: тот же провайдер z.ai (ключ переносим).
* Размещение: VPS на reg.ru; поллер Telegram один.
* Общая сессия на чат (или на топик); `/new` — для обоих; личное — в личке с ботом.

---

## Приложение. Проверенные факты

**Python SDK (`deepseek-harness-sdk 0.3.0rc2`, PyPI, 2026-12-15)**
* Python ≥3.10; зависимости `deepseek-harness-runtime-bin==0.3.0rc2`, `pydantic>=2.12`; платформы Linux x64/arm64, macOS arm64, Windows x64; MIT.
* `DeepSeekHarness(dsh_home, cwd, provider, model, reasoning_effort, max_tokens, base_url, api_key, profile, patches, approval_requests, on_user_question)`; `base_url`/`api_key` переопределяют `DEEPSEEK_BASE_URL`/`DEEPSEEK_API_KEY`.
* `run(input, session_id=, time_zone=, on_notification=)` → `RunResult(session_id, final_response, finish_reason, events, notifications)`; повторный вызов с тем же `session_id` продолжает диалог; `resume_session(id, {"permission_mode": …})`, `start_session(id)`.
* Профили: `sdk` (полный; режимы `read-only` / `workspace-write` / `danger-full-access`), `sdk-minimal` (опасный по умолчанию), `sdk-preset` (пресеты Web-приложения).
* Нативные команды через `run()`: `/compact`, `/permission`, `/plan`, `/goal`; картинки content-блоками; лог рантайма — logger `deepseek_harness.runtime`.
* `deepseek_harness.office` — конвертация/пересчёт/рендер Office без агента.

**DSH Desktop 0.3.0-rc.5**
* Смонтированы: `schedule`, `web*`, `credentials-local`, `storage-domain/json`, `session-persistence-jsonl`, `fs-sandbox`, `permission-presets`, `mcp-manager`.
* В протоколе, но не в сборке: `im`, `imConnector`, `webhookRuntime` — поэтому план через `dsh-im*` отвергнут.
* `engines.node` npm-пакета `@deepseek-ai/dsh` — `^24.22.3 || >=26.13.1` (неактуально для SDK-подхода, где Node не нужен).
* `web_search` DSH идёт через DeepSeek Search API с отдельным биллингом — баланс нулевой (HTTP 402).
