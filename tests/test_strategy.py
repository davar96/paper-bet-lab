from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.kalshi import Event, Market
from paperlab.model import ModelPrediction
from paperlab.strategy import (
    build_control_pick,
    build_rule_pick,
    evaluate_event,
    evaluate_model_event,
    fair_probabilities,
)
from paperlab.surfaces import infer_surface


class StubModel:
    version = "test"

    def __init__(self, probability: float) -> None:
        self.probability = probability

    def resolve(self, name: str) -> str:
        return name

    def predict(self, player_a: str, player_b: str) -> ModelPrediction:
        return ModelPrediction(
            player_a=player_a,
            player_b=player_b,
            probability_a=self.probability,
            probability_b=1.0 - self.probability,
            elo_a=1600,
            elo_b=1500,
            matches_a=20,
            matches_b=20,
        )


def make_market(player: str, bid: float, ask: float) -> Market:
    return Market(
        ticker=f"{player}-yes",
        event_ticker="EVENT",
        series_ticker="KXATPMATCH",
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
        event_ticker="EVENT",
        series_ticker="KXATPMATCH",
        tour="atp",
        title="Alice vs Bob",
        tournament="Lyon",
        start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
        markets=(make_market("Alice", 0.50, 0.52), make_market("Bob", 0.48, 0.50)),
    )


def test_fair_probabilities() -> None:
    fair = fair_probabilities(make_event())
    assert fair is not None
    assert abs(sum(fair.values()) - 1.0) < 1e-9
    assert fair["Alice"] == 0.51


def test_model_pick(ctx) -> None:
    pick = evaluate_event(make_event(), StubModel(0.60), ctx.config)
    assert pick is not None
    assert pick.player == "Alice"
    assert pick.edge > 0.05
    assert pick.ev > 0.03
    assert pick.entry_fee > 0


def test_model_no_pick(ctx) -> None:
    pick = evaluate_event(make_event(), StubModel(0.515), ctx.config)
    assert pick is None


def test_control_pick(ctx) -> None:
    pick = build_control_pick(make_event(), ctx.config, "test")
    assert pick is not None
    assert pick.strategy == "control"
    assert pick.player == "Alice"


def test_infer_surface() -> None:
    assert infer_surface("Wimbledon") == "Grass"
    assert infer_surface("Roland Garros") == "Clay"
    assert infer_surface("ATP Lyon") == "Hard"
    assert infer_surface("Unknown Event") is None


def make_three_way_event() -> Event:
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


def test_three_way_fair_probabilities() -> None:
    fair = fair_probabilities(make_three_way_event())
    assert fair is not None
    assert abs(sum(fair.values()) - 1.0) < 1e-9
    assert set(fair) == {"Newcastle", "Everton", "Tie"}


def test_model_pick_uses_sleeve(ctx) -> None:
    pick = evaluate_model_event(
        make_three_way_event(),
        {"Newcastle": 0.55, "Everton": 0.25, "Tie": 0.20},
        ctx.config,
        "soccer-test",
    )
    assert pick is not None
    assert pick.sport == "soccer"
    assert pick.sleeve == "soccer_model"
    assert pick.rule == "model"


def test_three_way_rules(ctx) -> None:
    favorite = build_rule_pick(
        make_three_way_event(), "favorite", ctx.config, "soccer-test"
    )
    underdog = build_rule_pick(
        make_three_way_event(), "underdog", ctx.config, "soccer-test"
    )
    assert favorite is not None and favorite.player == "Newcastle"
    assert underdog is not None and underdog.player == "Everton"
    assert favorite.sleeve == "soccer_favorite"
    assert underdog.sleeve == "soccer_underdog"
