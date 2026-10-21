from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .config import Config
from .kalshi import Event, Market
from .model import TennisModel
from .surfaces import infer_surface


FEE_RATE = 0.07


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


def fair_probabilities(event: Event) -> dict[str, float] | None:
    if len(event.markets) != 2:
        return None
    first, second = event.markets
    first_mid = first.mid
    second_mid = second.mid
    if first_mid is None or second_mid is None:
        return None
    first_fair = (first_mid + (1.0 - second_mid)) / 2.0
    first_fair = min(max(first_fair, 0.01), 0.99)
    return {first.player: first_fair, second.player: 1.0 - first_fair}


def _passes_market_filters(
    market: Market,
    config: Config,
    entry_price: float,
) -> bool:
    if market.spread is None or market.spread > config.strategy.max_spread:
        return False
    if market.volume < config.strategy.min_volume:
        return False
    if market.open_interest < config.strategy.min_open_interest:
        return False
    if not (config.strategy.min_price <= entry_price <= config.strategy.max_price):
        return False
    return True


def _ev(
    model_prob: float,
    entry_price: float,
    fee_fraction: float,
) -> float:
    return (
        model_prob * (1.0 / entry_price - 1.0)
        - (1.0 - model_prob)
        - fee_fraction
    )


def evaluate_event(
    event: Event,
    model: TennisModel,
    config: Config,
) -> Pick | None:
    if event.start_time is not None:
        minutes = (
            event.start_time - datetime.now(timezone.utc)
        ).total_seconds() / 60.0
        if minutes < config.strategy.min_minutes_to_start:
            return None
    fair = fair_probabilities(event)
    if fair is None:
        return None
    first, second = event.markets
    prediction = model.predict(first.player, second.player)
    if prediction is None:
        return None

    first_resolved = model.resolve(first.player)
    if first_resolved == prediction.player_a:
        model_prob = {
            first.player: prediction.probability_a,
            second.player: prediction.probability_b,
        }
    else:
        model_prob = {
            first.player: prediction.probability_b,
            second.player: prediction.probability_a,
        }

    candidates: list[Pick] = []
    for market in event.markets:
        entry_price = market.yes_ask
        if entry_price is None or entry_price <= 0:
            continue
        if not _passes_market_filters(market, config, entry_price):
            continue
        probability = model_prob[market.player]
        edge = probability - fair[market.player]
        fee_fraction = FEE_RATE * (1.0 - entry_price)
        ev = _ev(probability, entry_price, fee_fraction)
        if edge < config.strategy.min_edge or ev < config.strategy.min_ev:
            continue
        candidates.append(
            Pick(
                strategy="model",
                event_ticker=event.event_ticker,
                series_ticker=event.series_ticker,
                tour=event.tour,
                title=event.title,
                tournament=event.tournament,
                surface=infer_surface(event.tournament),
                start_time=event.start_time.isoformat() if event.start_time else None,
                market_ticker=market.ticker,
                player=market.player,
                side="yes",
                entry_price=entry_price,
                entry_fee=config.bankroll.stake * fee_fraction,
                fair_prob=fair[market.player],
                model_prob=probability,
                edge=edge,
                ev=ev,
                stake=config.bankroll.stake,
                model_version=model.version,
            )
        )
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.ev)


def build_control_pick(
    event: Event,
    config: Config,
    model_version: str,
) -> Pick | None:
    if event.start_time is not None:
        minutes = (
            event.start_time - datetime.now(timezone.utc)
        ).total_seconds() / 60.0
        if minutes < config.strategy.min_minutes_to_start:
            return None
    fair = fair_probabilities(event)
    if fair is None:
        return None
    favorite = max(fair, key=fair.get)
    market = next(item for item in event.markets if item.player == favorite)
    entry_price = market.yes_ask
    if entry_price is None or entry_price <= 0:
        return None
    if not _passes_market_filters(market, config, entry_price):
        return None
    fee_fraction = FEE_RATE * (1.0 - entry_price)
    return Pick(
        strategy="control",
        event_ticker=event.event_ticker,
        series_ticker=event.series_ticker,
        tour=event.tour,
        title=event.title,
        tournament=event.tournament,
        surface=infer_surface(event.tournament),
        start_time=event.start_time.isoformat() if event.start_time else None,
        market_ticker=market.ticker,
        player=market.player,
        side="yes",
        entry_price=entry_price,
        entry_fee=config.bankroll.stake * fee_fraction,
        fair_prob=fair[market.player],
        model_prob=fair[market.player],
        edge=0.0,
        ev=0.0,
        stake=config.bankroll.stake,
        model_version=model_version,
    )
