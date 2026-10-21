from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.health import cycle_health


def test_health_unknown() -> None:
    health = cycle_health(None)
    assert health["status"] == "unknown"
    assert health["style"] == "warn"


def test_health_ok() -> None:
    now = datetime.now(timezone.utc)
    health = cycle_health(
        {"status": "success", "finished_at": (now - timedelta(minutes=5)).isoformat()},
        now=now,
    )
    assert health["status"] == "ok"
    assert health["age_minutes"] == 5


def test_health_delayed_and_stale() -> None:
    now = datetime.now(timezone.utc)
    delayed = cycle_health(
        {"status": "success", "finished_at": (now - timedelta(minutes=60)).isoformat()},
        now=now,
    )
    assert delayed["status"] == "delayed"
    stale = cycle_health(
        {"status": "success", "finished_at": (now - timedelta(minutes=120)).isoformat()},
        now=now,
    )
    assert stale["status"] == "stale"


def test_health_error() -> None:
    now = datetime.now(timezone.utc)
    health = cycle_health(
        {
            "status": "error",
            "finished_at": now.isoformat(),
            "message": "boom",
        },
        now=now,
    )
    assert health["status"] == "error"
    assert health["last_error"] == "boom"
