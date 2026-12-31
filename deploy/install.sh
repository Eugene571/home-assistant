#!/usr/bin/env bash
# Установка Telegram-ассистента на VPS (Ubuntu 24.04 / Debian 12). Запускать из корня проекта:
#   sudo bash deploy/install.sh
# Переменные: APP_DIR (по умолчанию /opt/home-assistant)
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/home-assistant}"
SERVICE_NAME=tg-assistant
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Запустите от root: sudo bash deploy/install.sh"; exit 1; }

log "Системные пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Нужен Python >= 3.10"' || {
  echo "Python $(python3 --version) слишком старый для deepseek-harness-sdk (нужно >= 3.10)"; exit 1; }

if ! swapon --show 2>/dev/null | grep -q .; then
  log "swap 1 ГБ (на тарифе его нет, а рантайму DSH он нужен про запас)"
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile \
    && echo '/swapfile none swap sw 0 0' >> /etc/fstab || echo "swap не настроен — продолжаем"
fi

log "Каталог приложения: $APP_DIR"
mkdir -p "$APP_DIR"
if [ "$SRC_DIR" != "$APP_DIR" ]; then
  tar --exclude=.venv --exclude=data --exclude=dsh-home --exclude=.env --exclude='*.egg-info' -cf - -C "$SRC_DIR" . | tar -xf - -C "$APP_DIR"
fi
cd "$APP_DIR"

log "venv и зависимости (SDK принесёт собственный рантайм dsh, Node не нужен)"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip >/dev/null
echo "Python: $(.venv/bin/python --version)"
if ! .venv/bin/pip install -e ".[search]"; then
  echo "!! [search] (ddgs) не поставился на этой Python — ставлю без него; поиск переключите на tavily/brave или none"
  .venv/bin/pip install -e .
fi
if grep -qE '^TELEGRAM_PROXY=.+' .env 2>/dev/null; then .venv/bin/pip install -q -e ".[proxy]"; fi

log ".env"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "!! Заполните $APP_DIR/.env (TELEGRAM_BOT_TOKEN, ALLOWED_USER_IDS, GROUP_CHAT_ID, ZAI_API_KEY),"
  echo "!! затем: systemctl restart $SERVICE_NAME"
fi
# .env приехал с Windows: windows-пути к dsh-home/базе на сервере не нужны, используем пути по умолчанию
sed -i -E 's#^(DSH_HOME|DB_PATH|LOG_FILE)=.*[A-Za-z]:\\.*#\# (windows-путь) &#' .env
chmod 600 .env || true

log "Инициализация DSH_HOME (профиль sdk создаётся при первом запуске)"
export DSH_HOME="$APP_DIR/dsh-home"
.venv/bin/dsh --profile sdk --dump-config >/dev/null || true
echo "Проверьте id строк shell в профиле (патч их отключает):"
echo "  .venv/bin/dsh --profile sdk --dump-config | grep -E 'id: tool-(bash|pwsh)'"

log "systemd: $SERVICE_NAME"
id assistant >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin assistant
chown -R assistant:assistant "$APP_DIR"
sed "s#__APP_DIR__#$APP_DIR#g" deploy/tg-assistant.service > "/etc/systemd/system/$SERVICE_NAME.service"
grep -qE '^MONITOR_CHAT_ID=.+' .env 2>/dev/null || echo "!! Для мониторинга добавьте в .env: MONITOR_CHAT_ID и MONITOR_TOPIC_ID (топик группы)"
bash deploy/install_units.sh
systemctl enable --now "$SERVICE_NAME"
sleep 2
systemctl --no-pager --lines=20 status "$SERVICE_NAME" || true
log "Готово. Логи: journalctl -u $SERVICE_NAME -f"
