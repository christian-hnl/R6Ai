#!/bin/sh
# Holt den neuesten Stand von main. Startet die Dienste nur neu, wenn sich etwas geändert hat.
set -eu
APP=/opt/r6ai/app
old=$(git -C "$APP" rev-parse HEAD)
git -C "$APP" fetch -q origin main
git -C "$APP" reset -q --hard origin/main
new=$(git -C "$APP" rev-parse HEAD)
[ "$old" = "$new" ] && { echo "R6Ai: unverändert ($new)"; exit 0; }
/opt/r6ai/venv/bin/pip install -q -r "$APP/requirements.txt"
# Unit-Dateien können sich mit dem Code ändern
for u in r6ai.slice r6ai-dashboard.service r6ai-league.service r6ai-update.service r6ai-update.timer; do
    install -m 644 "$APP/deploy/$u" /etc/systemd/system/$u
done
systemctl daemon-reload
systemctl try-restart r6ai-dashboard.service r6ai-league.service
echo "R6Ai: $old -> $new, Dienste neu gestartet"
