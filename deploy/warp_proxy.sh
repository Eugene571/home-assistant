#!/usr/bin/env bash
# Обход блокировки Telegram хостером: Cloudflare WARP в режиме локального SOCKS5-прокси (127.0.0.1:40000).
# Через прокси идёт только трафик бота к Telegram; z.ai, поиск и прочее — напрямую.
# Запуск на сервере:  cd /opt/home-assistant && bash deploy/warp_proxy.sh
set -euo pipefail

APP_DIR=/opt/home-assistant
SERVICE=tg-assistant
PROXY="socks5h://127.0.0.1:40000"

. /etc/os-release
export DEBIAN_FRONTEND=noninteractive
echo "==> установка cloudflare-warp (Ubuntu ${VERSION_CODENAME})"
apt-get install -y gnupg curl >/dev/null
curl -fsSL https://pkg.cloudflareclient.com/pubkey.gpg | gpg --yes --dearmor -o /usr/share/keyrings/cloudflare-warp-archive-keyring.gpg
codename="$VERSION_CODENAME"
for c in "$VERSION_CODENAME" noble jammy; do
  if curl -fsSI "https://pkg.cloudflareclient.com/dists/$c/Release" >/dev/null 2>&1; then codename="$c"; break; fi
done
echo "deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] https://pkg.cloudflareclient.com/ $codename main" > /etc/apt/sources.list.d/cloudflare-client.list
apt-get update -y >/dev/null
apt-get install -y cloudflare-warp >/dev/null
systemctl enable --now warp-svc >/dev/null 2>&1 || true
sleep 2

echo "==> регистрация и режим прокси"
warp() { warp-cli --accept-tos "$@"; }
warp registration new >/dev/null 2>&1 || true
# warp-cli 2025+: `mode proxy`; старые версии: `set-mode proxy`
warp mode proxy >/dev/null 2>&1 || warp set-mode proxy >/dev/null
# переподключаться после рестарта сервера (новый и старый синтаксис)
warp always-on on >/dev/null 2>&1 || warp set-always-on on >/dev/null 2>&1 || true

echo "==> подключение WARP (ждём до 40 с, пробуем WireGuard и MASQUE)"
connected=""
for proto in WireGuard MASQUE; do
  warp tunnel protocol set "$proto" >/dev/null 2>&1 || warp set-tunnel-protocol "$proto" >/dev/null 2>&1 || true
  warp connect >/dev/null 2>&1 || true
  for _ in $(seq 1 20); do
    sleep 2
    if warp status 2>/dev/null | grep -qi "^Status update: Connected"; then connected="$proto"; break 2; fi
  done
done
warp status || true
if [ -z "$connected" ]; then
  echo "!! WARP не подключился ни по одному протоколу. Последние строки демона:"
  journalctl -u warp-svc -n 8 --no-pager || true
  echo "!! Похоже, хостер блокирует туннельные протоколы. Варианты: тикет reg.ru, платный прокси, другая площадка."
  exit 1
fi
echo "туннель: $proto"

echo "==> проверка Telegram через прокси"
code="$(curl -sS -m 15 -x "$PROXY" -o /dev/null -w '%{http_code}' https://api.telegram.org/ || true)"
echo "api.telegram.org через WARP: HTTP ${code:-нет ответа}"
if [ "$code" != "200" ]; then
echo "!! WARP не пробил блокировку. Отключаю прокси и выхожу; варианты: тикет reg.ru, платный прокси, другая площадка."
  warp disconnect >/dev/null 2>&1 || true
  exit 1
fi

echo "==> включаю прокси в .env и перезапускаю $SERVICE"
cd "$APP_DIR"
grep -q '^TELEGRAM_PROXY=' .env && sed -i "s#^TELEGRAM_PROXY=.*#TELEGRAM_PROXY=$PROXY#" .env || echo "TELEGRAM_PROXY=$PROXY" >> .env
.venv/bin/pip install -q -e ".[proxy]"
chown -R assistant:assistant "$APP_DIR"
systemctl restart "$SERVICE"
sleep 6
systemctl --no-pager --lines=12 status "$SERVICE" || true
journalctl -u "$SERVICE" -n 8 --no-pager
echo "==> готово"
