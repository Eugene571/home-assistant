#!/usr/bin/env bash
# Выполняется на VPS по SSH из GitLab CI: подтянуть код, поставить зависимости, перезапустить сервис.
# Первый запуск: clone + deploy/install.sh (apt, swap, venv, systemd). Последующие: pull + pip + restart.
set -euo pipefail

APP_DIR=/opt/home-assistant
SERVICE=tg-assistant

command -v git >/dev/null 2>&1 || { export DEBIAN_FRONTEND=noninteractive; apt-get update -y >/dev/null && apt-get install -y git >/dev/null; }

# Доступ к приватному репозиторию: у сервера свой ключ, его публичная часть — Deploy key в GitHub.
if [ ! -f /root/.ssh/github_deploy ]; then
  echo "==> генерирую deploy key для сервера"
  mkdir -p /root/.ssh && chmod 700 /root/.ssh
  ssh-keygen -q -t ed25519 -N "" -C "home-assistant-vps" -f /root/.ssh/github_deploy
  grep -q "Host github.com" /root/.ssh/config 2>/dev/null || printf 'Host github.com\n  User git\n  IdentityFile /root/.ssh/github_deploy\n  IdentitiesOnly yes\n' >> /root/.ssh/config
  ssh-keyscan -H github.com >> /root/.ssh/known_hosts 2>/dev/null || true
fi
if ! git ls-remote --exit-code "$REPO_URL" HEAD >/dev/null 2>&1; then
  echo "!! Сервер ещё не имеет доступа к репозиторию. Добавьте эту строку как Deploy key"
  echo "!! (GitHub -> репозиторий -> Settings -> Deploy keys -> Add, read-only) и запустите деплой снова:"
  echo "!!"
  echo "!!   $(cat /root/.ssh/github_deploy.pub)"
  echo "!!"
  exit 2
fi

if [ ! -d "$APP_DIR/.git" ]; then
  echo "==> clone $REPO_URL -> $APP_DIR"
  mkdir -p "$(dirname "$APP_DIR")"
  git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"
git config --global --add safe.directory "$APP_DIR" >/dev/null 2>&1 || true
git remote set-url origin "$REPO_URL"

# .env привозим один раз с ПК: scp .env root@VPS:/root/.env
if [ ! -f .env ] && [ -f /root/.env ]; then
  mv /root/.env .env
fi

echo "==> код: $(git rev-parse --short HEAD) -> origin/main"
git fetch --prune origin
git reset --hard origin/main

if [ ! -d .venv ]; then
  bash deploy/install.sh       # первый раз: система, swap, venv, сервис (заодно чинит windows-пути в .env)
fi
.venv/bin/pip install -q -e ".[search]" || .venv/bin/pip install -q -e .
grep -qE '^TELEGRAM_PROXY=.+' .env 2>/dev/null && .venv/bin/pip install -q -e ".[proxy]" || true

if [ ! -f .env ]; then
  echo "!! Нет $APP_DIR/.env — скопируйте с ПК:  scp .env root@\$VPS_HOST:/root/.env  и запустите деплой снова"; exit 1
fi
chmod 600 .env || true
chown -R assistant:assistant "$APP_DIR" 2>/dev/null || true

bash deploy/install_units.sh   # юниты и таймеры мониторинга — актуальны после каждого деплоя
systemctl restart "$SERVICE"
sleep 4
systemctl --no-pager --lines=15 status "$SERVICE" || true
echo "==> готово; логи: journalctl -u $SERVICE -f"
