#!/bin/zsh
# Shared helpers for the paper-bet-lab automation scripts.
# Sourced by local_cycle.sh and local_model_refresh.sh.
# Callers must set REPO and LOG and cd into REPO before sourcing.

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

# Serialize all git work in this repo. The cycle and model jobs both rebase
# the same working tree; overlapping rebases caused "Cannot rebase onto
# multiple branches" and left the model refresh dead for ~38 hours.
GIT_LOCK="data/.git.lock"
git_lock_acquire() {
  local waited=0
  while [ -d "$GIT_LOCK" ]; do
    local age=$(( $(date +%s) - $(stat -f%m "$GIT_LOCK" 2>/dev/null || echo "$(date +%s)") ))
    if [ "$age" -gt 300 ]; then
      log "git lock stale (${age}s); reclaiming"
      rm -rf "$GIT_LOCK"
      break
    fi
    if [ "$waited" -ge 120 ]; then
      log "git lock busy (${age}s); skipping git this run"
      return 1
    fi
    sleep 5
    waited=$(( waited + 5 ))
  done
  mkdir -p "$GIT_LOCK"
  echo $$ > "$GIT_LOCK/pid"
  return 0
}

git_lock_release() {
  rm -rf "$GIT_LOCK"
}

# Explicit fetch + rebase. Avoids `git pull`'s multi-branch rebase path and
# never leaves a half-finished rebase behind.
git_sync() {
  if ! run_timeout 120 git fetch origin main >> "$LOG" 2>&1; then
    log "git fetch failed"
    return 1
  fi
  if ! run_timeout 120 git rebase --autostash origin/main >> "$LOG" 2>&1; then
    run_timeout 60 git rebase --abort >> "$LOG" 2>&1 || true
    log "git rebase failed; aborted"
    return 1
  fi
  return 0
}

git_push() {
  local attempt
  for attempt in 1 2 3; do
    if run_timeout 120 git push origin main >> "$LOG" 2>&1; then
      return 0
    fi
    log "git push attempt $attempt failed; re-syncing"
    git_sync || true
    sleep $(( attempt * 5 ))
  done
  return 1
}
