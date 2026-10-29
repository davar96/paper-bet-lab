from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

from paperlab.cli import cmd_alert_check
from paperlab.ledger import Ledger


def _seed_cycle(ctx, minutes_ago: int, status: str = "success") -> None:
    finished = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    with Ledger(ctx) as ledger:
        run = ledger.begin_cycle()
        ledger.finish_cycle(run, status)
        ledger.conn.execute(
            "UPDATE cycle_runs SET finished_at = ? WHERE id = ?", (finished, run)
        )
        ledger.conn.commit()


def _run(ctx, capsys, cooldown: int = 60) -> dict:
    cmd_alert_check(ctx, argparse.Namespace(notify=False, cooldown_minutes=cooldown))
    return json.loads(capsys.readouterr().out)


def test_alert_quiet_when_healthy(ctx, capsys) -> None:
    _seed_cycle(ctx, minutes_ago=5)
    assert _run(ctx, capsys)["alerted"] is False


def test_alert_fires_when_stale_then_rate_limits(ctx, capsys) -> None:
    _seed_cycle(ctx, minutes_ago=120)
    first = _run(ctx, capsys)
    assert first["alerted"] is True
    assert first["status"] == "stale"
    second = _run(ctx, capsys)
    assert second["alerted"] is False
    assert second["reason"] == "cooldown"


def test_alert_fires_when_cycle_failed(ctx, capsys) -> None:
    _seed_cycle(ctx, minutes_ago=1, status="error")
    assert _run(ctx, capsys)["alerted"] is True


def test_alert_fires_when_models_stale(ctx, capsys) -> None:
    _seed_cycle(ctx, minutes_ago=5)
    stale = (datetime.now(timezone.utc) - timedelta(hours=40)).isoformat()
    (ctx.model_dir / "elo_state.json").write_text(
        json.dumps({"generated_at": stale}), encoding="utf-8"
    )
    out = _run(ctx, capsys)
    assert out["alerted"] is True
    assert "stale" in out["status"]


def test_alert_quiet_when_models_fresh(ctx, capsys) -> None:
    _seed_cycle(ctx, minutes_ago=5)
    fresh = datetime.now(timezone.utc).isoformat()
    (ctx.model_dir / "elo_state.json").write_text(
        json.dumps({"generated_at": fresh}), encoding="utf-8"
    )
    assert _run(ctx, capsys)["alerted"] is False


def test_retired_v2_states_do_not_count_as_stale(ctx, capsys) -> None:
    _seed_cycle(ctx, minutes_ago=5)
    fresh = datetime.now(timezone.utc).isoformat()
    (ctx.model_dir / "elo_state.json").write_text(
        json.dumps({"generated_at": fresh}), encoding="utf-8"
    )
    # a frozen v2 state must be ignored while the sleeve is retired
    v2 = ctx.sport_model_dir("tennis_v2")
    v2.mkdir(parents=True, exist_ok=True)
    (v2 / "model.json").write_text(
        json.dumps({"generated_at": "2020-01-01T00:00:00+00:00"}), encoding="utf-8"
    )
    assert _run(ctx, capsys)["alerted"] is False
