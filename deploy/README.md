# Эксплуатация: VPS reg.ru, деплой, мониторинг

Текущее состояние: сервер работает, бот 24/7, автодеплой через GitHub Actions включён.

## Факты о сервере

* reg.ru, KVM, 1 vCPU / 2 ГБ RAM / 10 ГБ SSD, **Ubuntu 26.04.1 LTS** (Python 3.14 — подходит, SDK требует ≥3.10), IP `79.174.85.163`.
* Подключение: `ssh -i "$env:USERPROFILE\.ssh\home_assistant_ssh" root@79.174.85.163` (вход по паролю отключён: `/etc/ssh/sshd_config.d/00-hardening.conf`).
* Приложение: `/opt/home-assistant` (venv `.venv/`), данные: `/opt/home-assistant/dsh-home` (сессии), `data/` (SQLite: чаты, напоминания, usage), `logs/`, `workspace/` (память агента). Пользователь `assistant`.
* systemd: `tg-assistant.service` (`Restart=always`, `OnFailure=tg-assistant-alert.service`), таймеры `tg-health-check.timer` (10 мин) и `tg-pin-check.timer` (сутки). Юниты обновляются скриптом `deploy/install_units.sh` при каждом деплое.
* Swap 1 ГБ (`/swapfile`, создаёт `install.sh`).

## Деплой (GitHub Actions, `.github/workflows/deploy.yml`)

**Пуш в `main` → тесты (pytest) → деплой → уведомление в топик monitoring.** Коммиты, меняющие только `*.md`/`docs/**`, деплой не запускают. Ручной запуск — кнопка **Run workflow** (например, после правки `.env` на сервере — код не меняется, но рестарт нужен). Откат: `git revert` + push.

Секреты/variables репозитория (Settings → Secrets and actions):
* secret `VPS_HOST` = IP; `SSH_PRIVATE_KEY` = приватный ключ деплой-пользователя; `REPO_URL` = `git@github.com:Eugene571/home-assistant.git`.
* secret `TELEGRAM_BOT_TOKEN` (токен бота для уведомлений CI); variables `TELEGRAM_MONITOR_CHAT`, `TELEGRAM_MONITOR_TOPIC` (топик monitoring); optional variable `NOTIFY_SUCCESS=0` — без ✅-сообщений.
* Доступ сервера к приватному репо — **Deploy key** (`home-assistant-vps`, read-only); ключ генерируется сам при первом деплое (`deploy/remote.sh` печатает публичную часть).

Что делает `remote.sh` на сервере: clone (первый раз) → `git reset --hard origin/main` → `pip install -e ".[search]"` (extra `[proxy]` при наличии `TELEGRAM_PROXY` в `.env`) → `install_units.sh` → `systemctl restart tg-assistant` → status. `.env` на сервере деплой **не трогает**.

Запасной путь без CI: `deploy/push.ps1` (упаковка + scp + `install.sh`). Первичная установка: `sudo bash deploy/install.sh` — apt-пакеты, swap, venv, `dsh-home`, юниты, сервис.

## Смена модели агента

Модель и reasoning задают два места: `.env` на сервере (`ZAI_MODEL`, `REASONING_EFFORT`) и список моделей в `dsh/patches/assistant.yml.tmpl`. Сейчас: `glm-5.3-flash` / `low`. Процедура: правите обе стороны → push (автодеплой обновит шаблон) → перезапуск. Быстро только модель: `deploy/set_model_flash.sh` (sed `.env` + restart). Боевые значения — `glm-5.3-flash` / `low`; тяжёлые задачи — `glm-5.4` / `high`.

## Мониторинг

Уведомления в топик `monitoring` (адреса в `.env`: `MONITOR_CHAT_ID`, `MONITOR_TOPIC_ID`; их проставляет `deploy/fix_monitor_env.sh`). Источники и настройка CI-notify — в корневом README (раздел «Мониторинг»). Ручной алерт: `bash /opt/home-assistant/deploy/alert.sh "текст"`.

## Блокировка Telegram хостером (важно!)

reg.ru режет исходящие к диапазонам Telegram на пограничном маршрутизаторе (трассировка обрывается на хопе `195.22.214.135` с `!H`; IPv6 у тарифа нет). Фильтр неполный: `149.154.167.220:443` пропускает — там настоящий Bot API (сертификат `CN=api.telegram.org`).

* **Обход:** `deploy/pin_telegram_ip.sh` закрепляет рабочий IP в `/etc/hosts` (бэкап `/etc/hosts.bak.*`), перезапускает бота и ставит таймер `tg-pin-check.timer` — раз в сутки и после загрузки проверяет закреплённый IP, при смерти подбирает другой. **Если `/etc/hosts` сломают или пересоздадут сервер — выполнить скрипт заново**, иначе бот будет в вечных рестартах.
* **Диагностика:** `check_telegram.sh` (DNS, файрвол, TCP по IP, трассировка), `check_telegram2.sh` (TLS/HTTPS к кандидатам).
* Если все IP перестанут отвечать: тикет в reg.ru, `TELEGRAM_PROXY` в `.env` (+ extra `[proxy]`), либо смена площадки. WARP (`warp_proxy.sh`) пробовалcя — туннель reg.ru блокирует; оставлен как справка.

## Диагностика сервера

* Живой бот: `systemctl is-active tg-assistant` + `journalctl -u tg-assistant -f` (строки «Агент DSH готов», «Бот @… запущен»).
* Хвост лога приложения: `/opt/home-assistant/logs/assistant.log` (дублирует journald-строки приложения).
* Timeline сессий DSH: `scripts/dump_session.py /opt/home-assistant/dsh-home/sessions/**/session.v4.jsonl.zstd`.
* Квота z.ai: провайдер usage-эндпоинта не публикует (пробовали 22 пути — `probe_zai_usage*.sh`); учёт локальный — `/quota` в чате.
* `.env`-странности: `diag_env.sh`, `fix_monitor_env.sh` (история: PowerShell/sed записали `\n` литерально — починено отдельным скриптом).
* Проверка профиля (отключение shell): `cd /opt/home-assistant && .venv/bin/dsh --profile sdk --dump-config | grep -E 'tool-(bash|pwsh)'`.

## Смотреть сессии в браузере (необязательно)

Веб-UI DSH работает с тем же `DSH_HOME` и не мешает боту:
```sh
ssh -L 3080:127.0.0.1:3080 root@79.174.85.163   # на своём ПК
# на сервере: cd /opt/home-assistant && .venv/bin/dsh --profile web --port 3080
```

## Обновления и бэкапы

Обновление кода — просто `git push` (автодеплой). Ручное: `cd /opt/home-assistant && git pull && .venv/bin/pip install -e ".[search]" && systemctl restart tg-assistant`.

Бэкапить: `.env`, `data/` (SQLite), `dsh-home/` (сессии JSONL, профиль), `workspace/` (память агента). Ключи SSH (`~/.ssh/home_assistant_ssh*`) — на ПК.
