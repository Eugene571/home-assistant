# home-assistant — Telegram-ассистент на базе DeepSeek Harness

Весь код на Python. Агент — DSH через официальный `deepseek-harness-sdk` (рантайм `dsh` приезжает вместе с SDK, Node.js не нужен).
Модель — z.ai / GLM. Инструменты агента — Python MCP-сервер: напоминания Telegram и веб-поиск.
Архитектура и обоснование решений — в [ARCHITECTURE.md](ARCHITECTURE.md).

## Схема

```
Telegram ◀─▶ aiogram (app/) ── DeepSeekHarness SDK ──▶ dsh --profile sdk (агент: GLM, файлы, компактизация)
                   │  chat → session_id (SQLite)                      ▲ MCP (stdio)
                   │  напоминания: SQLite + цикл каждые 10 с          │
                   └──────────────────────────────────────▶ mcp_tools/server.py (create_reminder, web_search, …)
```

## Первый запуск (локально, Windows)

1. **Python ≥ 3.10** и venv (лучше вне OneDrive — там тысячи файлов, синхронизация будет тормозить):
   ```powershell
   py -3 -m venv C:\venvs\home-assistant
   C:\venvs\home-assistant\Scripts\pip install -e ".[search]"
   ```
   Первый запуск SDK скачает рантайм DSH (это нормально, подождите). Далее команды — через `C:\venvs\home-assistant\Scripts\python`.
2. **Бот в Telegram**: @BotFather → `/newbot` → скопируйте токен.
3. `.env`: скопируйте `.env.example` → `.env`, вписав `TELEGRAM_BOT_TOKEN` и `ZAI_API_KEY` (тот же ключ z.ai, что и в DSH Desktop). Пока оставьте `AGENT_ENABLED=false`.
4. Запуск: `C:\venvs\home-assistant\Scripts\python -m app.main` — в личке боту `/start`: он пришлёт ваш `user_id`. То же делает второй участник.
5. Создайте группу, добавьте бота, напишите в ней `/status` — получите `chat_id`.
6. В `.env`: `ALLOWED_USER_IDS=<id1>,<id2>`, `GROUP_CHAT_ID=<chat_id>`, `DEFAULT_CHAT_ID=<chat_id>`, `AGENT_ENABLED=true`. Перезапустите.
7. Проверьте, что агент видит инструменты: спросите в группе «напомни через 2 минуты выпить чай» — должно прийти подтверждение с временем, а через 2 минуты — «⏰ …».

Какие данные нужны и где их взять:

| Данные | Где взять | Куда вписать |
|---|---|---|
| Токен бота | @BotFather → /newbot | `TELEGRAM_BOT_TOKEN` |
| user_id обоих | `/start` боту в личке | `ALLOWED_USER_IDS` |
| id группы | `/status` в группе (id меняется, если группа превращается в супергруппу — бот подскажет новый) | `GROUP_CHAT_ID`, `DEFAULT_CHAT_ID` |
| Ключ z.ai | как в DSH Desktop (Settings → Models) | `ZAI_API_KEY` |
| Поиск (необязательно) | Tavily / Brave API key | `SEARCH_PROVIDER`, `SEARCH_API_KEY` |

Секреты — только в `.env` (он в `.gitignore`), не в чате и не в коммитах.

## Команды бота

| Команда | Что делает |
|---|---|
| `/start`, `/help` | справка; `/start` в личке показывает ваш user_id и chat_id |
| `/new` | новая сессия DSH для чата (общая для обоих участников) |
| `/remind 15:00 купить хлеб` | напоминание без LLM: `15:00`, `1h30m`, `45m`, `завтра 9:00`, `вт 10:00`, `31.12 12:00` |
| `/reminders` | список активных напоминаний |
| `/cancel 12` / `/cancel хлеб` | отменить по номеру или по слову |
| `/status` | состояние: агент, uptime, сессия, число напоминаний, chat_id |

Картинки (фото или файлы jpg/png/webp/gif, альбомами до 6 штук) агент видит: они пережимаются и передаются модели вместе с подписью; копии — в `workspace/inbox/`. В группе картинка обрабатывается, если подпись адресована боту, это ответ на его сообщение или это личка.

