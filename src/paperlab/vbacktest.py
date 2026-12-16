"""Historical, offline backtest of the live value-betting rule.

The live rule (:mod:`paperlab.valuebet`) bets a soft-book price when

    edge_live = p_fair * price - 1

clears the per-selection margin that book charges plus
:data:`paperlab.valuebet.DEFAULT_CUSHION`. ``p_fair`` is the proportional
de-vig of Pinnacle's own line and the margin is measured from the same book's
three prices as ``(overround / 3) - 1/3``. This module replays that rule on the
cached football-data.co.uk season files, deterministically and without touching
the network or the live database, so the pre-registration can point at a number
that exists before the live sample does.

The files carry a soft price before kick-off and Pinnacle's price twice:
pre-match (``PS*``) and closing (``PSC*``). That split is what the sections are
built to keep honest:

``same_timestamp``
    Soft price against Pinnacle's *pre-match* line. Both quotes exist at the
    same moment, so these are bets a bettor could actually have taken. This is
    the headline number: B365 at ``edge > 0`` is n ~ 11,982 and ROI ~ +0.12%,
    which is indistinguishable from zero and is the honest reading of the rule.
``live_rule``
    The rule as implemented, threshold included: it must beat the book's own
    measured per-side margin plus a one-point cushion.
``held_out``
    The same rule restricted to seasons tagged ``2122`` and later, the part of
    the sample a live deployment would face, with a per-season breakdown.
``clv_price``
    Closing-line value of the live-rule selections: whether the entry price
    beat Pinnacle's de-vigged close, in both the price view
    ``(1 / p_close) / entry_price - 1`` and the probability view
    ``p_close - 1 / entry_price``.
``lookahead``
    **[LOOK-AHEAD: uses the future closing line]** The same bets judged
    against Pinnacle's *closing* line instead of its pre-match line. This is
    the section that shows a large positive ROI (B365 at ``edge > 0``: +4.5%)
    and it is not tradeable: the closing line did not exist when the soft price
    was available. It is computed only as a control for how much of the apparent
    edge is information the bettor could not have had, and the summary marks it
    explicitly so it can never be quoted as a result.
``movement``
    Whether the closing move itself is forecastable from public information.
    ``p_close - p_open`` is regressed with ridge on
    ``[p_open, soft_implied - p_open, log(p_open), p_open ** 2]``, fitted on
    seasons up to ``2223`` and scored on the rest; the realised ROI of betting
    the test-season selections where the predicted close beats the soft price
    says whether the fit is worth anything. ``soft_implied`` and the settled
    price are Bet365's and no other book's: line shopping is out of scope, so
    the section must not assume the best price across books.

Every ROI is the mean flat-stake profit (a win pays ``price``, a loss ``-1``)
and always comes with a t statistic of the same profit series. A group with
fewer than :data:`MIN_SAMPLE` bets is omitted rather than reported, and every
omitted book or group is recorded in ``frame.attrs["skipped"]`` and counted in
the summary header, so nothing disappears silently. A book whose columns are
absent from the season files is simply omitted; no code path depends on a
particular book being present.

Each book appears once per outcome and once more as ``selection="ALL"``, which
pools home, draw and away into one flat-stake series. The pooled row is what the
pre-registration quotes, because no single outcome has enough bets at the higher
thresholds to stand on its own, and it is the row that reproduces the headline
figures above.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

#: Soft books and their football-data column prefix. A season file that does
#: not publish a book contributes NaN prices for it, and the book is omitted
#: from the results rather than dropped from the universe.
SOFT_BOOKS: dict[str, str] = {
    "b365": "B365",
    "bw": "BW",
    "iw": "IW",
    "lb": "LB",
    "vc": "VC",
    "wh": "WH",
}

SELECTIONS = ("H", "D", "A")

#: Row label for a book's aggregate across the three outcomes. Every selection
#: row is a flat stake on that outcome; the ``ALL`` row pools the three and is
#: the figure the pre-registration quotes, because no single outcome has enough
#: bets at the higher thresholds to be read on its own.
AGGREGATE_SELECTION = "ALL"

#: The book used by the movement section. Line shopping is out of scope for
#: this project, so both the price feature and the realised bet use one book:
#: Bet365, the only book published for every season in the cache. Falling back
#: to the best price across books would quietly assume a capability the rule
#: does not have.
MOVEMENT_BOOK = "b365"

#: Pinnacle pre-match (``PS*``) and closing (``PSC*``) columns, source name
#: first and canonical frame name second. The pre-match line is the only sharp
#: reference that coexists with the soft price; the closing line is used for
#: CLV and for the deliberately leaky control section.
SHARP_OPEN_SOURCE = ("PSH", "PSD", "PSA")
SHARP_CLOSE_SOURCE = ("PSCH", "PSCD", "PSCA")
SHARP_OPEN_COLUMNS = ("ps_h", "ps_d", "ps_a")
SHARP_CLOSE_COLUMNS = ("psc_h", "psc_d", "psc_a")

#: Minimum bets in a reported group. Below this the t statistic is noise and
#: the row is dropped; the dropped groups are recorded in ``attrs["skipped"]``.
MIN_SAMPLE = 50

#: The same cushion the live rule adds to the measured per-side margin.
CUSHION = 0.01

#: Edges tested in the same-timestamp and look-ahead sections. ``0.0`` is
#: ``edge > 0``; the higher thresholds show how fast the sample collapses when
#: the pricing error has to be large.
EDGE_THRESHOLDS = (0.0, 0.02, 0.04)

#: Seasons tagged at or above this are the held-out slice. Tags sort
#: lexicographically as four digits, but the comparison is on the integer.
HELD_OUT_FROM = 2122

#: Last season used to fit the movement model; everything later is the test.
TRAIN_UNTIL = 2223

#: Ridge penalty on standardised features, so``alpha`` means the same thing
#: across the four terms.
RIDGE_ALPHA = 1.0

MATCH_COLUMNS = [
    "season",
    "division",
    "date",
    "home_team",
    "away_team",
    "ftr",
    *(
        [
            f"{book}_{selection.lower()}"
            for book in SOFT_BOOKS
            for selection in SELECTIONS
        ]
        + list(SHARP_OPEN_COLUMNS)
        + list(SHARP_CLOSE_COLUMNS)
    ),
]

SAME_TIMESTAMP_COLUMNS = ["book", "selection", "threshold", "n", "roi", "t"]
LIVE_RULE_COLUMNS = ["book", "selection", "n", "roi", "t"]
HELD_OUT_COLUMNS = ["book", "selection", "n", "roi", "t", "season"]
CLV_COLUMNS = ["book", "selection", "n", "clv", "t", "clv_prob"]
LOOKAHEAD_COLUMNS = ["book", "selection", "threshold", "n", "roi", "t"]
MOVEMENT_COLUMNS = [
    "selection",
    "n_train",
    "n_test",
    "R2_train",
    "R2_test",
    "n",
    "roi",
    "t",
]

#: Rendering order of the sections; the CLI and the pre-registration quote the
#: same order.
SECTION_ORDER = (
    "same_timestamp",
    "live_rule",
    "held_out",
    "clv_price",
    "lookahead",
    "movement",
)

SECTION_TITLES = {
    "same_timestamp": (
        "soft price vs Pinnacle pre-match, same moment, flat 1u settled at price"
    ),
    "live_rule": (
        "live rule: edge must beat the book's own per-side margin + 0.01"
    ),
    "held_out": "live rule on seasons 2122 and later",
    "clv_price": "closing-line value of the live-rule selections vs Pinnacle close",
    "lookahead": (
        "[LOOK-AHEAD: uses the future closing line] "
        "soft price vs Pinnacle close, NOT tradeable"
    ),
    "movement": (
        f"ridge forecast of p_close - p_open at {MOVEMENT_BOOK}, "
        "fit <= 2223, scored after"
    ),
}

_TEXT_COLUMNS = {"book", "selection", "season"}
_COUNT_COLUMNS = {"n", "n_train", "n_test"}
_PERCENT_COLUMNS = {"roi", "clv", "clv_prob"}

_SEASON_RE = re.compile(r"_(\d{4})$")


def _read_csv(path: Path) -> pd.DataFrame | None:
    """Read one season file, retrying as latin-1 when it is not valid UTF-8.

    Two cached files carry a stray non-breaking space that breaks UTF-8
    decoding; the affected cell is a match-stat count, so latin-1 loses
    nothing that this module reads.
    """
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, encoding=encoding)
        except UnicodeDecodeError:
            continue
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the load
            print(f"skip football file {path.name}: {error}")
            return None
    print(f"skip football file {path.name}: undecodable")
    return None


def _season_tag(path: Path) -> str | None:
    """``epl_2627.csv`` -> ``2627``."""
    match = _SEASON_RE.search(path.stem)
    return match.group(1) if match else None


def _parse_dates(values: Any) -> pd.Series:
    parsed = pd.to_datetime(
        values, dayfirst=True, errors="coerce", format="mixed"
    )
    return parsed.astype("datetime64[ns]")


def _price(raw: pd.DataFrame, column: str) -> pd.Series:
    """One price column as float, with values that are not a price as NaN."""
    if column not in raw.columns:
        return pd.Series(np.nan, index=raw.index, dtype="float64")
    values = pd.to_numeric(raw[column], errors="coerce").astype("float64")
    # A quoted 1.00 (or 0) is a placeholder, never a settleable price.
    return values.where(values > 1.0)


def _prepare_season(raw: pd.DataFrame, season: str) -> pd.DataFrame | None:
    """One season file as canonical rows; ``None`` when it cannot be used."""
    required = {"Date", "HomeTeam", "AwayTeam", "FTR"}
    if not required.issubset(raw.columns):
        return None
    block = pd.DataFrame(
        {
            "season": pd.Series(season, index=raw.index, dtype="object"),
            "date": _parse_dates(raw["Date"]),
            "home_team": raw["HomeTeam"].fillna("").astype(str).str.strip(),
            "away_team": raw["AwayTeam"].fillna("").astype(str).str.strip(),
            "ftr": raw["FTR"].fillna("").astype(str).str.strip().str.upper(),
        }
    )
    block["division"] = (
        raw["Div"].fillna("").astype(str).str.strip()
        if "Div" in raw.columns
        else ""
    )
    # Only settled matches can be scored. An abandoned or future fixture may
    # still carry prices, but there is no outcome to settle the bet against.
    block = block[block["ftr"].isin(SELECTIONS)]
    if block.empty:
        return None
    for book, prefix in SOFT_BOOKS.items():
        for selection in SELECTIONS:
            block[f"{book}_{selection.lower()}"] = _price(
                raw.loc[block.index], f"{prefix}{selection}"
            )
    for source, columns in (
        (SHARP_OPEN_SOURCE, SHARP_OPEN_COLUMNS),
        (SHARP_CLOSE_SOURCE, SHARP_CLOSE_COLUMNS),
    ):
        for source_column, column in zip(source, columns):
            block[column] = _price(raw.loc[block.index], source_column)
    return block


def _empty_matches() -> pd.DataFrame:
    frame = pd.DataFrame(
        {column: pd.Series(dtype="object") for column in MATCH_COLUMNS}
    )
    frame["date"] = pd.Series(dtype="datetime64[ns]")
    for column in MATCH_COLUMNS:
        if column in ("season", "division", "home_team", "away_team", "ftr"):
            continue
        if column != "date":
            frame[column] = pd.Series(dtype="float64")
    return frame


def load_matches(root: Path) -> pd.DataFrame:
    """Every cached season file as one frame of settled matches.

    Files are read from ``root/data/raw/football``. A row is kept only when
    ``FTR`` is one of ``H``, ``D``, ``A``; the season tag comes from the file
    name, and rows with no parseable date are dropped because a bet with no
    kick-off date cannot be ordered against a price. Every price column is
    numeric, with a missing column or a non-price quote (``<= 1``) as NaN, so a
    book that does not appear in a season is simply absent for those rows.

    ``frame.attrs["stats"]`` records how many files and rows survived and which
    files were skipped, so a shrink in the sample is visible rather than silent.
    """
    root = Path(root)
    directory = root / "data" / "raw" / "football"
    blocks: list[pd.DataFrame] = []
    skipped: list[str] = []
    for path in sorted(directory.glob("*.csv")):
        tag = _season_tag(path)
        if tag is None:
            skipped.append(path.name)
            continue
        raw = _read_csv(path)
        if raw is None:
            skipped.append(path.name)
            continue
        block = _prepare_season(raw, tag)
        if block is None:
            skipped.append(path.name)
            continue
        blocks.append(block)
    if not blocks:
        frame = _empty_matches()
        frame.attrs["stats"] = {
            "files": 0,
            "skipped_files": skipped,
            "rows": 0,
            "seasons": [],
        }
        return frame
    frame = pd.concat(blocks, ignore_index=True)
    frame = frame.reindex(columns=MATCH_COLUMNS)
    frame = frame.dropna(subset=["date"])
    frame = frame.sort_values(
        ["date", "season", "division", "home_team", "away_team"], kind="stable"
    ).reset_index(drop=True)
    for column in MATCH_COLUMNS:
        if column in ("season", "division", "home_team", "away_team", "ftr"):
            frame[column] = frame[column].astype("object")
        elif column != "date":
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(
                "float64"
            )
    frame.attrs["stats"] = {
        "files": len(blocks) + len(skipped),
        "skipped_files": skipped,
        "rows": int(len(frame)),
        "seasons": sorted(frame["season"].dropna().unique().tolist()),
    }
    return frame


def _matrix(frame: pd.DataFrame, columns: Sequence[str]) -> np.ndarray:
    """The three named columns as an ``(n, 3)`` float array, NaN when absent."""
    arrays = [
        pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float)
        if column in frame.columns
        else np.full(len(frame), np.nan)
        for column in columns
    ]
    if not arrays:
        return np.empty((len(frame), 0))
    return np.column_stack(arrays)


def _probabilities(prices: np.ndarray) -> np.ndarray:
    """Proportional de-vig per row; a row without three usable prices is NaN.

    The proportional method is the one the live rule is measured against, so
    the replay uses it too; a different de-vig would move the comparison, not
    the code.
    """
    values = np.where(np.isfinite(prices) & (prices > 1.0), prices, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        inverse = 1.0 / values
        total = np.nansum(inverse, axis=1)
    usable = np.isfinite(values).all(axis=1) & np.isfinite(total) & (total > 0)
    result = np.full(values.shape, np.nan)
    result[usable] = inverse[usable] / total[usable, None]
    return result


def _won(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    """Boolean win indicator per selection, from the settled result."""
    if "ftr" in frame.columns:
        ftr = frame["ftr"].astype(str).to_numpy()
    else:
        ftr = np.array([])
    return {selection: ftr == selection for selection in SELECTIONS}


def _profit(price: np.ndarray, won: np.ndarray) -> np.ndarray:
    """Flat-stake profit: a win pays ``price - 1``, a loss ``-1``."""
    return np.where(won, price, 0.0) - 1.0


def _mean_t(values: np.ndarray) -> tuple[float, float]:
    """Mean and its t statistic; ``NaN`` when a t cannot be formed."""
    if values.size == 0:
        return math.nan, math.nan
    mean = float(values.mean())
    if values.size < 2:
        return mean, math.nan
    deviation = float(values.std(ddof=1))
    if not math.isfinite(deviation) or deviation == 0.0:
        return mean, math.nan
    return mean, mean / (deviation / math.sqrt(values.size))


def _frame(
    rows: list[dict[str, Any]],
    columns: list[str],
    skipped: list[str] | None = None,
) -> pd.DataFrame:
    """Rows as a typed frame; the omitted groups ride along in ``attrs``."""
    frame = pd.DataFrame(rows, columns=columns)
    for column in columns:
        if column in _TEXT_COLUMNS:
            frame[column] = frame[column].astype("object")
        elif column in _COUNT_COLUMNS:
            frame[column] = pd.to_numeric(
                frame[column], errors="coerce"
            ).astype("Int64")
        else:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(
                "float64"
            )
    frame.attrs["skipped"] = list(skipped or [])
    return frame


def _label(book: str, selection: str, threshold: Any = None, n: int = 0) -> str:
    text = f"{book} {selection}"
    if threshold is not None:
        text += f" edge>{float(threshold):.2f}"
    return f"{text} n={int(n)}"


def _threshold_rows(
    matches: pd.DataFrame,
    reference: np.ndarray,
    min_sample: int,
) -> list[dict[str, Any]]:
    """ROI at each :data:`EDGE_THRESHOLDS` against a given sharp reference.

    Shared by ``same_timestamp`` (reference: Pinnacle pre-match) and
    ``lookahead`` (reference: Pinnacle close). The arithmetic is identical on
    purpose; the only difference is the information the reference carries.
    """
    rows: list[dict[str, Any]] = []
    won = _won(matches)
    for book in SOFT_BOOKS:
        prices = _matrix(
            matches, [f"{book}_{selection.lower()}" for selection in SELECTIONS]
        )
        if prices.size == 0 or not np.isfinite(prices).any():
            continue
        bets: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        for index, selection in enumerate(SELECTIONS):
            price = prices[:, index]
            usable = np.isfinite(price) & np.isfinite(reference[:, index])
            edge = reference[:, index] - 1.0 / price
            bets[selection] = (usable, edge, _profit(price, won[selection]))
        bets[AGGREGATE_SELECTION] = (
            np.concatenate([bets[selection][0] for selection in SELECTIONS]),
            np.concatenate([bets[selection][1] for selection in SELECTIONS]),
            np.concatenate([bets[selection][2] for selection in SELECTIONS]),
        )
        for selection in (*SELECTIONS, AGGREGATE_SELECTION):
            usable, edge, profit = bets[selection]
            if not usable.any():
                continue
            for threshold in EDGE_THRESHOLDS:
                mask = usable & (edge > threshold)
                values = profit[mask]
                if values.size < min_sample:
                    if values.size:
                        rows.append(
                            {
                                "book": book,
                                "selection": selection,
                                "threshold": float(threshold),
                                "n": int(values.size),
                                "roi": math.nan,
                                "t": math.nan,
                                "_skipped": True,
                            }
                        )
                    continue
                roi, t = _mean_t(values)
                rows.append(
                    {
                        "book": book,
                        "selection": selection,
                        "threshold": float(threshold),
                        "n": int(values.size),
                        "roi": roi,
                        "t": t,
                    }
                )
    return rows


def _split_skipped(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Separate reported rows from labels of groups that were too small."""
    reported: list[dict[str, Any]] = []
    skipped: list[str] = []
    for row in rows:
        if row.pop("_skipped", False):
            skipped.append(
                _label(
                    str(row["book"]),
                    str(row["selection"]),
                    row.get("threshold"),
                    int(row.get("n") or 0),
                )
            )
        else:
            reported.append(row)
    return reported, skipped


