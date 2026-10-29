from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

from paperlab.cli import _prediction_gaps, cmd_alert_check
from paperlab.ledger import Ledger


def test_prediction_gaps_flags_sport_without_predictions() -> None:
    seen = {"ufc": 13, "tennis": 40, "nba": 10}
    predicted = {"tennis": 40, "nba": 10}
    assert _prediction_gaps(seen, predicted) == ["ufc(13)"]


def test_prediction_gaps_empty_when_all_covered() -> None:
    seen = {"tennis": 5}
    assert _prediction_gaps(seen, {"tennis": 5}) == []


def test_prediction_gaps_ignores_sports_without_events() -> None:
    assert _prediction_gaps({}, {}) == []


def _seed_cycle_message(ctx, message: str, minutes_ago: int = 1) -> None:
    finished = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    with Ledger(ctx) as ledger:
        run = ledger.begin_cycle()
        ledger.finish_cycle(run, "success", message)
        ledger.conn.execute(
            "UPDATE cycle_runs SET finished_at = ? WHERE id = ?", (finished, run)
        )
        ledger.conn.commit()


def test_alert_fires_on_prediction_gap(ctx, capsys) -> None:
    _seed_cycle_message(ctx, "cycle completed; prediction gaps: ufc(13)")
    cmd_alert_check(ctx, argparse.Namespace(notify=False, cooldown_minutes=60))
    out = json.loads(capsys.readouterr().out)
    assert out["alerted"] is True
    assert "gap" in out["status"]
    assert "ufc(13)" in out["message"]


def test_alert_quiet_without_gap(ctx, capsys) -> None:
    _seed_cycle_message(ctx, "cycle completed")
    cmd_alert_check(ctx, argparse.Namespace(notify=False, cooldown_minutes=60))
    assert json.loads(capsys.readouterr().out)["alerted"] is False


def test_prediction_coverage_reports_age(ctx) -> None:
    now = datetime.now(timezone.utc)
    with Ledger(ctx) as ledger:
        ledger.conn.execute(
            "INSERT INTO predictions "
            "(sport, event_ticker, market_ticker, model_version, sleeve, "
            "created_at, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "ufc",
                "EV-1",
                "T-1",
                "ufc-elo-v1.0",
                "ufc_model",
                (now - timedelta(hours=3)).isoformat(),
                "open",
            ),
        )
        ledger.conn.commit()
        coverage = {row["sport"]: row for row in ledger.prediction_coverage(days=7)}
    assert "ufc" in coverage
    assert coverage["ufc"]["n_recent"] == 1
    assert coverage["ufc"]["age_hours"] is not None
    assert coverage["ufc"]["age_hours"] < 5
