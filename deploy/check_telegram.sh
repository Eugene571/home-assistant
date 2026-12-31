#!/usr/bin/env bash
# Диагностика: почему с VPS недоступен Telegram. Разделяет гипотезы: DNS, маршрут,
# локальный файрвол, блокировка по IP/портам у провайдера. Ничего не меняет на сервере.
# Запуск:  bash check_telegram.sh
set -u
TG_IPS="149.154.167.220 149.154.167.99 91.108.56.130 91.108.8.1"
CTRL_IPS="1.1.1.1 151.101.0.223"   # cloudflare, pypi (fastly)

tcp() { # ip port -> open/закрыто + время
  local s e; s=$(date +%s%N)
  if timeout 5 bash -c "</dev/tcp/$1/$2" 2>/dev/null; then e=$(date +%s%N); echo "open ($(( (e-s)/1000000 )) мс)"; else echo "TIMEOUT/CLOSED"; fi
}

echo "=== 1. DNS ==="
echo "-- системный резолвер:"; getent ahostsv4 api.telegram.org | awk '{print $1}' | sort -u | tr '\n' ' '; echo
if command -v dig >/dev/null; then
  echo "-- dig @1.1.1.1:"; dig +short @1.1.1.1 api.telegram.org A | tr '\n' ' '; echo
  echo "-- dig @8.8.8.8:"; dig +short @8.8.8.8 api.telegram.org A | tr '\n' ' '; echo
else
  echo "(dig нет — только системный резолвер)"
fi
echo "-- resolv.conf:"; grep -v '^#' /etc/resolv.conf | tr '\n' ' '; echo

echo; echo "=== 2. Маршрут и локальный файрвол ==="
for ip in 149.154.167.220 1.1.1.1; do echo "-- route $ip:"; ip route get "$ip" | head -1; done
echo "-- iptables OUTPUT:"; iptables -S OUTPUT 2>/dev/null | head -8 || echo "(iptables нет)"
echo "-- nft (первые строки):"; nft list ruleset 2>/dev/null | head -15 || echo "(nft нет)"
echo "-- ufw:"; ufw status 2>/dev/null | head -3 || echo "(ufw нет)"

echo; echo "=== 3. TCP до Telegram (по IP, минуя DNS) ==="
for ip in $TG_IPS; do for p in 443 80 88; do printf "%-16s:%-3s %s\n" "$ip" "$p" "$(tcp "$ip" "$p")"; done; done
echo "-- контроль (должно быть open):"
for ip in $CTRL_IPS; do printf "%-16s:%-3s %s\n" "$ip" "443" "$(tcp "$ip" "443")"; done

echo; echo "=== 4. HTTPS (реальные запросы) ==="
for u in https://api.telegram.org/ https://t.me/ https://web.telegram.org/ https://core.telegram.org/ https://telegram.org/ https://1.1.1.1/ https://pypi.org/simple/ https://api.z.ai/; do
  printf "%-30s %s\n" "$u" "$(curl -4 -sS -m 8 -o /dev/null -w '%{http_code} ip=%{remote_ip} connect=%{time_connect}s' "$u" 2>&1 | tail -c 70)"
done

echo; echo "=== 5. Трассировка к 149.154.167.220 (где умирают пакеты) ==="
if command -v tracepath >/dev/null; then tracepath -n -m 10 149.154.167.220 2>&1 | head -14; else echo "(tracepath нет)"; fi
echo "-- для сравнения к 1.1.1.1:"; tracepath -n -m 6 1.1.1.1 2>&1 | head -8

echo; echo "=== 6. ICMP/MTU ==="
ping -c 2 -W 2 149.154.167.220 2>&1 | tail -2
ping -c 2 -W 2 1.1.1.1 2>&1 | tail -1

echo; echo "=== 7. Состояние сервисов ==="
echo "tg-assistant: $(systemctl is-active tg-assistant 2>/dev/null)"
echo "warp-svc: $(systemctl is-active warp-svc 2>/dev/null)"
warp-cli --accept-tos status 2>&1 | head -2
echo "=== конец ==="
