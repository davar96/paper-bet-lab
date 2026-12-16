from __future__ import annotations

from datetime import datetime, timedelta, timezone

# Fallback only: used when the market carries no close_time. Kalshi's
# `close_time` is the moment trading stops, which for a settled single-event
# market is the final whistle, so event start is approximated as the anchor
# minus duration. Durations are deliberately generous: estimating the start too
# early is safe (we simply stop scanning and measuring sooner), while estimating
# it too late risks treating an in-play price as a closing line.
DEFAULT_DURATIONS_HOURS = {
    "tennis": 3.0,
    "nba": 2.9,
    "soccer": 2.6,
    "ufc": 1.0,
}


def durations_for(overrides: dict[str, float] | None) -> dict[str, float]:
    values = dict(DEFAULT_DURATIONS_HOURS)
    if overrides:
        values.update({str(key): float(value) for key, value in overrides.items()})
    return values


def resolve_event_start(
    occurrence: datetime | None,
    close_time: datetime | None,
    sport: str,
    durations: dict[str, float] | None = None,
) -> tuple[datetime | None, str]:
    """Estimate the real event start.

    Kalshi's `occurrence_datetime` is a post-event timestamp, not kickoff, so it
    must never be used as a start time. `close_time` is the final whistle once a
    market settles, but for an *open* market it is a settlement deadline days
    away. The earlier of the two is therefore the best anchor, and the event
    start is that anchor minus the sport's typical duration.

    Returns the timestamp and the anchor it was derived from.
    """
    duration = durations_for(durations).get(sport, 2.0)
    delta = timedelta(hours=duration)
    if occurrence is not None and close_time is not None:
        if close_time <= occurrence:
            return close_time - delta, "close_time"
        return occurrence - delta, "occurrence"
    if close_time is not None:
        return close_time - delta, "close_time"
    if occurrence is not None:
        return occurrence - delta, "occurrence"
    return None, "unknown"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
