# home-assistant — Добби, Telegram-ассистент на базе DeepSeek Harness

Весь код на Python. Агент — DSH через официальный `deepseek-harness-sdk` (рантайм `dsh` приезжает вместе с SDK, Node.js не нужен). Модель — z.ai / GLM (`glm-5.3-flash`, reasoning `low`; переключается через `.env`). Инструменты агента — Python MCP-сервер: напоминания Telegram и веб-поиск. Работает 24/7 на VPS reg.ru (Ubuntu 26.04, 1 vCPU / 2 ГБ), деплой — GitHub Actions.

Дизайн и обоснование решений — [ARCHITECTURE.md](ARCHITECTURE.md), эксплуатация сервера — [deploy/README.md](deploy/README.md).

## Схема

```
Telegram ◀─▶ aiogram (app/) ── DeepSeekHarness SDK ──▶ dsh --profile sdk (агент: GLM, файлы, компактизация)
   │            │  chat/thread → session_id (SQLite)                ▲ MCP (stdio)
   │            │  напоминания: SQLite + цикл каждые 10 с            │
   │            │  мониторинг → топик «monitoring»                   │
   │            └───────────────────────────▶ mcp_tools/server.py ────┘
   │                                          (create_reminder, web_search, web_fetch)
GitHub Actions ── push в main → pytest → SSH-деплой → systemctl restart tg-assistant
```

## Команды бота

| Команда | Что делает |
|---|---|
| `/start`, `/help` | справка; `/start` в личке показывает ваш `user_id` и `chat_id` |
| `/new` | новая сессия DSH для чата/топика (общая для обоих участников) |
| `/remind 15:00 купить хлеб` | напоминание без LLM: `15:00`, `1h30m`, `45m`, `завтра 9:00`, `вт 10:00`, `31.12 12:00` |
| `/remind каждый месяц 23 12:00 пополнить VPS` | повторяющееся: `каждый месяц 23 [12:00]`, `каждый год 02.11 [12:00]` |
| `/reminders` | список активных напоминаний (🔁 — повторяющиеся) |
| `/cancel 12` / `/cancel хлеб` | отменить по номеру или по слову (повторяющееся отменяется целиком) |
| `/quota` | остаток квоты z.ai: 5-часовое окно и 7 дней (бар + проценты после первой калибровки) |
| `/status` | состояние: агент, очередь чата, uptime, сессия, напоминания, `chat_id` |

Естественный язык («напомни завтра в три позвонить маме», «напоминай каждый месяц 23-го про VPS») понимает агент через MCP-инструмент `create_reminder` (повторы — параметр `rrule`: `monthly:23` / `yearly:11-02`); «отмени про хлеб» — через `cancel_reminder`.

## Поведение в чате

* **Алиас**: сообщение, начинающееся с «Добби» / «dobby» (настраивается `BOT_ALIASES`), — обращение к боту; алиас срезается, агент получает чистый вопрос. В группе также: `/команды`, `@im_dobby_home_bot`, ответы на его сообщения. В личке — всё. Неадресованное молча игнорируется.
  Для работы алиаса в группе нужен privacy mode Disable: BotFather → `/setprivacy` (иначе Telegram не присылает боту сообщения без @упоминания).
* **Картинки**: фото и файлы jpg/png/webp/gif (альбомы до 6 штук) пережимаются до 1600 px и передаются модели с подписью; копии — в `workspace/inbox/`. В группе обрабатывается, если подпись адресована боту, это ответ на его сообщение или личка; на «голую» картинку — подсказка не чаще раза в 10 минут. Документы не-картинки пока не читаются.
* **Имена**: агент обращается «Женя, …» — из `USER_NAMES` (`<user_id>:<имя>`), без записи — Telegram first_name.
* **Топик `monitoring`** — служебный: туда идут уведомления, человеческие сообщения в нём бот игнорирует (команды работают).
* Квота z.ai исчерпана → бот объясняет и называет время сброса; до сброса модель не дёргается, команды `/remind` и т.п. работают.

## Настройка агента

* Персона и правила: `dsh/persona/AGENTS.md` — подаётся агенту плагином `dsh-persona` через патч (имя «Добби», модель GLM/z.ai, нейтральные формулировки, стиль ответов).
* Профиль DSH: `dsh/patches/assistant.yml.tmpl` — провайдер z.ai (`llm-pi-ai`), отключение shell, подключение MCP-сервера, persona. Генерируется при старте в `dsh/patches/generated/`.
* Рабочая папка агента: `workspace/` (файлы, `memory/notes.md`, `inbox/`), права `workspace-write`, shell выключен.
* Модель/усилие: `ZAI_MODEL`, `REASONING_EFFORT` в `.env` (сейчас `glm-5.3-flash` / `low`); на сервере менять через `deploy/set_model_flash.sh` или правкой `.env` + restart.

## `.env` — полный список

Скопируйте `.env.example` → `.env`. Ключи:

