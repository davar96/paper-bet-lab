#!/bin/zsh
set -u

REPO="/Users/user/Dev/paper-bet-lab"
export HOME="/Users/user"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"
export GIT_SSH_COMMAND="/usr/bin/ssh -i $HOME/.ssh/paperbetlab_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3"

cd "$REPO" || exit 1
mkdir -p data/logs
LOG="data/logs/cycle.log"
source "$REPO/scripts/lib_common.sh"

if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 5242880 ]; then
  mv "$LOG" "$LOG.1"
fi

LOCK="data/.cycle.lock"
if [ -d "$LOCK" ]; then
  PID=$(cat "$LOCK/pid" 2>/dev/null || true)
  LOCK_AGE=$(( $(date +%s) - $(stat -f%m "$LOCK" 2>/dev/null || echo "$(date +%s)") ))
  if [ -n "${PID:-}" ] && kill -0 "$PID" 2>/dev/null; then
    if [ "$LOCK_AGE" -gt 1800 ]; then
      log "cycle lock stale (pid $PID, ${LOCK_AGE}s); killing and reclaiming"
      kill -9 "$PID" 2>/dev/null || true
      rm -rf "$LOCK"
    else
      log "skip: cycle already running (pid $PID, ${LOCK_AGE}s)"
      exit 0
    fi
  else
    rm -rf "$LOCK"
  fi
fi

mkdir -p "$LOCK"
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

if [ -d "data/.model.lock" ]; then
  MPID=$(cat "data/.model.lock/pid" 2>/dev/null || true)
  MAGE=$(( $(date +%s) - $(stat -f%m "data/.model.lock" 2>/dev/null || echo "$(date +%s)") ))
  if [ -n "${MPID:-}" ] && kill -0 "$MPID" 2>/dev/null && [ "$MAGE" -lt 3600 ]; then
    log "skip: model refresh running (pid $MPID, ${MAGE}s)"
    exit 0
  fi
  log "removing stale model lock (pid ${MPID:-unknown}, ${MAGE}s)"
  rm -rf "data/.model.lock"
fi

# Local work first. It must never depend on GitHub being reachable.
log "cycle start"
.venv/bin/python -m paperlab.cli cycle >> "$LOG" 2>&1
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  log "cycle failed: exit $STATUS"
  exit "$STATUS"
fi

# Self-healing close recovery; the daily job is not the only path any more.
.venv/bin/python -m paperlab.cli backfill-closing --days 3 >> "$LOG" 2>&1 || \
  log "closing backfill failed; continuing"

# Git last, best-effort, serialized against the model refresh.
if git_lock_acquire; then
  trap 'rm -rf "$LOCK" "$GIT_LOCK"' EXIT
  git_sync || log "warning: could not sync with origin"
  git add data/paper.db data/model reports >> "$LOG" 2>&1
  if git diff --cached --quiet; then
    log "no ledger changes to commit"
  else
    git commit -m "chore: local paper cycle [skip ci]" >> "$LOG" 2>&1
  fi
  git_push || log "warning: push failed; will retry next run"
  git_lock_release
  trap 'rm -rf "$LOCK"' EXIT
else
  log "git lock busy; deferring commit to the next run"
fi

log "cycle complete"
