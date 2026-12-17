#!/bin/zsh
# Independent of the cycle: fires even when the cycle itself is stuck.
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
export HOME="${HOME:-$(cd ~ && pwd)}"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"

cd "$REPO" || exit 1
mkdir -p data/logs

LOG="data/logs/alert.log"
{
  echo "$(date -u +%FT%TZ) alert check"
  .venv/bin/python -m paperlab.cli alert-check --notify
} >> "$LOG" 2>&1
