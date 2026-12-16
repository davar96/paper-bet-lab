"""Shared contract for the football price-selection research harness.

The unit of analysis is a *quote*: one book's 1X2 prices for one match at one
phase. Keeping quotes long rather than wide is what makes line shopping,
book-by-book comparison and later live snapshots the same code path.

Canonical frame columns (one row per match, book and phase):

    match_id     str    stable id, ``{season}:{division}:{date}:{home}:{away}``
    season       str    ``2023-24``
    division     str    football-data code, e.g. ``E0``
    league       str    project league key, e.g. ``epl``
    date         datetime64[ns]
    home_team    str
    away_team    str
    home_goals   float
    away_goals   float
    book         str    ``ps``, ``b365``, ``max``, ``avg``, ...
    phase        str    ``pre`` or ``close``
    odds_home    float
    odds_draw    float
    odds_away    float

``phase='pre'`` is the price available before kickoff (the tradeable entry);
``phase='close'`` is the closing price (the measurement benchmark). A quote is
only usable when all three prices are finite and greater than 1.
"""

from __future__ import annotations

import math
from typing import Sequence

QUOTE_COLUMNS = [
    "match_id",
    "season",
    "division",
    "league",
    "date",
    "home_team",
    "away_team",
    "home_goals",
    "away_goals",
    "book",
    "phase",
    "odds_home",
    "odds_draw",
    "odds_away",
]

OUTCOMES = ("home", "draw", "away")

# football-data column prefixes per book. Some books only appear in newer
# seasons; a missing column simply produces no quote.
BOOK_PREFIXES = {
    "ps": ("PSH", "PSD", "PSA", "PSCH", "PSCD", "PSCA"),
    "b365": ("B365H", "B365D", "B365A", "B365CH", "B365CD", "B365CA"),
    "wh": ("WHH", "WHD", "WHA", "WHCH", "WHCD", "WHCA"),
    "vc": ("VCH", "VCD", "VCA", "VCCH", "VCCD", "VCCA"),
    "bw": ("BWH", "BWD", "BWA", "BWCH", "BWCD", "BWCA"),
    "iw": ("IWH", "IWD", "IWA", "IWCH", "IWCD", "IWCA"),
    "bfd": ("BFDH", "BFDD", "BFDA", "BFDCH", "BFDCD", "BFDCA"),
    "bmg": ("BMGMH", "BMGMD", "BMGMA", "BMGMCH", "BMGMCD", "BMGMCA"),
    "bv": ("BVH", "BVD", "BVA", "BVCH", "BVCD", "BVCA"),
    "cl": ("CLH", "CLD", "CLA", "CLCH", "CLCD", "CLCA"),
    "lb": ("LBH", "LBD", "LBA", "LBCH", "LBCD", "LBCA"),
    # Betfair Exchange: commission-free-ish, closest to a sharp reference.
    "bfe": ("BFEH", "BFED", "BFEA", "BFECH", "BFECD", "BFECA"),
}

# Market aggregates. Older seasons publish the Betbrain maximum only for the
# pre-match phase (BbMx*) and no closing aggregate at all.
MARKET_PREFIXES = {
    "max": ("MaxH", "MaxD", "MaxA", "MaxCH", "MaxCD", "MaxCA"),
    "avg": ("AvgH", "AvgD", "AvgA", "AvgCH", "AvgCD", "AvgCA"),
    "max_bb": ("BbMxH", "BbMxD", "BbMxA", None, None, None),
    "avg_bb": ("BbAvH", "BbAvD", "BbAvA", None, None, None),
}


def outcome_index(home_goals: float, away_goals: float) -> int | None:
    """0 = home win, 1 = draw, 2 = away win."""
    if home_goals is None or away_goals is None:
        return None
    if not (math.isfinite(home_goals) and math.isfinite(away_goals)):
        return None
    if home_goals > away_goals:
        return 0
    if home_goals < away_goals:
        return 2
    return 1


def proportional(odds: Sequence[float]) -> tuple[float, ...] | None:
    prices = [float(value) for value in odds]
    if len(prices) != 3 or any(not (value > 1.0) for value in prices):
        return None
    inverse = [1.0 / value for value in prices]
    total = sum(inverse)
    return tuple(value / total for value in inverse)


def power(odds: Sequence[float]) -> tuple[float, ...] | None:
    """Power de-vig: p_i proportional to (1/o_i)**k, with sum(p) == 1.

    Shrinks longshots relative to the proportional method, which is the
    direction the favourite-longshot literature implies.
    """
    inverse = _inverse(odds)
    if inverse is None:
        return None
    low, high = 1.0, 6.0
    for _ in range(80):
        mid = (low + high) / 2.0
        total = sum(value**mid for value in inverse)
        if total > 1.0:
            low = mid
        else:
            high = mid
    k = (low + high) / 2.0
    values = [value**k for value in inverse]
    total = sum(values)
    return tuple(value / total for value in values)


def shin(odds: Sequence[float]) -> tuple[float, ...] | None:
    """Shin (1993) de-vig with an insider-trading parameter z."""
    inverse = _inverse(odds)
    if inverse is None:
        return None
    booksum = sum(inverse)

    def probs(z: float) -> list[float]:
        return [
            (math.sqrt(z * z + 4.0 * (1.0 - z) * value * value / booksum) - z)
            / (2.0 * (1.0 - z))
            for value in inverse
        ]

    low, high = 0.0, 0.5
    for _ in range(80):
        mid = (low + high) / 2.0
        if sum(probs(mid)) > 1.0:
            low = mid
        else:
            high = mid
    values = probs((low + high) / 2.0)
    total = sum(values)
    return tuple(value / total for value in values)


def _inverse(odds: Sequence[float]) -> list[float] | None:
    prices = [float(value) for value in odds]
    if len(prices) != 3 or any(not (value > 1.0) for value in prices):
        return None
    return [1.0 / value for value in prices]


DEVIG_METHODS = {
    "proportional": proportional,
    "power": power,
    "shin": shin,
}


def devig(odds: Sequence[float], method: str = "power") -> tuple[float, ...] | None:
    func = DEVIG_METHODS.get(method)
    if func is None:
        raise ValueError(f"unknown de-vig method {method!r}")
    return func(odds)


def overround(odds: Sequence[float]) -> float | None:
    inverse = _inverse(odds)
    if inverse is None:
        return None
    return sum(inverse) - 1.0