| Переменная | Назначение |
|---|---|
| `TELEGRAM_BOT_TOKEN` | токен от @BotFather |
| `ALLOWED_USER_IDS` | `user_id` всех допущенных, через запятую |
| `GROUP_CHAT_ID` / `DEFAULT_CHAT_ID` | id группы (и чат по умолчанию для напоминаний) |
| `BOT_ALIASES` | обращения без @ (`Добби,dobby`) |
| `USER_NAMES` | `user_id:Имя` для обращений агента |
| `MONITOR_CHAT_ID` / `MONITOR_TOPIC_ID` | топик monitoring (id форума и topic) |
| `ZAI_API_KEY`, `ZAI_MODEL`, `REASONING_EFFORT` | модель |
| `AGENT_ENABLED` | `false` — режим онбординга (команды без LLM) |
| `AGENT_TIMEOUT` | сек до освобождения очереди чата (600) |
| `SEARCH_PROVIDER` / `SEARCH_API_KEY` | `ddgs` (без ключа) / `tavily` / `brave` / `none` |
| `TELEGRAM_PROXY` / `HTTPS_PROXY` | прокси при блокировке хостера (extra `[proxy]`) |
| `DSH_HOME` / `DB_PATH` / `LOG_FILE` / `TIMEZONE` / `LOG_LEVEL` | пути и прочее; на сервере — пути по умолчанию |

Секреты — только в `.env` (в `.gitignore`), не в чате и не в коммитах.

## Локальный запуск (Windows, для разработки)

1. `py -3 -m venv C:\venvs\home-assistant; C:\venvs\home-assistant\Scripts\pip install -e ".[search]"`
2. `.env` с тестовым токеном бота (не боевым!) и `AGENT_ENABLED=false` для онбординга.
3. `C:\venvs\home-assistant\Scripts\python -m app.main`

**Важно**: боевой токен один, поллер должен быть один. Для локальной отладки создайте второго бота в BotFather. Перед деплоем на сервер локального бота остановите.

## Тесты

```sh
pip install -e ".[dev]" && pytest
```
34 теста: парсер `/remind`, Markdown→HTML, допуск/алиасы, учёт квоты. Тесты гоняются в CI перед каждым деплоем.

## Мониторинг

Уведомления — в топик `monitoring` (`MONITOR_CHAT_ID`, `MONITOR_TOPIC_ID`):

| Источник | Что присылает |
|---|---|
| GitHub Actions job `notify` | 🔴 тесты упали · 🔴 деплой не удался (ссылка на run) · 🟡 отменён · ✅ деплой прошёл (отключается variable `NOTIFY_SUCCESS=0`) |
| Бот при старте | ⚠️ «перезапущен после сбоя» + хвост лога — только если прошлый процесс не завершился чисто (маркер `data/running.marker`) |
| systemd `OnFailure=` | ⛔ сервис failed (restart limit) — через `deploy/alert-failure.sh` |
| `tg-health-check.timer` (10 мин) | 🔴 сервис не `active` · 🟠 диск ≥ 85 % · 🟠 RAM < 150 МБ · 🟠 закреплённый IP Telegram умер; алерт только при смене состояния |
| События агента | ⚠️ таймаут ответа · ⛔ квота z.ai (cooldown 30 мин) |
| Ежедневная сводка 09:00 | uptime, сообщения/вызовы агента, ошибки, квота 5ч/7д, напоминания, диск и RAM |

Ручная отправка с сервера: `bash /opt/home-assistant/deploy/alert.sh "текст"`.

## Диагностика

* Логи: консоль + `logs/assistant.log` (ротация 2 МБ × 3). На сервере: `journalctl -u tg-assistant -f`.
* `scripts/check_agent.py` — агент без Telegram (новая сессия, короткий промпт).
* `scripts/dump_session.py <dsh-home>/sessions/**/session.v4.jsonl.zstd [--tail 60]` — timeline журнала сессии DSH: ходы, вызовы инструментов, ошибки.
* `scripts/perf_markup.py` — замер разметки на патологических входах.
* Серверные: см. [deploy/README.md](deploy/README.md) (блокировка Telegram, диагностика `.env`, проб z.ai).

## Раскладка

```
app/            бот: main.py, config.py, context.py, db.py, monitor.py, timeutil.py
  bot/          admission.py, handlers.py, outbound.py, typing.py, images.py
  agent/        harness.py (SDK-обёртка), sessions.py, usage.py (квота)
  reminders/    parse.py, store.py, scheduler.py, recurrence.py (monthly/yearly)
mcp_tools/      server.py (FastMCP: напоминания, web_search/fetch), search.py
dsh/            patches/assistant.yml.tmpl, persona/AGENTS.md
workspace/      cwd агента: memory/notes.md, inbox/, AGENTS.md (генерируется)
scripts/        check_agent.py, dump_session.py, perf_markup.py
deploy/         install.sh, remote.sh, install_units.sh, alert*.sh, health_check.sh,
                pin_telegram_ip.sh, check_telegram*.sh, set_model_flash.sh, warp_proxy.sh (запасной),
                push.ps1, tg-assistant.service, tg-*.{service,timer}, README.md
.github/workflows/deploy.yml      CI: test → deploy → notify
tests/          unittest: parse, recurrence, scheduler, outbound, admission, monitor, usage
```
