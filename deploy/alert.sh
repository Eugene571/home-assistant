#!/usr/bin/env bash
# Отправить уведомление в топик мониторинга:  bash alert.sh "текст (HTML разрешён)"
# Токен и адреса берутся из .env приложения (TELEGRAM_BOT_TOKEN, MONITOR_CHAT_ID, MONITOR_TOPIC_ID).
set -u
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"

read_var() {  # read_var NAME -> значение из .env (без кавычек)
  python3 - "$APP_DIR/.env" "$1" <<'PY'
import sys
path, key = sys.argv[1], sys.argv[2]
try:
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith(key + "="):
            v = line.split("=", 1)[1].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            print(v)
            break
except OSError:
    pass
PY
}

TOKEN="$(read_var TELEGRAM_BOT_TOKEN)"
CHAT="$(read_var MONITOR_CHAT_ID)"
TOPIC="$(read_var MONITOR_TOPIC_ID)"
if [ -z "$TOKEN" ] || [ -z "$CHAT" ]; then
  echo "alert.sh: в $APP_DIR/.env нет TELEGRAM_BOT_TOKEN или MONITOR_CHAT_ID" >&2
  exit 1
fi
TEXT="${1:-(пустое уведомление)}"
PAYLOAD="$(python3 - "$CHAT" "$TOPIC" "$TEXT" <<'PY'
import json, sys
chat, topic, text = sys.argv[1], sys.argv[2], sys.argv[3]
p = {"chat_id": int(chat), "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
if topic and topic != "0":
    p["message_thread_id"] = int(topic)
print(json.dumps(p, ensure_ascii=False))
PY
)"
code="$(curl -sS -m 15 -o /dev/null -w '%{http_code}' -X POST "https://api.telegram.org/bot${TOKEN}/sendMessage" \
        -H 'Content-Type: application/json' --data-binary "$PAYLOAD" 2>/dev/null || echo 000)"
[ "$code" = "200" ] || { echo "alert.sh: Telegram ответил $code" >&2; exit 1; }
