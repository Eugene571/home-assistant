#!/usr/bin/env bash
# Чистит мусорную строку nMONITOR... (литеральные \n от прошлой попытки) и записывает MONITOR_* корректно.
set -u
ENVF=/opt/home-assistant/.env

cp "$ENVF" "$ENVF.bak.$(date +%Y%m%d-%H%M%S)"
sed -i '/^nMONITOR_CHAT_ID=/d; /MONITOR_CHAT_ID=-1005698607774nMONITOR_TOPIC_ID=/d' "$ENVF"   # мусор с литеральными n
grep -q "^MONITOR_CHAT_ID=" "$ENVF" || echo "MONITOR_CHAT_ID=-1005698607774" >> "$ENVF"
grep -q "^MONITOR_TOPIC_ID=" "$ENVF" || echo "MONITOR_TOPIC_ID=139" >> "$ENVF"
echo "=== MONITOR строки теперь ==="
grep -n "^MONITOR" "$ENVF"
chown assistant:assistant "$ENVF"

echo "=== парсер ==="
python3 - "$ENVF" <<'PY'
import sys
path = sys.argv[1]
for key in ("TELEGRAM_BOT_TOKEN", "MONITOR_CHAT_ID", "MONITOR_TOPIC_ID"):
    val = next((line.split("=", 1)[1] for line in open(path, encoding="utf-8") if line.strip().startswith(key + "=")), None)
    print(f"{key}: {'OK' if val else 'NOT FOUND'}")
PY

systemctl restart tg-assistant; sleep 7; systemctl is-active tg-assistant
bash /opt/home-assistant/deploy/alert.sh "test monitoring: alert.sh works" && echo "ALERT OK — проверьте топик monitoring"
