#!/usr/bin/env bash
# Раунд 2: перебор под-путей под живыми шлюзами /api/coding/* и /biz/*.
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
probe() {
  local out code body
  out="$(curl -sS -m 10 -w '\n%{http_code}' -H "Authorization: Bearer $KEY" -H 'Accept: application/json' "$1" 2>&1)"
  code="${out##*$'\n'}"; body="${out%$'\n'*}"
  # интересное: не стандартные 404-заглушки
  printf "%-52s %s %s\n" "$1" "$code" "$(printf '%s' "$body" | head -c 160 | tr '\n' ' ')"
}
for u in \
  https://api.z.ai/api/coding/paas/usage \
  https://api.z.ai/api/coding/monitor/usage \
  https://api.z.ai/api/coding/monitor/usage/query \
  https://api.z.ai/api/coding/plan/usage \
  https://api.z.ai/api/coding/quota \
  https://api.z.ai/api/coding/session/usage \
  https://api.z.ai/api/biz/monitor/usage/query \
  https://api.z.ai/api/biz/usage/query \
  https://api.z.ai/api/biz/user/usage \
  https://api.z.ai/api/biz/user/quota \
  https://api.z.ai/api/biz/quota \
  https://api.z.ai/api/biz/plan/usage \
  https://api.z.ai/api/biz/token/usage \
  https://api.z.ai/api/biz/usage/tokens ; do probe "$u"; done
