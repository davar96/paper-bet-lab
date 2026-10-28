#!/bin/zsh
# Independent of the cycle: fires even when the cycle itself is stuck.
set -u

REPO="/Users/user/Dev/paper-bet-lab"
export HOME="/Users/user"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"

cd "$REPO" || exit 1
mkdir -p data/logs

LOG="data/logs/alert.log"
{
  echo "$(date -u +%FT%TZ) alert check"
  .venv/bin/python -m paperlab.cli alert-check --notify
} >> "$LOG" 2>&1