def _same_timestamp(matches: pd.DataFrame, min_sample: int) -> pd.DataFrame:
    """Soft price against Pinnacle's *pre-match* line, at three thresholds."""
    reference = _probabilities(_matrix(matches, SHARP_OPEN_COLUMNS))
    rows = _threshold_rows(matches, reference, min_sample)
    reported, skipped = _split_skipped(rows)
    return _frame(reported, SAME_TIMESTAMP_COLUMNS, skipped)


def _live_rule_rows(
    matches: pd.DataFrame,
    min_sample: int,
    season: str | None = None,
) -> list[dict[str, Any]]:
    """The live rule per book and selection, threshold included.

    The threshold is row-specific: ``(overround / 3) - 1/3 + 0.01`` from the
    same book's three prices, because the margin a book charges is what the
    edge has to beat and it differs by book and by season.
    """
    p_fair = _probabilities(_matrix(matches, SHARP_OPEN_COLUMNS))
    won = _won(matches)
    rows: list[dict[str, Any]] = []
    for book in SOFT_BOOKS:
        prices = _matrix(
            matches, [f"{book}_{selection.lower()}" for selection in SELECTIONS]
        )
        if prices.size == 0 or not np.isfinite(prices).any():
            continue
        # The margin is only measurable when all three prices exist; a partial
        # three-way market has no overround to measure.
        own = (prices > 1.0).all(axis=1) & np.isfinite(prices).all(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            overround = (1.0 / prices).sum(axis=1)
        threshold = overround / 3.0 - 1.0 / 3.0 + CUSHION
        picks: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for index, selection in enumerate(SELECTIONS):
            price = prices[:, index]
            usable = own & np.isfinite(p_fair[:, index]) & np.isfinite(price)
            edge = p_fair[:, index] * price - 1.0
            picks[selection] = (
                _profit(price, won[selection]),
                usable & (edge > threshold),
            )
        for selection in (*SELECTIONS, AGGREGATE_SELECTION):
            if selection == AGGREGATE_SELECTION:
                values = np.concatenate(
                    [
                        picks[outcome][0][picks[outcome][1]]
                        for outcome in SELECTIONS
                    ]
                )
            else:
                values = picks[selection][0][picks[selection][1]]
            row: dict[str, Any] = {"book": book, "selection": selection}
            if values.size < min_sample:
                if values.size:
                    row.update(
                        {"n": int(values.size), "roi": math.nan, "t": math.nan}
                    )
                    row["_skipped"] = True
                else:
                    continue
            else:
                roi, t = _mean_t(values)
                row.update({"n": int(values.size), "roi": roi, "t": t})
            if season is not None:
                row["season"] = season
            rows.append(row)
    return rows


def _live_rule(matches: pd.DataFrame, min_sample: int) -> pd.DataFrame:
    rows = _live_rule_rows(matches, min_sample)
    reported, skipped = _split_skipped(rows)
    return _frame(reported, LIVE_RULE_COLUMNS, skipped)


def _held_out(matches: pd.DataFrame, min_sample: int) -> pd.DataFrame:
    """The live rule on seasons tagged ``2122`` and later, with a breakdown."""
    tags = pd.to_numeric(matches.get("season"), errors="coerce")
    subset = matches[tags >= HELD_OUT_FROM]
    rows = _live_rule_rows(subset, min_sample, season="all")
    for season, block in subset.groupby("season", sort=True):
        rows.extend(_live_rule_rows(block, min_sample, season=str(season)))
    reported, skipped = _split_skipped(rows)
    return _frame(reported, HELD_OUT_COLUMNS, skipped)


def _clv_price(matches: pd.DataFrame, min_sample: int) -> pd.DataFrame:
    """Closing-line value of the live-rule selections.

    ``clv`` is the price view ``(1 / p_close) / entry_price - 1``: positive
    means the entry price was better than the sharp closing price, which is the
    conventional evidence of a real edge. ``clv_prob`` is the same comparison
    in probability points, ``p_close - 1 / entry_price``.
    """
    p_fair = _probabilities(_matrix(matches, SHARP_OPEN_COLUMNS))
    p_close = _probabilities(_matrix(matches, SHARP_CLOSE_COLUMNS))
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for book in SOFT_BOOKS:
        prices = _matrix(
            matches, [f"{book}_{selection.lower()}" for selection in SELECTIONS]
        )
        if prices.size == 0 or not np.isfinite(prices).any():
            continue
        own = (prices > 1.0).all(axis=1) & np.isfinite(prices).all(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            overround = (1.0 / prices).sum(axis=1)
        threshold = overround / 3.0 - 1.0 / 3.0 + CUSHION
        clv_by_selection: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        clv_prob_by_selection: dict[str, np.ndarray] = {}
        for index, selection in enumerate(SELECTIONS):
            price = prices[:, index]
            usable = own & np.isfinite(p_fair[:, index]) & np.isfinite(price)
            edge = p_fair[:, index] * price - 1.0
            live = usable & (edge > threshold)
            closing = p_close[:, index]
            with np.errstate(divide="ignore", invalid="ignore"):
                clv = (1.0 / closing) / price - 1.0
                clv_prob = closing - 1.0 / price
            mask = live & np.isfinite(clv) & np.isfinite(clv_prob)
            clv_by_selection[selection] = (clv, mask)
            clv_prob_by_selection[selection] = clv_prob
        for selection in (*SELECTIONS, AGGREGATE_SELECTION):
            if selection == AGGREGATE_SELECTION:
                values = np.concatenate(
                    [
                        clv_by_selection[outcome][0][clv_by_selection[outcome][1]]
                        for outcome in SELECTIONS
                    ]
                )
                mask = None
            else:
                clv, mask = clv_by_selection[selection]
                values = clv[mask]
            if values.size < min_sample:
                if values.size:
                    skipped.append(_label(book, selection, None, values.size))
                continue
            mean_clv, t = _mean_t(values)
            if mask is None:
                clv_prob = np.concatenate(
                    [
                        clv_prob_by_selection[outcome][clv_by_selection[outcome][1]]
                        for outcome in SELECTIONS
                    ]
                )
            else:
                clv_prob = clv_prob_by_selection[selection][mask]
            rows.append(
                {
                    "book": book,
                    "selection": selection,
                    "n": int(values.size),
                    "clv": mean_clv,
                    "t": t,
                    "clv_prob": float(clv_prob.mean()),
                }
            )
    return _frame(rows, CLV_COLUMNS, skipped)


def _lookahead(matches: pd.DataFrame, min_sample: int) -> pd.DataFrame:
    """The leaky control: soft price judged against Pinnacle's CLOSING line.

    Read the docstring, not the ROI. This section uses a price that was not
    available when the bet would have been placed, so its positive ROI is an
    upper bound on how much a perfect forecast of the closing line would have
    paid, not a strategy. It exists to prove the same-timestamp section is not
    accidentally leaky: if the two agreed, the soft price would already contain
    the closing information.
    """
    reference = _probabilities(_matrix(matches, SHARP_CLOSE_COLUMNS))
    rows = _threshold_rows(matches, reference, min_sample)
    reported, skipped = _split_skipped(rows)
    return _frame(reported, LOOKAHEAD_COLUMNS, skipped)


def _movement(matches: pd.DataFrame, min_sample: int) -> pd.DataFrame:
    """Whether the closing move is forecastable out of sample, at Bet365.

    Line shopping is out of scope, so everything here is priced at
    :data:`MOVEMENT_BOOK` and at no other book: the feature
    ``soft_implied - p_open`` is how far Bet365 sits from Pinnacle's fair
    probability, and the realised bets settle at Bet365's price. Using the best
    price across books would assume a capability the rule does not have.

    Features are otherwise public at entry: the pre-match fair probability and
    two transforms that let the fit bend. The model is standardised before the
    ridge penalty so one ``alpha`` applies evenly, then fitted on seasons up to
    :data:`TRAIN_UNTIL` and scored on the rest. The ROI is the realised return
    of betting the test-season selections whose predicted close beats the
    Bet365 price, so a high ``R2_test`` that does not survive the price is
    reported as exactly that.
    """
    p_open = _probabilities(_matrix(matches, SHARP_OPEN_COLUMNS))
    p_close = _probabilities(_matrix(matches, SHARP_CLOSE_COLUMNS))
    won = _won(matches)
    tags = pd.to_numeric(
        matches["season"] if "season" in matches.columns else pd.Series(dtype=float),
        errors="coerce",
    ).to_numpy(dtype=float)
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for index, selection in enumerate(SELECTIONS):
        price_all = _matrix(
            matches, [f"{MOVEMENT_BOOK}_{selection.lower()}"]
        )[:, 0]
        opening = p_open[:, index]
        closing = p_close[:, index]
        with np.errstate(divide="ignore", invalid="ignore"):
            soft_implied = 1.0 / price_all
        valid = (
            np.isfinite(opening)
            & (opening > 0.0)
            & np.isfinite(closing)
            & np.isfinite(price_all)
        )
        features = np.column_stack(
            [
                opening,
                soft_implied - opening,
                np.log(opening),
                opening**2,
            ]
        )
        train = valid & (tags <= TRAIN_UNTIL)
        test = valid & (tags > TRAIN_UNTIL)
        if train.sum() < 2 or test.sum() < 2:
            skipped.append(
                f"{selection} train={int(train.sum())} test={int(test.sum())}"
            )
            continue
        delta = closing - opening
        model = Pipeline(
            [
                ("scale", StandardScaler()),
                ("ridge", Ridge(alpha=RIDGE_ALPHA)),
            ]
        )
        model.fit(features[train], delta[train])
        predicted = opening[test] + model.predict(features[test])
        price = price_all[test]
        with np.errstate(divide="ignore", invalid="ignore"):
            predicted_edge = predicted - 1.0 / price
        mask = np.isfinite(predicted_edge) & (predicted_edge > 0.0)
        values = _profit(price, won[selection][test])[mask]
        if values.size < min_sample:
            if values.size:
                skipped.append(f"{selection} bets n={values.size}")
            continue
        roi, t = _mean_t(values)
        rows.append(
            {
                "selection": selection,
                "n_train": int(train.sum()),
                "n_test": int(test.sum()),
                "R2_train": float(model.score(features[train], delta[train])),
                "R2_test": float(model.score(features[test], delta[test])),
                "n": int(values.size),
                "roi": roi,
                "t": t,
            }
        )
    return _frame(rows, MOVEMENT_COLUMNS, skipped)


def run_backtest(
    root: Path, *, min_sample: int = MIN_SAMPLE
) -> dict[str, pd.DataFrame]:
    """Replay the value rule on the cached season files under ``root``.

    Returns one tidy frame per section, in :data:`SECTION_ORDER`; the keys are
    the section names and each frame carries ``attrs["skipped"]`` naming the
    groups that were too small to report. ``min_sample`` exists so a test can
    exercise a handful of hand-written matches; at its default every reported
    row has at least :data:`MIN_SAMPLE` bets behind it.
    """
    matches = load_matches(root)
    sections = {
        "same_timestamp": _same_timestamp(matches, min_sample),
        "live_rule": _live_rule(matches, min_sample),
        "held_out": _held_out(matches, min_sample),
        "clv_price": _clv_price(matches, min_sample),
        "lookahead": _lookahead(matches, min_sample),
        "movement": _movement(matches, min_sample),
    }
    for frame in sections.values():
        frame.attrs["min_sample"] = int(min_sample)
    return sections


def _cell(column: str, value: Any) -> str:
    """One formatted table cell; missing numbers render as ``n/a``."""
    if column in _TEXT_COLUMNS:
        return "" if value is None or pd.isna(value) else str(value)
    if value is None or pd.isna(value):
        return "n/a"
    if column in _COUNT_COLUMNS:
        return str(int(value))
    if column in _PERCENT_COLUMNS:
        return f"{float(value) * 100:+.3f}%"
    if column in {"R2_train", "R2_test"}:
        return f"{float(value):+.4f}"
    if column == "threshold":
        return f"{float(value):.2f}"
    return f"{float(value):+.2f}"


def _table(frame: pd.DataFrame) -> list[str]:
    """Fixed-width header plus one line per row."""
    columns = list(frame.columns)
    body = [
        [_cell(column, row[column]) for column in columns]
        for _, row in frame.iterrows()
    ]
    widths = [
        max([len(column), *(len(line[position]) for line in body)])
        for position, column in enumerate(columns)
    ]

    def render(cells: list[str]) -> str:
        parts = []
        for position, cell in enumerate(cells):
            width = widths[position]
            parts.append(
                cell.ljust(width)
                if columns[position] in _TEXT_COLUMNS
                else cell.rjust(width)
            )
        return "  ".join(parts)

    return [render(columns).rstrip(), *[render(line).rstrip() for line in body]]


def summary_lines(payload: Mapping[str, pd.DataFrame]) -> list[str]:
    """Plain-text rendering: a header per section and one line per row.

    The header counts the omitted groups so a reader can tell a section that is
    small because there were few bets from one that is small because the
    sample guard removed them. The ``lookahead`` header carries the
    ``[LOOK-AHEAD: uses the future closing line]`` marker in every rendering.
    """
    lines: list[str] = []
    for key in SECTION_ORDER:
        frame = payload.get(key)
        if not isinstance(frame, pd.DataFrame):
            frame = pd.DataFrame()
        skipped = len((getattr(frame, "attrs", {}) or {}).get("skipped", []) or [])
        minimum = int(
            (getattr(frame, "attrs", {}) or {}).get("min_sample", MIN_SAMPLE)
        )
        note = f"{len(frame)} rows"
        if skipped:
            note += f", {skipped} groups with n<{minimum} omitted"
        lines.append(f"== {key} :: {SECTION_TITLES[key]} ({note}) ==")
        if frame.empty:
            lines.append("   no group reached the minimum sample")
        else:
            lines.extend(_table(frame))
        lines.append("")
    return lines
