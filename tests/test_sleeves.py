from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.cli import _picks_for_event
from paperlab.config import SportConfig, SleeveConfig
from paperlab.kalshi import Event, Market
from paperlab.ledger import Ledger


class StubRegistry:
    def probabilities(self, event: Event) -> dict[str, float]:
        return {"Newcastle": 0.55, "Everton": 0.25, "Tie": 0.20}

    def version_for(self, event: Event) -> str:
        return "test"


def make_market(player: str, bid: float, ask: float) -> Market:
    return Market(
        ticker=f"{player}-yes",
        event_ticker="KXEPLGAME-TEST",
        series_ticker="KXEPLGAME",
        player=player,
        yes_bid=bid,
        yes_ask=ask,
        no_bid=1 - ask,
        no_ask=1 - bid,
        last_price=(bid + ask) / 2,
        volume=1000,
        open_interest=500,
        status="active",
        result="",
        start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
        rules_primary="",
        raw={},
    )


def make_event() -> Event:
    return Event(
        event_ticker="KXEPLGAME-TEST",
        series_ticker="KXEPLGAME",
        tour="epl",
        title="Newcastle vs Everton",
        tournament="EPL",
        start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
        markets=(
            make_market("Newcastle", 0.40, 0.42),
            make_market("Everton", 0.30, 0.32),
            make_market("Tie", 0.28, 0.30),
        ),
        sport="soccer",
        league="epl",
        home_team="Newcastle",
        away_team="Everton",
    )


def test_rules_for_defaults_and_override(ctx) -> None:
    assert ctx.config.rules_for("tennis") == ["model"]
    ctx.config.sleeves = SleeveConfig(rules=["model", "underdog"])
    assert ctx.config.rules_for("tennis") == ["model", "underdog"]
    ctx.config.sports = {
        "soccer": SportConfig(
            model="soccer", rules=["model", "favorite", "underdog"]
        )
    }
    assert ctx.config.rules_for("soccer") == ["model", "favorite", "underdog"]
    assert ctx.config.rules_for("tennis") == ["model", "underdog"]


def test_picks_for_event_prunes_favorite(ctx) -> None:
    ctx.config.sports = {
        "soccer": SportConfig(model="soccer", rules=["model", "underdog"])
    }
    ctx.config.sleeves = SleeveConfig(rules=["model", "underdog"])
    picks = _picks_for_event(make_event(), StubRegistry(), ctx)
    sleeves = {pick.sleeve for pick in picks}
    assert "soccer_model" in sleeves
    assert "soccer_underdog" in sleeves
    assert "soccer_favorite" not in sleeves


def test_picks_for_event_keeps_control_favorite(ctx) -> None:
    ctx.config.sports = {
        "soccer": SportConfig(
            model="soccer", rules=["model", "favorite", "underdog"]
        )
    }
    ctx.config.sleeves = SleeveConfig(rules=["model", "underdog"])
    picks = _picks_for_event(make_event(), StubRegistry(), ctx)
    sleeves = {pick.sleeve for pick in picks}
    assert "soccer_favorite" in sleeves
    assert "soccer_underdog" in sleeves


def test_picks_for_event_drops_model_when_not_in_rules(ctx) -> None:
    ctx.config.sports = {
        "soccer": SportConfig(model="soccer", rules=["favorite", "underdog"])
    }
    ctx.config.sleeves = SleeveConfig(rules=["underdog"])
    picks = _picks_for_event(make_event(), StubRegistry(), ctx)
    sleeves = {pick.sleeve for pick in picks}
    assert "soccer_model" not in sleeves
    assert "soccer_favorite" in sleeves
    assert "soccer_underdog" in sleeves


def test_configured_sleeves_respects_rules_and_retired(ctx) -> None:
    ctx.config.sports = {
        "tennis": SportConfig(model="tennis"),
        "soccer": SportConfig(
            model="soccer", rules=["model", "favorite", "underdog"]
        ),
    }
    ctx.config.sleeves = SleeveConfig(
        rules=["model", "underdog"],
        retired_sleeves=["nba_favorite", "tennis_v2_model"],
    )
    with Ledger(ctx) as ledger:
        sleeves = ledger.configured_sleeves()
    assert "tennis_elo" in sleeves
    assert "tennis_underdog" in sleeves
    assert "tennis_favorite" not in sleeves
    assert "soccer_favorite" in sleeves
    assert "nba_favorite" in sleeves
    assert "tennis_v2_model" in sleeves


def test_sleeve_rows_flags_retired(ctx) -> None:
    ctx.config.sports = {"tennis": SportConfig(model="tennis")}
    ctx.config.sleeves = SleeveConfig(
        rules=["model"], retired_sleeves=["tennis_v2_model"]
    )
    with Ledger(ctx) as ledger:
        rows = {row["sleeve"]: row for row in ledger.sleeve_rows()}
    assert rows["tennis_elo"]["retired"] is False
    assert rows["tennis_v2_model"]["retired"] is True
