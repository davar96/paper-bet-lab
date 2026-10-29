from __future__ import annotations

import json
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


def _model_state_paths(ctx) -> list:
    extra = set(getattr(ctx.config.sleeves, "extra_sleeves", []) or [])
    paths = [
        ctx.model_dir / "elo_state.json",
        ctx.sport_model_dir("nba") / "state.json",
        ctx.sport_model_dir("ufc") / "state.json",
        *sorted(ctx.sport_model_dir("soccer").glob("*/state.json")),
    ]
    # Retired arms stop refreshing, so they must not count toward freshness.
    if "soccer_v2_model" in extra:
        paths.extend(sorted(ctx.sport_model_dir("soccer_v2").glob("*/state.json")))
    if "tennis_v2_model" in extra:
        paths.append(ctx.sport_model_dir("tennis_v2") / "model.json")
    return paths


def model_health(
    ctx,
    now: datetime | None = None,
    warn_hours: float = 36.0,
    error_hours: float = 72.0,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    generated: list[tuple[str, datetime]] = []
    for path in _model_state_paths(ctx):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        parsed = _parse(
            payload.get("generated_at")
            or payload.get("state_refreshed_at")
            or payload.get("trained_at")
        )
        if parsed is not None:
            generated.append((str(path), parsed))
    if not generated:
        return {
            "status": "unknown",
            "style": "warn",
            "label": "No model state",
            "message": "No model state timestamps were found.",
            "age_hours": None,
            "latest_at": None,
            "oldest_at": None,
        }
    latest_path, latest = max(generated, key=lambda item: item[1])
    oldest_path, oldest = min(generated, key=lambda item: item[1])
    age_hours = max(0.0, (now - oldest).total_seconds() / 3600.0)
    if age_hours <= warn_hours:
        return {
            "status": "ok",
            "style": "ok",
            "label": "Models fresh",
            "message": f"Oldest model state is {age_hours:.1f} hours old.",
            "age_hours": round(age_hours, 1),
            "latest_at": latest.isoformat(),
            "oldest_at": oldest.isoformat(),
            "latest_path": latest_path,
            "oldest_path": oldest_path,
        }
    if age_hours <= error_hours:
        return {
            "status": "stale",
            "style": "warn",
            "label": "Models stale",
            "message": f"Oldest model state is {age_hours:.1f} hours old.",
            "age_hours": round(age_hours, 1),
            "latest_at": latest.isoformat(),
            "oldest_at": oldest.isoformat(),
            "latest_path": latest_path,
            "oldest_path": oldest_path,
        }
    return {
        "status": "error",
        "style": "error",
        "label": "Models very stale",
        "message": f"Oldest model state is {age_hours:.1f} hours old. Run refresh-models.",
        "age_hours": round(age_hours, 1),
        "latest_at": latest.isoformat(),
        "oldest_at": oldest.isoformat(),
        "latest_path": latest_path,
        "oldest_path": oldest_path,
    }
