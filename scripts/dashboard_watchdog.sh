#!/bin/zsh
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
export HOME="${HOME:-$(cd ~ && pwd)}"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"

cd "$REPO" || exit 1
mkdir -p data/logs

URL="http://127.0.0.1:8765/health"
PIDFILE="data/dashboard.pid"
LOG="data/logs/dashboard.log"

if /usr/bin/curl -fsS --max-time 3 "$URL" >/dev/null 2>&1; then
  exit 0
fi

if [ -f "$PIDFILE" ]; then
  PID=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "${PID:-}" ] && kill -0 "$PID" 2>/dev/null; then
    kill "$PID" 2>/dev/null || true
    sleep 1
  fi
  rm -f "$PIDFILE"
fi

nohup .venv/bin/python -m paperlab.cli dashboard --host 127.0.0.1 --port 8765 >> "$LOG" 2>&1 &
echo $! > "$PIDFILE"
