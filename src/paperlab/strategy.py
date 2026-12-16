from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

from .config import Config, SportConfig
from .kalshi import Event, Market
from .model import ModelPrediction, TennisModel
from .surfaces import infer_surface


FEE_RATE = 0.07


def taker_fee_fraction(price: float, stake: float, rate: float = FEE_RATE) -> float:
    """Kalshi taker fee as a fraction of stake, rounded up per order to the cent.

    The published formula is ``ceil(rate * contracts * price * (1 - price))``.
    At a 10c entry on a 1 EUR stake this is 7.0% of stake rather than the
    unrounded 6.3%, which matters for cheap contracts.
    """
    if price <= 0 or stake <= 0:
        return 0.0
    contracts = stake / price
    fee = rate * contracts * price * (1.0 - price)
    return (math.ceil(fee * 100.0) / 100.0) / stake



@dataclass(frozen=True)
class Pick:
    strategy: str
    event_ticker: str
    series_ticker: str
    tour: str
    title: str
    tournament: str | None
    surface: str | None
    start_time: str | None
    market_ticker: str
    player: str
    side: str
    entry_price: float
    entry_fee: float
    fair_prob: float
    model_prob: float
    edge: float
    ev: float
    stake: float
    model_version: str
    sport: str = "tennis"
    league: str | None = None
    sleeve: str = "tennis_elo"
    rule: str = "model"
    outcome: str | None = None
    home_team: str | None = None
    away_team: str | None = None
    flags: str = ""
    event_start_time: str | None = None
    event_start_source: str | None = None
    occurrence_time: str | None = None
    entry_bid: float | None = None
    entry_spread: float | None = None
    execution: str = "taker"


def sleeve_for(sport: str, rule: str) -> str:
    if sport == "tennis" and rule == "model":
        return "tennis_elo"
    return f"{sport}_{rule}"


def fair_probabilities(event: Event) -> dict[str, float] | None:
    markets = event.markets
    if len(markets) not in {2, 3}:
        return None
    mids = [market.mid for market in markets]
    if any(value is None for value in mids):
        return None
    values = [float(value) for value in mids if value is not None]
    if len(values) == 2:
        first_fair = (values[0] + (1.0 - values[1])) / 2.0
        first_fair = min(max(first_fair, 0.01), 0.99)
        return {
            markets[0].player: first_fair,
            markets[1].player: 1.0 - first_fair,
        }
    total = sum(values)
    if total <= 0:
        return None
    normalized = [value / total for value in values]
    return {
        market.player: probability
        for market, probability in zip(markets, normalized)
    }


def _limits(event: Event, config: Config) -> tuple[SportConfig | None, dict[str, float]]:
    sport = config.sports.get(event.sport)
    values = {
        "min_volume": config.strategy.min_volume,
        "min_open_interest": config.strategy.min_open_interest,
        "max_spread": config.strategy.max_spread,
        "min_price": config.strategy.min_price,
        "max_price": config.strategy.max_price,
    }
    if sport is not None:
        for key in values:
            override = getattr(sport, key)
            if override is not None:
                values[key] = float(override)
    return sport, values


def entry_price_for(
    market: Market, config: Config
) -> tuple[float, float]:
    """Entry price and its fee fraction for the configured execution mode.

    A maker entry rests at the bid and pays the maker fee. That fill is assumed,
    never observed: there is no queue or adverse-selection model here, so the
    maker mode is a hypothesis arm. The default taker mode crosses the spread at
    the ask.
    """
    if config.execution.mode == "maker":
        bid = market.yes_bid
        if bid is not None and 0.0 < bid < 1.0:
            return float(bid), taker_fee_fraction(
                float(bid), config.bankroll.stake, config.execution.maker_fee_rate
            )
    price = float(market.yes_ask or 0.0)
    return price, taker_fee_fraction(
        price, config.bankroll.stake, config.execution.taker_fee_rate
    )


def _passes_market_filters(
    market: Market,
    config: Config,
    entry_price: float,
    limits: dict[str, float],
) -> bool:
    if market.spread is None or market.spread > limits["max_spread"]:
        return False
    if market.volume < limits["min_volume"]:
        return False
    if market.open_interest < limits["min_open_interest"]:
        return False
    if not (limits["min_price"] <= entry_price <= limits["max_price"]):
        return False
    return True


def _event_flags(market: Market) -> str:
    flags: list[str] = []
    if market.volume < 500 or market.open_interest < 100:
        flags.append("low_liquidity")
    return ",".join(flags)


def _can_start(event: Event, config: Config) -> bool:
    if event.start_time is None:
        return True
    minutes = (
        event.start_time - datetime.now(timezone.utc)
    ).total_seconds() / 60.0
    return minutes >= config.strategy.min_minutes_to_start


