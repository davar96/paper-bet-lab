#!/bin/zsh
set -u

REPO="/Users/user/Dev/paper-bet-lab"
export HOME="/Users/user"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"
export GIT_SSH_COMMAND="/usr/bin/ssh -i $HOME/.ssh/paperbetlab_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3"

cd "$REPO" || exit 1
mkdir -p data/logs
LOG="data/logs/model.log"

if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 5242880 ]; then
  mv "$LOG" "$LOG.1"
fi

log() {
  printf '%s %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*" >> "$LOG"
}

# Portable timeout (macOS has no coreutils `timeout`).
run_timeout() {
  local secs="$1"; shift
  "$@" &
  local cmd_pid=$!
  ( sleep "$secs"; kill -TERM "$cmd_pid" 2>/dev/null; sleep 3; kill -KILL "$cmd_pid" 2>/dev/null ) &
  local watch_pid=$!
  wait "$cmd_pid"
  local rc=$?
  kill "$watch_pid" 2>/dev/null
  wait "$watch_pid" 2>/dev/null
  return "$rc"
}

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

log "model refresh start (all sports, frozen calibration)"
if ! run_timeout 120 git pull --rebase --autostash >> "$LOG" 2>&1; then
  log "model refresh failed: git pull"
  exit 1
fi

.venv/bin/python -m paperlab.cli refresh-models >> "$LOG" 2>&1
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  log "model refresh failed: exit $STATUS"
  exit "$STATUS"
fi

.venv/bin/python -m paperlab.cli backfill-closing --days 3 >> "$LOG" 2>&1 ||   log "closing backfill failed; continuing"

git add data/model >> "$LOG" 2>&1
if git diff --cached --quiet; then
  log "model refresh complete: no changes"
  if run_timeout 120 git pull --rebase --autostash >> "$LOG" 2>&1 && run_timeout 120 git push >> "$LOG" 2>&1; then
    log "pushed pending model commits"
  fi
  exit 0
fi

git commit -m "chore: refresh Elo state [skip ci]" >> "$LOG" 2>&1
if ! run_timeout 120 git pull --rebase --autostash >> "$LOG" 2>&1; then
  log "model refresh failed: rebase before push"
  exit 1
fi
if ! run_timeout 120 git push >> "$LOG" 2>&1; then
  log "push failed; retrying after pull"
  run_timeout 120 git pull --rebase --autostash >> "$LOG" 2>&1
  if ! run_timeout 120 git push >> "$LOG" 2>&1; then
    log "model refresh failed: git push"
    exit 1
  fi
fi

log "model refresh complete"
