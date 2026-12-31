#!/usr/bin/env bash
# Обход фильтра reg.ru: закрепить в /etc/hosts IP Bot API, который фильтр пропускает.
# Перебираем известные адреса api.telegram.org, выбираем первый с рабочим TLS+HTTPS.
# Запуск:  bash pin_telegram_ip.sh     (идемпотентно; повторите, если закреплённый IP перестанет отвечать)
set -u
HOSTNAME_TG=api.telegram.org
CANDIDATES="149.154.167.220 149.154.167.197 149.154.175.53 149.154.175.100 149.154.166.110"
MARK="# home-assistant: pin Bot API (фильтр хостера)"

echo "=== перебор IP для $HOSTNAME_TG ==="
pick=""
for ip in $CANDIDATES; do
  code="$(curl -sS -m 10 --resolve "$HOSTNAME_TG:443:$ip" -o /dev/null -w '%{http_code}' "https://$HOSTNAME_TG/" 2>/dev/null || true)"
  printf "%-16s HTTP %s\n" "$ip" "${code:-000}"
  if [ -z "$pick" ] && [ "$code" != "000" ] && [ -n "$code" ]; then pick="$ip"; fi
done

if [ -z "$pick" ]; then
  echo "!! Ни один IP не отвечает — закреплять нечего. Варианты: тикет в reg.ru (хоп 9, 195.22.214.135 режет диапазоны Telegram), прокси, другая площадка."
  exit 1
fi
echo "=== выбран $pick ==="

cp /etc/hosts "/etc/hosts.bak.$(date +%Y%m%d-%H%M%S)"
sed -i "\#$MARK#d; s#^[0-9.]*[[:space:]]\+$HOSTNAME_TG\([[:space:]]\|\$\)#" /etc/hosts   # снять прежнее закрепление
printf '%-16s %s %s\n' "$pick" "$HOSTNAME_TG" "$MARK" >> /etc/hosts
echo "-- /etc/hosts:"; grep -n "$HOSTNAME_TG" /etc/hosts

echo "-- проверка через системный резолвер:"
getent ahostsv4 "$HOSTNAME_TG" | awk '{print $1}' | sort -u | tr '\n' ' '; echo
curl -sS -m 10 -o /dev/null -w 'HTTP %{http_code} connect=%{time_connect}s\n' "https://$HOSTNAME_TG/"

if systemctl is-enabled tg-assistant >/dev/null 2>&1; then
  echo "-- перезапуск tg-assistant"; systemctl restart tg-assistant; sleep 8
  systemctl is-active tg-assistant; journalctl -u tg-assistant -n 8 --no-pager
fi
echo "=== готово ==="
