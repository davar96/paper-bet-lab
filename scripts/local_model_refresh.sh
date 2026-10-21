#!/bin/zsh
set -u

REPO="/Users/user/Dev/paper-bet-lab"
export HOME="/Users/user"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"
export GIT_SSH_COMMAND="/usr/bin/ssh -i $HOME/.ssh/paperbetlab_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"

cd "$REPO" || exit 1
mkdir -p data/logs
LOG="data/logs/model.log"

if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 5242880 ]; then
  mv "$LOG" "$LOG.1"
fi

log() {
  printf '%s %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*" >> "$LOG"
}

LOCK="data/.model.lock"
if [ -d "$LOCK" ]; then
  PID=$(cat "$LOCK/pid" 2>/dev/null || true)
  if [ -n "${PID:-}" ] && kill -0 "$PID" 2>/dev/null; then
    log "skip: model refresh already running (pid $PID)"
    exit 0
  fi
  rm -rf "$LOCK"
fi

mkdir -p "$LOCK"
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

log "model refresh start"
if ! git pull --rebase --autostash >> "$LOG" 2>&1; then
  log "model refresh failed: git pull"
  exit 1
fi

.venv/bin/python -m paperlab.cli build-model --freeze-calibration >> "$LOG" 2>&1
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  log "model refresh failed: exit $STATUS"
  exit "$STATUS"
fi

git add data/model >> "$LOG" 2>&1
if git diff --cached --quiet; then
  log "model refresh complete: no changes"
  exit 0
fi

git commit -m "chore: refresh Elo state [skip ci]" >> "$LOG" 2>&1
if ! git pull --rebase >> "$LOG" 2>&1; then
  log "model refresh failed: rebase before push"
  exit 1
fi
if ! git push >> "$LOG" 2>&1; then
  log "push failed; retrying after pull"
  git pull --rebase >> "$LOG" 2>&1
  if ! git push >> "$LOG" 2>&1; then
    log "model refresh failed: git push"
    exit 1
  fi
fi

log "model refresh complete"
