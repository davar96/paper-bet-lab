from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def cycle_health(
    last_cycle: dict[str, Any] | None,
    now: datetime | None = None,
    healthy_minutes: int = 45,
    delayed_minutes: int = 90,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    if not last_cycle:
        return {
            "status": "unknown",
            "style": "warn",
            "label": "No cycle recorded yet",
            "message": "The local scheduler has not recorded a run.",
            "age_minutes": None,
            "last_cycle_at": None,
            "last_error": None,
        }

    finished = _parse(last_cycle.get("finished_at")) or _parse(
        last_cycle.get("started_at")
    )
    age_minutes = None
    if finished is not None:
        age_minutes = max(0, int((now - finished).total_seconds() // 60))

    status = str(last_cycle.get("status") or "unknown")
    message = str(last_cycle.get("message") or "")
    if status == "error":
        return {
            "status": "error",
            "style": "error",
            "label": "Last cycle failed",
            "message": message or "The scheduler reported an error.",
            "age_minutes": age_minutes,
            "last_cycle_at": finished.isoformat() if finished else None,
            "last_error": message or "unknown error",
        }
    if status == "running":
        return {
            "status": "running",
            "style": "warn",
            "label": "Cycle running",
            "message": "A cycle is currently in progress.",
            "age_minutes": age_minutes,
            "last_cycle_at": finished.isoformat() if finished else None,
            "last_error": None,
        }
    if age_minutes is None:
        return {
            "status": "unknown",
            "style": "warn",
            "label": "Cycle status unknown",
            "message": "The last cycle has no completion timestamp.",
            "age_minutes": None,
            "last_cycle_at": finished.isoformat() if finished else None,
            "last_error": None,
        }
    if age_minutes <= healthy_minutes:
        return {
            "status": "ok",
            "style": "ok",
            "label": "Cycle healthy",
            "message": f"Last successful cycle {age_minutes} min ago.",
            "age_minutes": age_minutes,
            "last_cycle_at": finished.isoformat() if finished else None,
            "last_error": None,
        }
    if age_minutes <= delayed_minutes:
        return {
            "status": "delayed",
            "style": "warn",
            "label": "Cycle delayed",
            "message": f"Last successful cycle {age_minutes} min ago.",
            "age_minutes": age_minutes,
            "last_cycle_at": finished.isoformat() if finished else None,
            "last_error": None,
        }
    return {
        "status": "stale",
        "style": "error",
        "label": "Cycle stale",
        "message": f"No successful cycle for {age_minutes} min.",
        "age_minutes": age_minutes,
        "last_cycle_at": finished.isoformat() if finished else None,
        "last_error": None,
    }
