#!/usr/bin/env bash
# Обход фильтра reg.ru: закрепить в /etc/hosts IP Bot API, который фильтр пропускает.
# Перебираем известные адреса api.telegram.org, выбираем первый с рабочим TLS+HTTPS.
# Запуск:  bash pin_telegram_ip.sh            — подобрать и закрепить (идемпотентно), поставить таймер проверки
#          bash pin_telegram_ip.sh --check    — только проверить закреплённый IP; заменить, если умер (для таймера)
set -u
HOSTNAME_TG=api.telegram.org
CANDIDATES="149.154.167.220 149.154.167.197 149.154.175.53 149.154.175.100 149.154.166.110"
MARK="# home-assistant: pin Bot API (фильтр хостера)"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

alive() {  # $1 = ip; успех, если HTTPS к Bot API с этим IP вернул любой код (302/404 — тоже ответ)
  local code
  code="$(curl -sS -m 10 --resolve "$HOSTNAME_TG:443:$1" -o /dev/null -w '%{http_code}' "https://$HOSTNAME_TG/" 2>/dev/null || true)"
  [ -n "$code" ] && [ "$code" != "000" ]
}

if [ "${1:-}" = "--check" ]; then
  pinned="$(awk -v h="$HOSTNAME_TG" '$2==h {print $1; exit}' /etc/hosts 2>/dev/null)"
  if [ -n "$pinned" ] && alive "$pinned"; then
    echo "pin ok: $pinned"
    exit 0
  fi
  echo "закреплённый IP '${pinned:-нет}' не отвечает — подбираю заново"
fi

echo "=== перебор IP для $HOSTNAME_TG ==="
pick=""
for ip in $CANDIDATES; do
  if alive "$ip"; then printf "%-16s OK\n" "$ip"; [ -z "$pick" ] && pick="$ip"; else printf "%-16s нет\n" "$ip"; fi
done

if [ -z "$pick" ]; then
  echo "!! Ни один IP не отвечает — закреплять нечего. Варианты: тикет в reg.ru (хоп 9, 195.22.214.135 режет диапазоны Telegram), прокси, другая площадка."
  exit 1
fi
echo "=== выбран $pick ==="

cp /etc/hosts "/etc/hosts.bak.$(date +%Y%m%d-%H%M%S)"
sed -i '/api\.telegram\.org/d' /etc/hosts   # снять прежнее закрепление (других упоминаний в hosts нет)
printf '%-16s %s %s\n' "$pick" "$HOSTNAME_TG" "$MARK" >> /etc/hosts
echo "-- /etc/hosts:"; grep -n "$HOSTNAME_TG" /etc/hosts

echo "-- проверка через системный резолвер:"
getent ahostsv4 "$HOSTNAME_TG" | awk '{print $1}' | sort -u | tr '\n' ' '; echo
curl -sS -m 10 -o /dev/null -w 'HTTP %{http_code} connect=%{time_connect}s\n' "https://$HOSTNAME_TG/"

if systemctl is-enabled tg-assistant >/dev/null 2>&1; then
  echo "-- перезапуск tg-assistant"; systemctl restart tg-assistant; sleep 8
  systemctl is-active tg-assistant; journalctl -u tg-assistant -n 8 --no-pager
fi

# ежедневная проверка закрепления и через 5 минут после загрузки сервера
UNIT_DIR=/etc/systemd/system
cat > "$UNIT_DIR/tg-pin-check.service" <<EOF
[Unit]
Description=Home assistant: check pinned Telegram Bot API IP
After=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash $SCRIPT_DIR/pin_telegram_ip.sh --check
EOF
cat > "$UNIT_DIR/tg-pin-check.timer" <<EOF
[Unit]
Description=Home assistant: daily check of pinned Telegram IP

[Timer]
OnBootSec=5min
OnUnitActiveSec=1d

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now tg-pin-check.timer >/dev/null 2>&1 || true
echo "-- таймер проверки: $(systemctl is-active tg-pin-check.timer)"
echo "=== готово ==="
