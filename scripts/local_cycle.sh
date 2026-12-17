#!/bin/zsh
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
export HOME="${HOME:-$(cd ~ && pwd)}"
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

# A retired sleeve must never hold an open bet; the stake comes back.
.venv/bin/python -m paperlab.cli void-retired >> "$LOG" 2>&1 || \
  log "void-retired failed; continuing"

# Free capture, twice an hour: the Kambi list view is the same source
# `unibet-scan` already reads, so these Unibet-only snapshots cost no Odds API
# credits. The window is bounded because a fixture weeks out has no closing line
# worth tracking and an in-play price must never be stored as one; 6 hours is
# wide enough to cover a fixture that enters the window between two cycles.
PRICE_STAMP="data/.unibet_prices.stamp"
if [ ! -f "$PRICE_STAMP" ] || \
   [ "$(( $(date +%s) - $(stat -f%m "$PRICE_STAMP" 2>/dev/null || echo 0) ))" -gt 1800 ]; then
  if .venv/bin/python -m paperlab.cli unibet-prices --max-hours 6 >> "$LOG" 2>&1; then
    touch "$PRICE_STAMP"
  else
    log "unibet-prices failed; continuing"
  fi
fi

# Value-bet capture: twelve competitions, once a day. Breadth beats frequency here
# because a selection already flagged is deduplicated, so a second scan mostly
# re-finds the same bets; one scan per competition per day fits the 500-credit
# allowance, and The Odds API charges nothing for a competition with no fixture
# today.
.venv/bin/python -m paperlab.cli valuebet-scan --sport football --min-hours 24 >> "$LOG" 2>&1 || \
  log "valuebet scan failed; continuing"

# Totals trial retired: it produced 2 candidates and 0 value bets in two runs,
# and it shared the 12-hour guard with the main scan, so the two passes silenced
# each other. Its credit goes to the midweek competitions instead.
# .venv/bin/python -m paperlab.cli valuebet-scan --sport football --min-hours 12 \
#   --sport-keys soccer_belgium_first_div --markets totals >> "$LOG" 2>&1 || \
#   log "valuebet totals scan failed; continuing"

# Weekly and free: the Kambi list view covers every competition Unibet prices, so
# `unibet-scan` builds the per-competition margin evidence without Odds API spend.
SCAN_STAMP="data/.unibet_scan.stamp"
if [ ! -f "$SCAN_STAMP" ] || \
   [ "$(( $(date +%s) - $(stat -f%m "$SCAN_STAMP" 2>/dev/null || echo 0) ))" -gt 604800 ]; then
  if .venv/bin/python -m paperlab.cli unibet-scan --sport football >> "$LOG" 2>&1; then
    touch "$SCAN_STAMP"
  else
    log "unibet-scan failed; retrying next cycle"
  fi
fi

# Weekly, free: bounds the quote table, which grows ~8,500 rows a day and would
# otherwise reach a gigabyte before the gate closes.
PRUNE_STAMP="data/.valuebet_prune.stamp"
if [ ! -f "$PRUNE_STAMP" ] || \
   [ "$(( $(date +%s) - $(stat -f%m "$PRUNE_STAMP" 2>/dev/null || echo 0) ))" -gt 604800 ]; then
  .venv/bin/python -m paperlab.cli valuebet-prune --days 30 >> "$LOG" 2>&1 && touch "$PRUNE_STAMP"
fi

# Closing capture: only competitions holding a value bet in the closing window.
.venv/bin/python -m paperlab.cli valuebet-close >> "$LOG" 2>&1 || \
  log "valuebet close failed; continuing"

# Settlement costs two credits per competition, and /scores returns three days
# at once. 48 hours keeps the sweep well inside that window; at 72 the next run
# has to catch fixtures that are about to fall out of it.
.venv/bin/python -m paperlab.cli valuebet-settle --min-hours 48 >> "$LOG" 2>&1 || \
  log "valuebet settle failed; continuing"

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
