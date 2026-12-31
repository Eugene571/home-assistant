#!/usr/bin/env bash
# Вызывается systemd (OnFailure=tg-assistant-alert.service), когда tg-assistant вошёл в состояние failed:
# бот падал и не смог перезапуститься (restart limit). Алерт с хвостом журнала.
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
tail="$(journalctl -u tg-assistant -n 20 --no-pager 2>/dev/null | tail -c 1200 | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')"
bash "$DIR/alert.sh" "⛔ <b>Добби упал и не перезапустился</b> (systemd: failed).
<pre>${tail}</pre>
Логи: journalctl -u tg-assistant -n 50"