В группе бот отвечает на команды, `@упоминания`, ответы на свои сообщения и на алиас в начале сообщения («Добби, сколько времени?»); в личке — на всё. Естественный язык («напомни завтра в три позвонить маме») понимает агент через MCP-инструмент `create_reminder`.

Чтобы алиас работал в группе, у бота должен быть выключен privacy mode: BotFather → `/setprivacy` → ваш бот → **Disable** (иначе Telegram не присылает боту сообщения без @упоминания). Неадресованные сообщения бот молча игнорирует. Алиасы — `BOT_ALIASES`, обращения агента к людям — `USER_NAMES` (`<user_id>:<имя>`), без записи берётся Telegram first_name.

## Настройка агента
* Персона и правила: `dsh/persona/AGENTS.md` (подаётся агенту плагином `dsh-persona` через патч).
* Профиль DSH: `dsh/patches/assistant.yml.tmpl` — модель z.ai, отключение shell, подключение MCP-сервера. Генерируется в `dsh/patches/generated/`.
* Рабочая папка агента: `workspace/` (файлы, `memory/notes.md`, `inbox/`), права `workspace-write`.

## Деплой на VPS
[deploy/README.md](deploy/README.md) — `sudo bash deploy/install.sh` создаёт venv, `dsh-home/` и systemd-сервис `tg-assistant`.

## Тесты
```sh
pip install -e ".[dev]" && pytest
```

## Логи и диагностика
* Бот пишет в консоль и в `logs/assistant.log` (ротация 2 МБ × 3). Строка `Сообщение chat=… allowed=… addressed=…` — каждое входящее, `Агент ответил за N с` — завершение хода.
* `python scripts/check_agent.py` — агент без Telegram (новая сессия, короткий промпт).
* `python scripts/dump_session.py <dsh-home>/sessions/**/session.v4.jsonl.zstd --tail 60` — компактная timeline журнала сессии DSH: ходы, вызовы инструментов, ошибки (например, квота z.ai `429 QUOTA`).
* При исчерпании квоты z.ai (лимит на 5 часов) бот сам объясняет причину и до сброса не дёргает модель; команды `/remind` продолжают работать.

## Мониторинг
Уведомления идут в отдельный топик группы (`MONITOR_CHAT_ID`, `MONITOR_TOPIC_ID` в `.env`):
* **CI**: job `notify` в GitHub Actions — 🔴 тесты упали / 🔴 деплой не удался / 🟡 отменён / ✅ деплой прошёл (успех отключается variable `NOTIFY_SUCCESS=0`). Нужны secret `TELEGRAM_BOT_TOKEN` и variables `TELEGRAM_MONITOR_CHAT`, `TELEGRAM_MONITOR_TOPIC`.
* **Краш и рестарт**: при старте бот проверяет маркер чистого завершения (`data/running.marker`) — если прошлый процесс убит, шлёт алерт с хвостом лога. Если сервис упал и не перезапустился (restart limit), systemd `OnFailure=` вызывает `deploy/alert-failure.sh`.
* **Здоровье сервера** каждые 10 мин (`tg-health-check.timer`, `deploy/health_check.sh`): сервис `active`, диск < 85 %, RAM > 150 МБ, закреплённый IP Telegram отвечает. Алерт только при смене состояния.
* **События агента**: таймаут ответа и исчерпание квоты z.ai (с cooldown 30 мин).
* **Ежедневная сводка в 09:00**: uptime, сообщения и вызовы агента, ошибки/таймауты, доставленные напоминания, диск и RAM.
* Ручная отправка в топик с сервера: `bash /opt/home-assistant/deploy/alert.sh "текст"`.

## Раскладка
```
app/          бот и логика: config, db, timeutil, bot/ (admission, handlers, outbound, typing), agent/ (harness, sessions), reminders/ (parse, store, scheduler)
mcp_tools/    MCP-сервер инструментов агента: server.py, search.py
dsh/          patches/assistant.yml.tmpl (профиль sdk), persona/AGENTS.md
workspace/    рабочая папка агента
deploy/       install.sh, tg-assistant.service, README.md
tests/        unit-тесты парсера напоминаний и разметки
```
