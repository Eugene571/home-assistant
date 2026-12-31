#!/usr/bin/env bash
# Установить/обновить systemd-юниты бота из репозитория (идемпотентно, запуск от root).
# Вызывается из install.sh (первая установка) и remote.sh (каждый деплой).
set -euo pipefail
APP_DIR=/opt/home-assistant
cd "$APP_DIR"

sed "s#__APP_DIR__#$APP_DIR#g" deploy/tg-assistant.service > /etc/systemd/system/tg-assistant.service
cp deploy/tg-assistant-alert.service deploy/tg-health-check.service deploy/tg-health-check.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable tg-health-check.timer >/dev/null 2>&1 || true
systemctl start tg-health-check.timer >/dev/null 2>&1 || true
echo "units: tg-assistant(+OnFailure alert), tg-health-check.timer=$(systemctl is-active tg-health-check.timer)"