def _base_pick(
    event: Event,
    market: Market,
    *,
    config: Config,
    rule: str,
    model_version: str,
    fair_prob: float,
    model_prob: float,
    edge: float,
    ev: float,
    strategy: str,
    sleeve: str | None = None,
) -> Pick:
    entry_price, fee_fraction = entry_price_for(market, config)
    stake = config.bankroll.stake
    entry_bid = float(market.yes_bid) if market.yes_bid is not None else None
    return Pick(
        strategy=strategy,
        event_ticker=event.event_ticker,
        series_ticker=event.series_ticker,
        tour=event.tour,
        title=event.title,
        tournament=event.tournament or event.league,
        surface=infer_surface(event.tournament) if event.sport == "tennis" else None,
        start_time=event.start_time.isoformat() if event.start_time else None,
        market_ticker=market.ticker,
        player=market.player,
        side="yes",
        entry_price=entry_price,
        entry_fee=stake * fee_fraction,
        fair_prob=fair_prob,
        model_prob=model_prob,
        edge=edge,
        ev=ev,
        stake=stake,
        model_version=model_version,
        sport=event.sport,
        league=event.league,
        sleeve=sleeve or sleeve_for(event.sport, rule),
        rule=rule,
        outcome=market.player,
        home_team=event.home_team,
        away_team=event.away_team,
        flags=_event_flags(market),
        event_start_time=event.start_time.isoformat() if event.start_time else None,
        event_start_source=event.start_source,
        occurrence_time=(
            event.occurrence_time.isoformat() if event.occurrence_time else None
        ),
        entry_bid=entry_bid,
        entry_spread=market.spread,
        execution=config.execution.mode,
    )


def _ev(model_prob: float, entry_price: float, fee_fraction: float) -> float:
    return (
        model_prob * (1.0 / entry_price - 1.0)
        - (1.0 - model_prob)
        - fee_fraction
    )


def evaluate_model_event(
    event: Event,
    probabilities: Mapping[str, float],
    config: Config,
    model_version: str,
    sleeve: str | None = None,
) -> Pick | None:
    if not _can_start(event, config):
        return None
    fair = fair_probabilities(event)
    if fair is None:
        return None
    _, limits = _limits(event, config)
    candidates: list[Pick] = []
    for market in event.markets:
        entry_price, fee_fraction = entry_price_for(market, config)
        if entry_price <= 0:
            continue
        if not _passes_market_filters(market, config, entry_price, limits):
            continue
        probability = float(probabilities.get(market.player, 0.0))
        if not (0.0 < probability < 1.0):
            continue
        edge = probability - fair[market.player]
        ev = _ev(probability, entry_price, fee_fraction)
        if edge < config.strategy.min_edge or ev < config.strategy.min_ev:
            continue
        candidates.append(
            _base_pick(
                event,
                market,
                config=config,
                rule="model",
                model_version=model_version,
                fair_prob=fair[market.player],
                model_prob=probability,
                edge=edge,
                ev=ev,
                strategy="model",
                sleeve=sleeve,
            )
        )
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.ev)


def evaluate_event(
    event: Event,
    model: TennisModel,
    config: Config,
) -> Pick | None:
    if len(event.markets) != 2:
        return None
    first, second = event.markets
    prediction: ModelPrediction | None = model.predict(first.player, second.player)
    if prediction is None:
        return None
    first_resolved = model.resolve(first.player)
    if first_resolved == prediction.player_a:
        probabilities = {
            first.player: prediction.probability_a,
            second.player: prediction.probability_b,
        }
    else:
        probabilities = {
            first.player: prediction.probability_b,
            second.player: prediction.probability_a,
        }
    return evaluate_model_event(event, probabilities, config, model.version)


def build_rule_pick(
    event: Event,
    rule: str,
    config: Config,
    model_version: str,
) -> Pick | None:
    if rule not in {"favorite", "underdog"} or not _can_start(event, config):
        return None
    fair = fair_probabilities(event)
    if fair is None:
        return None
    candidates = dict(fair)
    draw = event.draw_outcome
    if event.sport == "soccer" and draw in candidates and len(candidates) > 2:
        candidates.pop(draw)
    target = (
        max(candidates, key=candidates.get)
        if rule == "favorite"
        else min(candidates, key=candidates.get)
    )
    market = next(item for item in event.markets if item.player == target)
    entry_price, _ = entry_price_for(market, config)
    if entry_price <= 0:
        return None
    _, limits = _limits(event, config)
    if not _passes_market_filters(market, config, entry_price, limits):
        return None
    return _base_pick(
        event,
        market,
        config=config,
        rule=rule,
        model_version=model_version,
        fair_prob=fair[market.player],
        model_prob=fair[market.player],
        edge=0.0,
        ev=0.0,
        strategy="control",
    )


def build_control_pick(
    event: Event,
    config: Config,
    model_version: str,
) -> Pick | None:
    return build_rule_pick(event, "favorite", config, model_version)
