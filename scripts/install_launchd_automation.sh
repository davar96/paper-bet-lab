#!/bin/zsh
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
UID_NUM="$(id -u)"
cd "$REPO"

mkdir -p "$AGENTS" data/logs
chmod +x scripts/local_cycle.sh scripts/local_model_refresh.sh scripts/dashboard_watchdog.sh scripts/health_alert.sh scripts/lib_common.sh

# Legacy cron cleanup. `crontab <file>` can hang in some sandboxes, so only
# attempt it when paper entries actually exist, and bound the wait.
if crontab -l 2>/dev/null | grep -q '/paper-bet-lab/scripts/'; then
  BACKUP="data/logs/crontab.backup.$(date +%Y%m%d%H%M%S).txt"
  crontab -l > "$BACKUP" 2>/dev/null || true
  TMP=$(mktemp)
  grep -v '/paper-bet-lab/scripts/' "$BACKUP" > "$TMP" 2>/dev/null || true
  ( crontab "$TMP" 2>/dev/null ) &
  CRON_PID=$!
  ( sleep 10; kill -9 "$CRON_PID" 2>/dev/null ) &
  GUARD=$!
  wait "$CRON_PID" 2>/dev/null || echo "warning: crontab update did not complete; launchd is unaffected"
  kill "$GUARD" 2>/dev/null || true
  rm -f "$TMP"
  echo "Backup: $BACKUP"
else
  echo "crontab: no paper-bet-lab entries to remove"
fi

write_plist() {
  local label="$1"
  local plist="$AGENTS/$label.plist"
  shift
  cat > "$plist"
}

write_plist "com.paperbetlab.cycle" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.paperbetlab.cycle</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>-lc</string><string>$REPO/scripts/local_cycle.sh</string></array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>StartInterval</key><integer>900</integer>
  <key>RunAtLoad</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$REPO/data/logs/launchd-cycle.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/logs/launchd-cycle.log</string>
</dict></plist>
EOF

write_plist "com.paperbetlab.model" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.paperbetlab.model</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>-lc</string><string>$REPO/scripts/local_model_refresh.sh</string></array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>7</integer></dict>
  <key>ThrottleInterval</key><integer>60</integer>
  <key>StandardOutPath</key><string>$REPO/data/logs/launchd-model.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/logs/launchd-model.log</string>
</dict></plist>
EOF

write_plist "com.paperbetlab.dashboard" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.paperbetlab.dashboard</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>-lc</string><string>$REPO/scripts/dashboard_watchdog.sh</string></array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>StartInterval</key><integer>300</integer>
  <key>RunAtLoad</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$REPO/data/logs/launchd-dashboard.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/logs/launchd-dashboard.log</string>
</dict></plist>
EOF

write_plist "com.paperbetlab.alert" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.paperbetlab.alert</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>-lc</string><string>$REPO/scripts/health_alert.sh</string></array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>StartInterval</key><integer>900</integer>
  <key>RunAtLoad</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$REPO/data/logs/launchd-alert.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/logs/launchd-alert.log</string>
</dict></plist>
EOF

for label in com.paperbetlab.cycle com.paperbetlab.model com.paperbetlab.dashboard com.paperbetlab.alert; do
  launchctl bootout "gui/$UID_NUM/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$UID_NUM" "$AGENTS/$label.plist"
  launchctl enable "gui/$UID_NUM/$label" 2>/dev/null || true
done

echo "Installed launchd agents:"
launchctl list | grep paperbetlab || true
