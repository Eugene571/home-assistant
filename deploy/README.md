# Деплой на VPS (reg.ru, KVM, Ubuntu 24.04 LTS)

## 1. Заказать сервер
* KVM, 1–2 vCPU, **2 ГБ RAM**, 20 ГБ SSD, Ubuntu 24.04 LTS.
* Сеть должна доставать `api.telegram.org`, `api.z.ai`, `pypi.org`.

## 2. Залить проект
### Вариант A — через GitHub (рекомендуется)
1. Репозиторий уже инициализирован (`main`). Создайте **приватный** репозиторий на GitHub и запушьте:
   ```powershell
   git remote add origin https://github.com/<you>/home-assistant.git
   git push -u origin main
   ```
2. Один раз скопируйте `.env` на сервер: `scp -i "$env:USERPROFILE\.ssh\home_assistant_ssh" .env root@<VPS_IP>:/root/.env`
3. Settings → **Secrets and actions → Actions**: `VPS_HOST` (= IP), `SSH_PRIVATE_KEY` (содержимое `~/.ssh/home_assistant_ssh` целиком), `REPO_URL` (`git@github.com:<you>/home-assistant.git`).
4. Вкладка **Actions**: пайплайн запускается сам на каждый push в `main` (тесты → деплой) или кнопкой **Run workflow**. При первом запуске job `deploy` сгенерирует на сервере его собственный ключ и напечатает публичную часть — добавьте её в GitHub → Settings → **Deploy keys** (read-only) и перезапустите job (Re-run). Дальше деплой идёт сам; первый — длинный (apt + runtime DSH), остальные — секунды. Хотите ручное подтверждение — Settings → Environments → `production` → Required reviewers.

### Вариант B — скриптом с ПК, без GitLab
(нужен и при деплое через GitHub, чтобы скопировать `.env`)
Самый простой путь — с ПК, одним скриптом (упакует, зальёт по SSH и запустит `install.sh`):
```powershell
cd "C:\Users\eugen\OneDrive\Рабочий стол\home assistant"
powershell -ExecutionPolicy Bypass -File deploy\push.ps1          # IP и ключ можно переопределить: -Ip … -Key …
```
Перед запуском **остановите локального бота** — два поллера с одним токеном конфликтуют.

Вручную:
```sh
# на своём ПК — если проект в git
ssh root@<VPS_IP> 'git clone <repo-url> /opt/home-assistant'
# или скопировать каталог
scp -r ./home-assistant root@<VPS_IP>:/opt/home-assistant
```
`.env` с секретами приезжает вместе с архивом; windows-пути `DSH_HOME`/`DB_PATH` в нём `install.sh` комментирует — на сервере используются пути по умолчанию.

## 3. Установить
```sh
ssh root@<VPS_IP>
cd /opt/home-assistant && sudo bash deploy/install.sh
```
Скрипт поставит Python-зависимости (включая `deepseek-harness-sdk` с собственным рантаймом `dsh`), создаст `dsh-home/`, `.env` из примера, пользователя `assistant` и сервис `tg-assistant`.

## 4. Заполнить `.env`
```sh
nano /opt/home-assistant/.env   # TELEGRAM_BOT_TOKEN, ALLOWED_USER_IDS, GROUP_CHAT_ID, DEFAULT_CHAT_ID, ZAI_API_KEY
systemctl restart tg-assistant
journalctl -u tg-assistant -f   # строки «Агент DSH готов» и «Бот @… запущен»
```
Как получить каждый id — в корневом README (раздел «Первый запуск»).

## 5. Проверить строку профиля для отключения shell
```sh
cd /opt/home-assistant && export DSH_HOME=$PWD/dsh-home
.venv/bin/dsh --profile sdk --dump-config | grep -E 'tool-(bash|pwsh)'
```
Если id строк отличаются от `tool-bash` / `tool-pwsh`, поправьте `dsh/patches/assistant.yml.tmpl` и перезапустите сервис.

## 6. Смотреть сессии в браузере (необязательно)
Веб-UI DSH работает с тем же `DSH_HOME` и не мешает боту:
```sh
ssh -L 3080:127.0.0.1:3080 root@<VPS_IP>   # на своём ПК
# на сервере: cd /opt/home-assistant && .venv/bin/dsh --profile web --port 3080
```
Откройте напечатанный URL с токеном на своём ПК.

## Обновление
```sh
cd /opt/home-assistant && git pull && .venv/bin/pip install -e ".[search]" && systemctl restart tg-assistant
```

## Блокировка Telegram хостером (reg.ru)
Сети reg.ru режут исходящие к диапазонам Telegram на своём пограничном маршрутизаторе (трассировка обрывается на хопе `195.22.214.135` с `!H`), но фильтр неполный: `149.154.167.220:443` пропускает — там настоящий Bot API (сертификат `CN=api.telegram.org`).
* Диагностика: `bash deploy/check_telegram.sh` (DNS, файрвол, TCP по IP, трассировка) и `bash deploy/check_telegram2.sh` (TLS/HTTPS к кандидатам).
* Обход: `bash deploy/pin_telegram_ip.sh` — подбирает рабочий IP, закрепляет в `/etc/hosts` (бэкоп в `/etc/hosts.bak.*`), перезапускает бота и ставит таймер `tg-pin-check.timer` (проверка раз в сутки и после загрузки; если IP умрёт — подберёт другой).
* Если ни один IP не отвечает: тикет в reg.ru, прокси (`TELEGRAM_PROXY` в `.env`), или другая площадка.

## Бэкапы
`/opt/home-assistant/.env`, `data/` (SQLite), `dsh-home/` (сессии JSONL, профиль), `workspace/` (память агента).
