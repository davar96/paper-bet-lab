"""Walk-forward 1X2 probability model for the football research harness.

The question this module answers is whether a genuine probability model can
beat the sharp closing line out of sample. That only means anything when the
model never sees the match it is grading, so the whole module is built around a
hard cutoff:

* :func:`fit_poisson_state` fits a Poisson regression on stacked home and away
  goal rows with team attack/defence one-hots, a home-advantage term and a
  rest-difference term. Rows are weighted by an exponential time decay
  **anchored at the cutoff**, never at ``now``: a state fitted at cutoff ``C``
  depends only on matches strictly before ``C`` and is therefore reproducible
  after a replay.
* :func:`predict_state` turns a state into 1X2 probabilities through a Poisson
  scoreline matrix with an optional Dixon-Coles low-score correction.
* :func:`walk_forward` refits once per season on everything strictly before that
  season's first date and predicts the season.
* :func:`run_model_strategy` is the bet-settlement twin of
  :func:`paperlab.football_eval.run_strategy`, deciding on model probability
  instead of a de-vigged sharp price.

The evaluation contract is deliberately unchanged: ``clv_prob`` is measured
against Pinnacle's de-vigged close, exactly like the price-selection harness,
so model bets and market bets are comparable line for line.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np
import pandas as pd
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor

# Shared selection plumbing: the bet frame and the price/selection rules must be
# identical to the market harness, otherwise model and market results would be
# settled on different universes.
from .football_eval import (
    BET_COLUMNS,
    StrategySpec,
    _Candidate,
    _entry_prices,
    _match_outcomes,
    _normalise_quotes,
    _ordered_candidates,
    fair_probabilities,
)
from .football_schema import OUTCOMES
from .soccer import DIVISIONS

VERSION = "football-poisson-v1.0"

MAX_GOALS = 10
HALF_LIFE_DAYS = 540.0
MIN_WEIGHT = 0.05
XG_WEIGHT = 0.7
DEFAULT_REST_DAYS = 7.0
MAX_REST_DAYS = 14.0
MIN_RATE = 0.05
# sklearn scales the penalty by total sample weight, so ``alpha`` is tiny once
# the design has tens of thousands of rows. At 1e-4 the attack spread across a
# division is roughly the real goal-scoring spread without becoming unstable;
# the Poisson/xG reference model's 0.05 shrinks every team toward the mean.
DEFAULT_ALPHA = 1e-4
RHO_GRID = np.round(np.arange(-0.20, 0.1001, 0.01), 4)

START_SEASON = "2016-17"
# A season is only predicted when there is enough history behind it to mean
# something; early pre-2016 seasons in a truncated local cache are skipped.
MIN_TRAIN_MATCHES = 100

PROB_COLUMNS = [
    "match_id",
    "season",
    "league",
    "p_home",
    "p_draw",
    "p_away",
    "model_version",
]

_GOAL_COLUMNS = ["home_goals", "away_goals"]
_RICH_COLUMNS = ["date", "home_team", "away_team", *_GOAL_COLUMNS]
_MATCH_KEY = ["league", "date", "home_team", "away_team"]


# --------------------------------------------------------------------------- #
# Training
# --------------------------------------------------------------------------- #


def _rest_days(last: pd.Timestamp | None, current: pd.Timestamp) -> float:
    """Days since a team's previous match, clipped to ``[0, 14]``.

    A missing previous match (a promoted side's first game) is treated as a
    normal week, which makes the rest difference zero rather than extreme.
    """
    if last is None:
        return DEFAULT_REST_DAYS
    days = (current - last).days
    return float(min(MAX_REST_DAYS, max(0.0, days)))


def _blended_target(frame: pd.DataFrame, side: str) -> np.ndarray:
    """Goal target for one side, 0.7 xG + 0.3 goals where xG is available."""
    goals = pd.to_numeric(frame[f"{side}_goals"], errors="coerce").to_numpy(float)
    column = f"{side}_xg"
    if column not in frame.columns:
        return np.clip(goals, 0.0, None)
    xg = pd.to_numeric(frame[column], errors="coerce").to_numpy(float)
    usable = np.isfinite(xg)
    blended = goals.copy()
    blended[usable] = XG_WEIGHT * xg[usable] + (1.0 - XG_WEIGHT) * goals[usable]
    # Poisson regression needs a non-negative response; a negative xG reading is
    # bad data, not information.
    return np.clip(blended, 0.0, None)


def _prepare(frame: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("frame must be a pandas DataFrame")
    missing = set(_RICH_COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"frame missing columns: {sorted(missing)}")
    work = frame.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    for column in _GOAL_COLUMNS:
        work[column] = pd.to_numeric(work[column], errors="coerce")
    work = work.dropna(subset=_RICH_COLUMNS)
    work = work[np.isfinite(work[_GOAL_COLUMNS].to_numpy(float)).all(axis=1)]
    return work


def _design_row(
    team_count: int,
    attack_index: int,
    defence_index: int,
    home_flag: float,
    rest_diff: float,
) -> np.ndarray:
    row = np.zeros(2 * team_count + 2, dtype=float)
    row[attack_index] = 1.0
    row[team_count + defence_index] = 1.0
    row[-2] = home_flag
    row[-1] = rest_diff
    return row


def fit_poisson_state(
    frame: pd.DataFrame,
    cutoff: pd.Timestamp | str,
    *,
    alpha: float = DEFAULT_ALPHA,
    half_life_days: float = HALF_LIFE_DAYS,
) -> dict[str, Any]:
    """Fit the attack/defence Poisson state on matches strictly before ``cutoff``.

    ``frame`` carries ``date, home_team, away_team, home_goals, away_goals`` and
    optionally ``home_xg/away_xg``; when xG is present the target becomes
    ``0.7 * xG + 0.3 * goals``. Each match contributes a home row and an away
    row to one :class:`~sklearn.linear_model.PoissonRegressor` with team attack
    one-hots, opponent defence one-hots, a home-advantage indicator and the
    home-minus-away rest difference.

    Sample weights decay as ``0.5 ** (age_days / half_life_days)`` with the age
    measured from ``cutoff``, not from the wall clock, and are floored at
    :data:`MIN_WEIGHT`. That anchoring is what makes a state reproducible: the
    same inputs always produce the same weights.

    ``alpha`` is the ridge penalty on sklearn's sample-normalised scale
    (``1/(2*sum(weights)) * deviance + alpha/2 * ||w||^2``), so it has to be
    small for tens of thousands of rows: :data:`DEFAULT_ALPHA` leaves the attack
    spread across a division at roughly the real goal-scoring spread, whereas
    the Poisson/xG reference model's ``0.05`` flattens every team toward the
    mean and costs about 0.045 of out-of-sample log loss.

    ``rho`` is the Dixon-Coles low-score parameter, fitted by maximising the
    product of the correction factors over the same training window.
    """
    cutoff = pd.Timestamp(cutoff)
    work = _prepare(frame)
    train = work[work["date"] < cutoff].sort_values("date", kind="stable")
    if train.empty:
        raise ValueError(f"no training rows strictly before {cutoff.date()}")
    if len(train) < 2:
        raise ValueError("need at least two training matches")

    teams = sorted(set(train["home_team"]) | set(train["away_team"]))
    team_count = len(teams)
    index = {team: position for position, team in enumerate(teams)}

    rows = 2 * len(train)
    design = np.zeros((rows, 2 * team_count + 2), dtype=float)
    targets = np.empty(rows, dtype=float)
    weights = np.empty(rows, dtype=float)
    home_targets = _blended_target(train, "home")
    away_targets = _blended_target(train, "away")
    last_seen: dict[str, pd.Timestamp] = {}

    for position, row in enumerate(train.itertuples(index=False)):
        date = pd.Timestamp(row.date)
        home = row.home_team
        away = row.away_team
        rest_diff = _rest_days(last_seen.get(home), date) - _rest_days(
            last_seen.get(away), date
        )
        age = float((cutoff - date).days)
        weight = max(MIN_WEIGHT, 0.5 ** (max(0.0, age) / half_life_days))

        design[2 * position] = _design_row(
            team_count, index[home], index[away], 1.0, rest_diff
        )
        design[2 * position + 1] = _design_row(
            team_count, index[away], index[home], 0.0, -rest_diff
        )
        targets[2 * position] = home_targets[position]
        targets[2 * position + 1] = away_targets[position]
        weights[2 * position] = weight
        weights[2 * position + 1] = weight

        last_seen[home] = date
        last_seen[away] = date

    model = PoissonRegressor(alpha=alpha, max_iter=3000, tol=1e-8)
    model.fit(design, targets, sample_weight=weights)
    coefficients = np.asarray(model.coef_, dtype=float)

    state: dict[str, Any] = {
        "version": VERSION,
        "teams": teams,
        "attack": {team: float(coefficients[index[team]]) for team in teams},
        "defense": {
            team: float(coefficients[team_count + index[team]]) for team in teams
        },
        "intercept": float(model.intercept_),
        "home_coefficient": float(coefficients[-2]),
        "rest_coefficient": float(coefficients[-1]),
        "rho": 0.0,
        "last_dates": {
            team: stamp.strftime("%Y-%m-%d") for team, stamp in last_seen.items()
        },
        "cutoff": cutoff.isoformat(),
        "train_rows": int(len(train)),
        "train_start": train["date"].min().isoformat(),
        "train_end": train["date"].max().isoformat(),
        "half_life_days": float(half_life_days),
    }
    state["rho"] = _fit_rho(state, train)
    return state


def _fit_rho(state: dict[str, Any], train: pd.DataFrame) -> float:
    """Grid-search the low-score correction on the training window.

    Only the four low-score cells change with ``rho``, so the profile
    log-likelihood is a sum over those rows. Expected goals are computed once
    and reused for every candidate.
    """
    home_goals = train["home_goals"].to_numpy(float)
    away_goals = train["away_goals"].to_numpy(float)
    home_rates = np.empty(len(train), dtype=float)
    away_rates = np.empty(len(train), dtype=float)
    for position, row in enumerate(train.itertuples(index=False)):
        home_rates[position], away_rates[position] = expected_goals(
            state, row.home_team, row.away_team, pd.Timestamp(row.date)
        )

    cells = {
        cell: (home_goals == cell[0]) & (away_goals == cell[1])
        for cell in ((0, 0), (0, 1), (1, 0), (1, 1))
    }

    best_rho = 0.0
    best_score = -math.inf
    for rho in RHO_GRID:
        tau00 = 1.0 - home_rates[cells[(0, 0)]] * away_rates[cells[(0, 0)]] * rho
        tau01 = 1.0 + home_rates[cells[(0, 1)]] * rho
        tau10 = 1.0 + away_rates[cells[(1, 0)]] * rho
        tau11 = 1.0 - rho
        parts = np.concatenate([tau00, tau01, tau10])
        if parts.size and float(parts.min()) <= 0.0:
            continue
        if tau11 <= 0.0:
            continue
        score = 0.0
        for values in (tau00, tau01, tau10):
            if values.size:
                score += float(np.log(values).sum())
        score += int(cells[(1, 1)].sum()) * math.log(tau11)
        if score > best_score:
            best_score = score
            best_rho = float(rho)
    return best_rho


# --------------------------------------------------------------------------- #
# Prediction
# --------------------------------------------------------------------------- #


def _last_date(state: dict[str, Any], team: str) -> pd.Timestamp | None:
    value = (state.get("last_dates") or {}).get(team)
    if not value:
        return None
    try:
        return pd.Timestamp(value)
    except (TypeError, ValueError):
        return None


def expected_goals(
    state: dict[str, Any],
    home: str,
    away: str,
    date: pd.Timestamp | str,
) -> tuple[float, float]:
    """Expected home and away goals for one fixture.

    A team absent from the training window (a promoted side, or an opponent not
    yet seen) falls back to the league-average attack and defence, i.e. a
    coefficient of zero, which is also the ridge prior the fit shrinks toward.
    Rates are floored at :data:`MIN_RATE` so the scoreline matrix stays stable.
    """
    current = pd.Timestamp(date)
    rest_diff = _rest_days(_last_date(state, home), current) - _rest_days(
        _last_date(state, away), current
    )
    attack = state["attack"]
    defense = state["defense"]
    log_home = (
        state["intercept"]
        + attack.get(home, 0.0)
        + defense.get(away, 0.0)
        + state["home_coefficient"]
        + state["rest_coefficient"] * rest_diff
    )
    log_away = (
        state["intercept"]
        + attack.get(away, 0.0)
        + defense.get(home, 0.0)
        - state["rest_coefficient"] * rest_diff
    )
    return (
        max(MIN_RATE, math.exp(log_home)),
        max(MIN_RATE, math.exp(log_away)),
    )


def _score_matrix(home_rate: float, away_rate: float, rho: float) -> np.ndarray:
    goals = np.arange(MAX_GOALS + 1)
    matrix = np.outer(
        poisson.pmf(goals, home_rate), poisson.pmf(goals, away_rate)
    )
    correction = max(0.0, 1.0 - rho)
    matrix[0, 0] *= 1.0 - home_rate * away_rate * rho
    matrix[0, 1] *= 1.0 + home_rate * rho
    matrix[1, 0] *= 1.0 + away_rate * rho
    matrix[1, 1] *= correction
    np.clip(matrix, 0.0, None, out=matrix)
    total = float(matrix.sum())
    if total <= 0.0:
        return np.zeros_like(matrix)
    return matrix / total


def predict_state(
    state: dict[str, Any],
    home: str,
    away: str,
    date: pd.Timestamp | str,
) -> tuple[float, float, float]:
    """``(p_home, p_draw, p_away)`` from the Poisson scoreline matrix."""
    home_rate, away_rate = expected_goals(state, home, away, date)
    rho = state.get("rho")
    matrix = _score_matrix(home_rate, away_rate, 0.0 if rho is None else float(rho))
    p_home = float(np.tril(matrix, -1).sum())
    p_draw = float(np.trace(matrix))
    p_away = float(np.triu(matrix, 1).sum())
    total = p_home + p_draw + p_away
    if total <= 0.0:
        raise ValueError(f"degenerate scoreline matrix for {home} vs {away}")
    return p_home / total, p_draw / total, p_away / total


# --------------------------------------------------------------------------- #
# Walk-forward
# --------------------------------------------------------------------------- #


def _stack_frames(
    rich_frames: Mapping[str, pd.DataFrame] | pd.DataFrame,
) -> pd.DataFrame:
    """One long frame with a ``league`` column from a mapping or a single frame."""
    if isinstance(rich_frames, pd.DataFrame):
        if "league" not in rich_frames.columns:
            raise ValueError("a single rich frame needs a league column")
        blocks = [rich_frames.copy()]
    elif isinstance(rich_frames, Mapping):
        blocks = []
        for league, frame in rich_frames.items():
            block = frame.copy()
            if "league" in block.columns:
                block["league"] = block["league"].fillna(league)
            else:
                block["league"] = league
            blocks.append(block)
    else:
        raise TypeError("rich_frames must be a DataFrame or a mapping of frames")
    if not blocks:
        return pd.DataFrame(columns=_RICH_COLUMNS)
    return pd.concat(blocks, ignore_index=True, sort=False)


def _season_labels(dates: pd.Series) -> pd.Series:
    """Football season label from a date; July onward starts the new season."""
    year = dates.dt.year.where(dates.dt.month >= 7, dates.dt.year - 1).astype(int)
    return year.astype(str) + "-" + ((year + 1) % 100).map("{:02d}".format)


def _derived_ids(frame: pd.DataFrame) -> pd.Series:
    mapped = frame["league"].map(DIVISIONS).fillna(frame["league"]).astype(str)
    if "division" in frame.columns:
        divisions = frame["division"].astype(object).where(
            frame["division"].notna(), mapped
        )
    else:
        divisions = mapped
    stamps = frame["date"].dt.strftime("%Y-%m-%d")
    return pd.Series(
        [
            f"{season}:{division}:{stamp}:{home}:{away}"
            for season, division, stamp, home, away in zip(
                frame["season"],
                divisions.astype(str),
                stamps,
                frame["home_team"],
                frame["away_team"],
            )
        ],
        index=frame.index,
        dtype=object,
    )


def _ids(frame: pd.DataFrame | None) -> set[str]:
    if frame is None or not isinstance(frame, pd.DataFrame):
        return set()
    if "match_id" not in frame.columns:
        return set()
    return set(frame["match_id"].astype(str))


def _reference_table(
    matches: pd.DataFrame | None, quotes: pd.DataFrame | None
) -> pd.DataFrame:
    """Canonical ``match_id`` plus join key, from the results frame first.

    The results frame is authoritative; the quote frame only fills matches the
    results frame lacks. Both styles of season label are kept because the
    derived label can disagree with the canonical one for a July fixture.
    """
    frames: list[pd.DataFrame] = []
    for source in (matches, quotes):
        if source is None or not isinstance(source, pd.DataFrame) or source.empty:
            continue
        table = source
        if "match_id" not in table.columns:
            if table.index.name != "match_id":
                continue
            table = table.reset_index()
        columns = ["match_id", *_MATCH_KEY]
        columns = [column for column in columns if column in table.columns]
        if not set(_MATCH_KEY).issubset(columns):
            continue
        block = table[columns].copy()
        block["match_id"] = block["match_id"].astype(str)
        block["date"] = pd.to_datetime(block["date"], errors="coerce").dt.normalize()
        block["season"] = (
            table["season"].astype(object).to_numpy()
            if "season" in table.columns
            else pd.NA
        )
        frames.append(block)
    if not frames:
        return pd.DataFrame(columns=["match_id", *_MATCH_KEY, "season"])
    reference = pd.concat(frames, ignore_index=True)
    reference = reference.dropna(subset=["date"])
    return reference.drop_duplicates(subset=_MATCH_KEY, keep="first")


def _resolve_ids(
    frame: pd.DataFrame, reference: pd.DataFrame
) -> tuple[pd.Series, pd.Series]:
    """Canonical ids and seasons, falling back to a ``(league, date, teams)`` join.

    Returns the resolved id (the derived id when nothing matches) and the
    canonical season where one is known, else ``None``.
    """
    resolved = frame["match_id"].astype(str).copy()
    seasons = pd.Series(pd.NA, index=frame.index, dtype=object)
    if reference.empty:
        return resolved, seasons
    known = set(reference["match_id"])
    hit = resolved.isin(known)
    if hit.all():
        lookup = reference.drop_duplicates("match_id").set_index("match_id")["season"]
        seasons = resolved.map(lookup).astype(object)
        return resolved, seasons
    right = reference[_MATCH_KEY + ["match_id", "season"]].rename(
        columns={"match_id": "canonical_id", "season": "canonical_season"}
    )
    left = frame.loc[~hit, ["match_id", *_MATCH_KEY]].reset_index(drop=True)
    joined = left.merge(right, on=_MATCH_KEY, how="left", sort=False)
    resolved.loc[~hit] = joined["canonical_id"].fillna(left["match_id"]).to_numpy()
    seasons.loc[~hit] = joined["canonical_season"].to_numpy()
    lookup = reference.drop_duplicates("match_id").set_index("match_id")["season"]
    seasons.loc[hit] = resolved.loc[hit].map(lookup).to_numpy()
    return resolved, seasons


def _empty_prob_frame() -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "match_id": pd.Series(dtype=object),
            "season": pd.Series(dtype=object),
            "league": pd.Series(dtype=object),
            "p_home": pd.Series(dtype=float),
            "p_draw": pd.Series(dtype=float),
            "p_away": pd.Series(dtype=float),
            "model_version": pd.Series(dtype=object),
        }
    )
    frame.attrs = {
        "matched": 0,
        "predicted": 0,
        "match_rate": None,
        "match_rate_quotes": None,
    }
    return frame


def walk_forward(
    rich_frames: Mapping[str, pd.DataFrame] | pd.DataFrame,
    quotes: pd.DataFrame | None,
    matches: pd.DataFrame | None,
    *,
    start_season: str = START_SEASON,
    min_train_matches: int = MIN_TRAIN_MATCHES,
    alpha: float = DEFAULT_ALPHA,
    half_life_days: float = HALF_LIFE_DAYS,
    verbose: bool = True,
) -> pd.DataFrame:
    """Season-by-season out-of-sample 1X2 probabilities.

    For every season from ``start_season`` onward the state is fitted on all
    matches strictly before that season's first date and every match in the
    season is predicted. ``rich_frames`` is either a mapping of league to a
    rich frame (the shape :func:`paperlab.soccer_v2.load_soccer_rich` returns)
    or one long frame with a ``league`` column. Season labels come from the
    canonical results frame when a match resolves; otherwise they are derived
    from the date (July starts a new season).

    ``match_id`` is reconstructed as ``{season}:{division}:{date}:{home}:{away}``
    with :data:`paperlab.soccer.DIVISIONS`, then resolved against ``matches``
    (and ``quotes`` as a second resort) on ``(league, date, home, away)`` when
    the direct key misses. The resolved share is reported in
    ``frame.attrs["match_rate"]`` (and ``match_rate_quotes``); unmatched
    predictions keep their derived id rather than being dropped, so the caller
    can see coverage fail rather than silently lose matches.

    ``alpha`` and ``half_life_days`` are forwarded to
    :func:`fit_poisson_state`; ``frame.attrs`` also carries ``matched``,
    ``predicted`` and ``match_rate_quotes``.
    """
    long = _stack_frames(rich_frames)
    columns = PROB_COLUMNS
    if long.empty:
        return _empty_prob_frame()
    long = _prepare(long)
    if long.empty:
        return _empty_prob_frame()
    long = long.reset_index(drop=True)

    explicit = "season" in long.columns
    derived = _season_labels(long["date"])
    long["season"] = (
        long["season"].astype(object).where(long["season"].notna(), derived)
        if explicit
        else derived
    )
    long["match_id"] = _derived_ids(long)

    reference = _reference_table(matches, quotes)
    resolved_ids, canonical_seasons = _resolve_ids(long, reference)
    long["match_id"] = resolved_ids
    long["season"] = canonical_seasons.where(canonical_seasons.notna(), long["season"])

    long["season"] = long["season"].astype(str)
    long = long.drop_duplicates("match_id", keep="first").reset_index(drop=True)
    if long.empty:
        return _empty_prob_frame()

    # Earlier seasons are training history only: they must stay in ``long`` so
    # the first predicted season has something to fit on.
    predictable = long[long["season"] >= start_season]
    if predictable.empty:
        return _empty_prob_frame()

    predictions: list[pd.DataFrame] = []
    for season in sorted(predictable["season"].unique()):
        season_rows = predictable[predictable["season"] == season].sort_values(
            ["date", "match_id"], kind="mergesort"
        )
        cutoff = season_rows["date"].min()
        train = long[long["date"] < cutoff]
        if len(train) < max(1, min_train_matches):
            if verbose:
                print(
                    f"skip football-model {season}: "
                    f"{len(train)} training matches < {min_train_matches}"
                )
            continue
        state = fit_poisson_state(
            train, cutoff, alpha=alpha, half_life_days=half_life_days
        )
        rows: list[dict[str, Any]] = []
        for row in season_rows.itertuples(index=False):
            p_home, p_draw, p_away = predict_state(
                state, row.home_team, row.away_team, row.date
            )
            rows.append(
                {
                    "match_id": row.match_id,
                    "season": season,
                    "league": row.league,
                    "p_home": p_home,
                    "p_draw": p_draw,
                    "p_away": p_away,
                    "model_version": state["version"],
                }
            )
        block = pd.DataFrame(rows, columns=columns)
        predictions.append(block)
        if verbose:
            print(
                f"football-model {season}: train={state['train_rows']} "
                f"cutoff={cutoff.date()} predicted={len(block)} rho={state['rho']:.2f}"
            )

    if not predictions:
        return _empty_prob_frame()
    frame = pd.concat(predictions, ignore_index=True).reset_index(drop=True)

    match_ids = _ids(matches)
    matched = frame["match_id"].isin(match_ids)
    frame.attrs["matched"] = int(matched.sum())
    frame.attrs["predicted"] = int(len(frame))
    frame.attrs["match_rate"] = (
        float(matched.mean()) if match_ids and len(frame) else None
    )
    quote_ids = _ids(quotes)
    frame.attrs["match_rate_quotes"] = (
        float(frame["match_id"].isin(quote_ids).mean())
        if quote_ids and len(frame)
        else None
    )
    if verbose:
        rates = [
            "n/a" if value is None else f"{value * 100:.1f}%"
            for value in (
                frame.attrs["match_rate"],
                frame.attrs["match_rate_quotes"],
            )
        ]
        print(
            f"football-model match rate: {frame.attrs['matched']}/"
            f"{frame.attrs['predicted']} against results ({rates[0]}), "
            f"{rates[1]} against quotes"
        )
    return frame


# --------------------------------------------------------------------------- #
# Strategy settlement
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# Scoreline-derived markets
# --------------------------------------------------------------------------- #

RATE_COLUMNS = [
    "match_id",
    "season",
    "league",
    "lam_home",
    "lam_away",
    "rho",
    "model_version",
]


def score_matrix(lam_home: float, lam_away: float, rho: float = 0.0) -> np.ndarray:
    """Public wrapper over the Dixon-Coles scoreline matrix."""
    return _score_matrix(float(lam_home), float(lam_away), float(rho))


def walk_forward_rates(
    rich_frames: Mapping[str, pd.DataFrame] | pd.DataFrame,
    quotes: pd.DataFrame | None,
    matches: pd.DataFrame | None,
    *,
    start_season: str = START_SEASON,
    min_train_matches: int = MIN_TRAIN_MATCHES,
    alpha: float = DEFAULT_ALPHA,
    half_life_days: float = HALF_LIFE_DAYS,
    by_league: bool = False,
    verbose: bool = False,
) -> pd.DataFrame:
    """Walk-forward expected goals per match, for pricing derived markets.

    Identical fitting discipline to :func:`walk_forward`: the state for a season
    is fitted only on matches strictly before that season's first date. The
    output carries ``lam_home``/``lam_away``/``rho`` so totals and handicap
    probabilities can be derived for whatever line the book quotes.

    ``by_league`` fits one state per league. That matters once the corpus spans
    divisions of very different quality: a shared intercept would otherwise
    compare a Championship attack against a Premier League defence.
    """
    long = _stack_frames(rich_frames)
    if long.empty:
        return pd.DataFrame(columns=RATE_COLUMNS)
    long = _prepare(long)
    if long.empty:
        return pd.DataFrame(columns=RATE_COLUMNS)
    long = long.reset_index(drop=True)
    explicit = "season" in long.columns
    derived = _season_labels(long["date"])
    long["season"] = (
        long["season"].astype(object).where(long["season"].notna(), derived)
        if explicit
        else derived
    )
    long["match_id"] = _derived_ids(long)
    reference = _reference_table(matches, quotes)
    resolved_ids, canonical_seasons = _resolve_ids(long, reference)
    long["match_id"] = resolved_ids
    long["season"] = canonical_seasons.where(canonical_seasons.notna(), long["season"])
    long["season"] = long["season"].astype(str)
    long = long.drop_duplicates("match_id", keep="first").reset_index(drop=True)

    predictable = long[long["season"] >= start_season]
    if predictable.empty:
        return pd.DataFrame(columns=RATE_COLUMNS)

    rows: list[dict[str, Any]] = []
    groups = (
        [(str(key), group) for key, group in predictable.groupby("league")]
        if by_league and "league" in predictable.columns
        else [(None, predictable)]
    )
    for league_key, league_rows in groups:
        for season in sorted(league_rows["season"].unique()):
            season_rows = league_rows[league_rows["season"] == season].sort_values(
                ["date", "match_id"], kind="mergesort"
            )
            cutoff = season_rows["date"].min()
            train = long[long["date"] < cutoff]
            if league_key is not None:
                train = train[train["league"] == league_key]
            if len(train) < max(1, min_train_matches):
                continue
            state = fit_poisson_state(
                train, cutoff, alpha=alpha, half_life_days=half_life_days
            )
            for row in season_rows.itertuples(index=False):
                rates = expected_goals(state, row.home_team, row.away_team, row.date)
                if rates is None:
                    continue
                lam_home, lam_away = rates
                rows.append(
                    {
                        "match_id": row.match_id,
                        "season": season,
                        "league": row.league,
                        "lam_home": float(lam_home),
                        "lam_away": float(lam_away),
                        "rho": float(state.get("rho") or 0.0),
                        "model_version": state["version"],
                    }
                )
            if verbose:
                print(
                    f"football-markets {league_key or 'pooled'} {season}: "
                    f"train={state['train_rows']} rated={len(rows)}"
                )
    return pd.DataFrame(rows, columns=RATE_COLUMNS)


def _normalise_probs(probs: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(probs, pd.DataFrame):
        raise TypeError("probs must be a pandas DataFrame")
    frame = probs.copy()
    if "match_id" not in frame.columns and frame.index.name == "match_id":
        frame = frame.reset_index()
    if "match_id" not in frame.columns:
        raise ValueError("probs must carry a match_id column or index")
    required = {"p_home", "p_draw", "p_away"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"probs missing columns: {sorted(missing)}")
    frame["match_id"] = frame["match_id"].astype(str)
    for column in required:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    values = frame[sorted(required)].to_numpy(dtype=float)
    usable = np.isfinite(values).all(axis=1) & (values >= 0.0).all(axis=1)
    frame = frame[usable].drop_duplicates("match_id", keep="first")
    return frame.reset_index(drop=True)


def run_model_strategy(
    quotes: pd.DataFrame,
    matches: pd.DataFrame | None,
    probs: pd.DataFrame,
    spec: StrategySpec,
) -> pd.DataFrame:
    """Settle ``spec`` on model probabilities instead of a sharp pre price.

    The rule is the price-selection harness with the decision input swapped:
    ``edge = p_model - 1/entry_odds`` for each outcome in the entry price band,
    the selection rule picks the top ``max_per_match`` candidates and each is bet
    only when ``edge > spec.edge_threshold``. ``entry_odds`` comes from
    ``spec.price_book`` exactly as in
    :func:`paperlab.football_eval.run_strategy`, and ``clv_prob`` is still
    ``sharp_close_prob - 1/entry_prob`` with the sharp close de-vigged from
    Pinnacle, so the closing-line column measures the model, not the book.

    The returned frame has :data:`paperlab.football_eval.BET_COLUMNS`.
    ``sharp_pre_prob`` carries the model probability that drove the decision;
    there is no sharp pre price in the edge. Matches without a Pinnacle close
    are skipped because ``clv_prob`` would be unmeasurable.
    """
    if not isinstance(spec, StrategySpec):
        raise TypeError("spec must be a StrategySpec")
    frame = _normalise_quotes(quotes)
    model = _normalise_probs(probs)
    if model.empty:
        return pd.DataFrame(columns=BET_COLUMNS)
    close_ref = fair_probabilities(
        frame, "ps", "close", method=spec.devig_method
    ).rename(columns={f"p_{outcome}": f"close_{outcome}" for outcome in OUTCOMES})
    entry = _entry_prices(frame, spec.price_book)
    if close_ref.empty or entry is None:
        return pd.DataFrame(columns=BET_COLUMNS)

    prices, books = entry
    available = [
        column for column in ("season", "league", "date") if column in frame.columns
    ]
    unique = frame.drop_duplicates("match_id")[["match_id", *available]].copy()
    for column in ("season", "league", "date"):
        if column not in unique.columns:
            unique[column] = None
    merged = (
        unique.merge(_match_outcomes(matches, frame), on="match_id", how="inner")
        .merge(close_ref.reset_index(), on="match_id", how="inner")
        .merge(
            model[["match_id", "p_home", "p_draw", "p_away"]],
            on="match_id",
            how="inner",
        )
        .merge(
            pd.concat([prices, books], axis=1).reset_index(),
            on="match_id",
            how="inner",
        )
    )
    if merged.empty:
        return pd.DataFrame(columns=BET_COLUMNS)

    rows: list[dict[str, Any]] = []
    for row in merged.itertuples(index=False):
        model_probs = (row.p_home, row.p_draw, row.p_away)
        sharp_close = (row.close_home, row.close_draw, row.close_away)
        if not all(math.isfinite(value) for value in model_probs + sharp_close):
            continue
        prices_row = (row.entry_home, row.entry_draw, row.entry_away)
        books_row = (row.book_home, row.book_draw, row.book_away)
        candidates: list[_Candidate] = []
        for index, outcome in enumerate(OUTCOMES):
            price = prices_row[index]
            if not math.isfinite(price) or price <= 1.0:
                continue
            if not (spec.min_price <= price <= spec.max_price):
                continue
            candidates.append(
                _Candidate(
                    index=index,
                    outcome=outcome,
                    price=float(price),
                    edge=float(model_probs[index]) - 1.0 / float(price),
                    book=str(books_row[index]),
                )
            )
        chosen = _ordered_candidates(candidates, spec.selection)[: spec.max_per_match]
        for candidate in chosen:
            if candidate.edge <= spec.edge_threshold:
                continue
            entry_prob = 1.0 / candidate.price
            won = candidate.outcome == row.outcome
            rows.append(
                {
                    "match_id": row.match_id,
                    "season": row.season,
                    "league": row.league,
                    "date": row.date,
                    "selection": candidate.outcome,
                    "entry_odds": candidate.price,
                    "entry_prob": entry_prob,
                    "sharp_pre_prob": float(model_probs[candidate.index]),
                    "sharp_close_prob": float(sharp_close[candidate.index]),
                    "clv_prob": float(sharp_close[candidate.index]) - entry_prob,
                    "won": won,
                    "profit": candidate.price - 1.0 if won else -1.0,
                    "book": candidate.book,
                    "strategy": spec.name,
                    "edge": candidate.edge,
                }
            )
    bets = pd.DataFrame(rows, columns=BET_COLUMNS)
    if bets.empty:
        return bets
    bets["date"] = pd.to_datetime(bets["date"], errors="coerce")
    for column in (
        "entry_odds",
        "entry_prob",
        "sharp_pre_prob",
        "sharp_close_prob",
        "clv_prob",
        "profit",
        "edge",
    ):
        bets[column] = bets[column].astype(float)
    bets["won"] = bets["won"].astype(bool)
    return bets.sort_values(
        ["date", "match_id"], kind="mergesort"
    ).reset_index(drop=True)
