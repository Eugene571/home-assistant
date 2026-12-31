#!/usr/bin/env bash
# Поиск usage-эндпоинта z.ai: перебираем кандидаты, печатаем статус и первые байты ответа.
# Ключ берётся из .env, не печатается. Ничего не меняет.
set -u
KEY="$(python3 - /opt/home-assistant/.env <<'PY'
import sys
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if line.startswith("ZAI_API_KEY="):
        print(line.split("=", 1)[1])
        break
PY
)"
if [ -z "$KEY" ]; then echo "ZAI_API_KEY не найден в .env"; exit 1; fi

probe() { # url
  local out code
  out="$(curl -sS -m 12 -w '\n%{http_code}' -H "Authorization: Bearer $KEY" -H 'Accept: application/json' "$1" 2>&1)"
  code="${out##*$'\n'}"
  body="${out%$'\n'*}"
  printf "%-58s %s %s\n" "$1" "$code" "$(printf '%s' "$body" | head -c 220 | tr '\n' ' ')"
}
probe_post() { # url json
  local out code
  out="$(curl -sS -m 12 -w '\n%{http_code}' -X POST -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d "$2" "$1" 2>&1)"
  code="${out##*$'\n'}"
  body="${out%$'\n'*}"
  printf "%-58s %s %s\n" "$1 (POST)" "$code" "$(printf '%s' "$body" | head -c 220 | tr '\n' ' ')"
}

echo "=== GET-кандидаты ==="
for u in \
  https://api.z.ai/api/monitor/usage/query \
  https://api.z.ai/api/monitor/usage \
  https://api.z.ai/api/usage \
  https://api.z.ai/api/coding/usage \
  https://api.z.ai/api/coding/pay-as-you-go/usage \
  https://api.z.ai/api/biz/usage \
  https://api.z.ai/api/paas/v4/usage \
  https://api.z.ai/v1/usage ; do probe "$u"; done

echo; echo "=== POST-кандидаты ==="
probe_post https://api.z.ai/api/monitor/usage/query '{"date":"today"}'
probe_post https://api.z.ai/api/monitor/usage '{"type":"token"}'
