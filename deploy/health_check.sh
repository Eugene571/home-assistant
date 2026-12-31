#!/usr/bin/env bash
# Проверка здоровья каждые 10 минут (tg-health-check.timer). Алерт — только при смене состояния.
set -u
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STATE=/var/lib/home-assistant
mkdir -p "$STATE"
alert() { bash "$APP_DIR/deploy/alert.sh" "$1"; }

# 1. сервис: должен быть active ( activating дольше пары минут = crash loop)
state="$(systemctl is-active tg-assistant 2>/dev/null || echo unknown)"
if [ "$state" = "active" ]; then
  rm -f "$STATE/service_down"
else
  if [ ! -f "$STATE/service_down" ]; then
    touch "$STATE/service_down"
    alert "🔴 <b>tg-assistant: $state</b> — Добби не работает. journalctl -u tg-assistant -n 50"
  fi
fi

# 2. диск приложения
pct="$(df --output=pcent "$APP_DIR" 2>/dev/null | tail -1 | tr -dc '0-9')"
if [ -n "$pct" ] && [ "$pct" -ge 85 ]; then
  [ -f "$STATE/disk" ] || { touch "$STATE/disk"; alert "🟠 <b>Диск ${pct}%</b> на VPS — пора чистить (df -h, журналы, dsh-home/sessions)"; }
else
  rm -f "$STATE/disk"
fi

# 3. память
avail="$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo 2>/dev/null)"
if [ -n "$avail" ] && [ "$avail" -lt 150 ]; then
  [ -f "$STATE/mem" ] || { touch "$STATE/mem"; alert "🟠 <b>RAM: свободно ${avail} МБ</b> — близко к исчерпанию"; }
else
  rm -f "$STATE/mem"
fi

# 4. закреплённый IP Telegram (скрипт сам переподберёт рабочий; алерт — если ни один не отвечает)
if ! bash "$APP_DIR/deploy/pin_telegram_ip.sh" --check >/dev/null 2>&1; then
  [ -f "$STATE/pin" ] || { touch "$STATE/pin"; alert "🟠 <b>Закреплённый IP Telegram не отвечает</b>, рабочий не найден — Добби без связи с Telegram"; }
else
  rm -f "$STATE/pin"
fi
