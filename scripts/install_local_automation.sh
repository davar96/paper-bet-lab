#!/bin/zsh
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"

mkdir -p data/logs
chmod +x scripts/local_cycle.sh scripts/local_model_refresh.sh scripts/dashboard_watchdog.sh

BACKUP="data/logs/crontab.backup.$(date +%Y%m%d%H%M%S).txt"
crontab -l > "$BACKUP" 2>/dev/null || true

TMP=$(mktemp)
grep -v 'paper-bet-lab/scripts' "$BACKUP" > "$TMP" 2>/dev/null || true

cat >> "$TMP" <<EOF

# Paper Bet Lab local autopilot
*/15 * * * * $REPO/scripts/local_cycle.sh >> $REPO/data/logs/cycle.log 2>&1
7 6 * * * $REPO/scripts/local_model_refresh.sh >> $REPO/data/logs/model.log 2>&1
*/5 * * * * $REPO/scripts/dashboard_watchdog.sh >> $REPO/data/logs/dashboard.log 2>&1
@reboot $REPO/scripts/dashboard_watchdog.sh >> $REPO/data/logs/dashboard.log 2>&1
EOF

crontab "$TMP"
rm -f "$TMP"

echo "Backup: $BACKUP"
echo "Installed Paper Bet Lab entries:"
crontab -l | grep -A5 "Paper Bet Lab" || true
