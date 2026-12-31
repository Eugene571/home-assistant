#!/usr/bin/env bash
# Переключить модель агента на glm-5.3-flash / reasoning low и перезапустить бота.
set -u
ENVF=/opt/home-assistant/.env

cp "$ENVF" "$ENVF.bak.$(date +%Y%m%d-%H%M%S)"
sed -i 's/^ZAI_MODEL=.*/ZAI_MODEL=glm-5.3-flash/; s/^REASONING_EFFORT=.*/REASONING_EFFORT=low/' "$ENVF"
echo "=== .env ==="; grep -E '^(ZAI_MODEL|REASONING)' "$ENVF"

systemctl restart tg-assistant; sleep 8
systemctl is-active tg-assistant
journalctl -u tg-assistant -n 4 --no-pager
