#!/usr/bin/env bash
# Диагностика .env для alert.sh. Ничего не меняет, кроме добавления MONITOR_* если их нет.
set -u
APP_DIR=/opt/home-assistant
ENVF=$APP_DIR/.env

echo "=== 1. файл и права ==="
ls -la "$ENVF"

echo; echo "=== 2. grep MONITOR (номера строк) ==="
grep -n "MONITOR" "$ENVF" || echo "(нет строк MONITOR)"

echo; echo "=== 3. хвост файла с невидимыми символами ==="
tail -6 "$ENVF" | cat -A

echo; echo "=== 4. добавляем MONITOR_* через отдельные echo, если их нет ==="
grep -q "^MONITOR_CHAT_ID=" "$ENVF" || echo "MONITOR_CHAT_ID=-1005698607774" >> "$ENVF"
grep -q "^MONITOR_TOPIC_ID=" "$ENVF" || echo "MONITOR_TOPIC_ID=139" >> "$ENVF"
grep -n "MONITOR" "$ENVF"

echo; echo "=== 5. где alert.sh берёт APP_DIR и что видит ==="
ls -la "$APP_DIR/deploy/alert.sh" 2>/dev/null || echo "(alert.sh нет в deploy/)"
python3 - "$ENVF" "TELEGRAM_BOT_TOKEN" <<'PY'
import sys
path, key = sys.argv[1], sys.argv[2]
found = None
for line in open(path, encoding="utf-8"):
    line = line.strip()
    if line.startswith(key + "="):
        found = len(line.split("=", 1)[1])
        break
print(f"{key}: {'len(value)=' + str(found) if found else 'NOT FOUND'}")
PY
python3 - "$ENVF" "MONITOR_CHAT_ID" <<'PY'
import sys
path, key = sys.argv[1], sys.argv[2]
found = None
for line in open(path, encoding="utf-8"):
    line = line.strip()
    if line.startswith(key + "="):
        found = line.split("=", 1)[1]
        break
print(f"{key}: {found if found else 'NOT FOUND'}")
PY

echo; echo "=== 6. пробный вызов alert.sh ==="
bash "$APP_DIR/deploy/alert.sh" "test monitoring: alert.sh works" && echo "alert.sh: OK (проверьте топик)" || echo "alert.sh: FAILED (код $?)"
