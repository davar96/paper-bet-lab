#!/bin/zsh
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
export HOME="${HOME:-$(cd ~ && pwd)}"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"
export GIT_SSH_COMMAND="/usr/bin/ssh -i $HOME/.ssh/paperbetlab_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3"

cd "$REPO" || exit 1
mkdir -p data/logs
LOG="data/logs/model.log"
source "$REPO/scripts/lib_common.sh"

if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 5242880 ]; then
  mv "$LOG" "$LOG.1"
fi

LOCK="data/.model.lock"
if [ -d "$LOCK" ]; then
  PID=$(cat "$LOCK/pid" 2>/dev/null || true)
  LOCK_AGE=$(( $(date +%s) - $(stat -f%m "$LOCK" 2>/dev/null || echo "$(date +%s)") ))
  if [ -n "${PID:-}" ] && kill -0 "$PID" 2>/dev/null; then
    if [ "$LOCK_AGE" -gt 3600 ]; then
      log "model lock stale (pid $PID, ${LOCK_AGE}s); killing and reclaiming"
      kill -9 "$PID" 2>/dev/null || true
      rm -rf "$LOCK"
    else
      log "skip: model refresh already running (pid $PID, ${LOCK_AGE}s)"
      exit 0
    fi
  else
    rm -rf "$LOCK"
  fi
fi

mkdir -p "$LOCK"
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

if [ -d "data/.cycle.lock" ]; then
  log "waiting for cycle lock"
  for _ in $(seq 1 24); do
    [ ! -d "data/.cycle.lock" ] && break
    sleep 5
  done
  if [ -d "data/.cycle.lock" ]; then
    CPID=$(cat "data/.cycle.lock/pid" 2>/dev/null || true)
    CAGE=$(( $(date +%s) - $(stat -f%m "data/.cycle.lock" 2>/dev/null || echo "$(date +%s)") ))
    if [ "$CAGE" -gt 1800 ]; then
      log "cycle lock stale (pid ${CPID:-?}, ${CAGE}s); killing and reclaiming"
      [ -n "${CPID:-}" ] && kill -9 "$CPID" 2>/dev/null || true
      rm -rf "data/.cycle.lock"
    else
      log "skip: cycle lock still held (pid ${CPID:-?}, ${CAGE}s)"
      exit 0
    fi
  fi
fi

# Local work first. It must never depend on GitHub being reachable.
log "model refresh start (all sports, frozen calibration)"
.venv/bin/python -m paperlab.cli refresh-models >> "$LOG" 2>&1
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  log "model refresh failed: exit $STATUS"
else
  .venv/bin/python -m paperlab.cli backfill-closing --days 3 >> "$LOG" 2>&1 || \
    log "closing backfill failed; continuing"
fi

# Git last, best-effort, serialized against the cycle.
if git_lock_acquire; then
  trap 'rm -rf "$LOCK" "$GIT_LOCK"' EXIT
  git_sync || log "warning: could not sync with origin"
  git add data/model >> "$LOG" 2>&1
  if git diff --cached --quiet; then
    log "no model changes to commit"
  else
    git commit -m "chore: refresh Elo state [skip ci]" >> "$LOG" 2>&1
  fi
  git_push || log "warning: push failed; will retry next run"
  git_lock_release
  trap 'rm -rf "$LOCK"' EXIT
else
  log "git lock busy; deferring commit to the next run"
fi

if [ "$STATUS" -ne 0 ]; then
  log "model refresh finished with errors (exit $STATUS)"
  exit "$STATUS"
fi
log "model refresh complete"
