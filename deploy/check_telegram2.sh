#!/usr/bin/env bash
# Проверка 2: работает ли Bot API на IP, которые фильтр reg.ru пропускает.
# Если да — обход закреплением IP в /etc/hosts. Ничего не меняет.
set -u
echo "=== текущий A-запись ==="; getent ahostsv4 api.telegram.org | awk '{print $1}' | sort -u | tr '\n' ' '; echo

CANDIDATES="149.154.167.220 149.154.167.197 149.154.175.53 149.154.175.100 149.154.166.110 149.154.167.99"

echo; echo "=== TLS к кандидатам с SNI api.telegram.org (сертификат = признак настоящего Bot API) ==="
for ip in $CANDIDATES; do
  printf "%-16s " "$ip"
  out="$(timeout 10 openssl s_client -connect "$ip:443" -servername api.telegram.org -brief </dev/null 2>&1 | grep -E 'Protocol version|CONNECTION ESTABLISHED|Verification|error|timed out|refused' | head -2 | tr '\n' ' ')"
  echo "${out:-нет ответа}"
done

echo; echo "=== HTTPS getMe-подобный запрос с закреплённым IP (--resolve) ==="
for ip in $CANDIDATES; do
  printf "%-16s " "$ip"
  curl -sS -m 10 --resolve "api.telegram.org:443:$ip" -o /dev/null -w 'HTTP %{http_code} connect=%{time_connect}s tls=%{time_appconnect}s' https://api.telegram.org/ 2>&1 | tail -c 90; echo
done

echo; echo "=== сертификат на 149.154.167.220 ==="
timeout 10 openssl s_client -connect 149.154.167.220:443 -servername api.telegram.org </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -dates 2>/dev/null || echo "(нет)"

echo; echo "=== конец ==="
