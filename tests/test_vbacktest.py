"""Tests for the historical replay of the value rule.

Everything here runs on hand-written season files under ``tmp_path``: the real
cache in ``data/raw/football`` is evidence, not a fixture, and a test that
depends on it would break the moment a season is added.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from paperlab.vbacktest import (
    AGGREGATE_SELECTION,
    SECTION_ORDER,
    load_matches,
    run_backtest,
    summary_lines,
)

COLUMNS = [
    "Div",
    "Date",
    "HomeTeam",
    "AwayTeam",
    "FTR",
    "B365H",
    "B365D",
    "B365A",
    "PSH",
    "PSD",
    "PSA",
    "PSCH",
    "PSCD",
    "PSCA",
]

EXPECTED_COLUMNS = {
    "same_timestamp": ["book", "selection", "threshold", "n", "roi", "t"],
    "live_rule": ["book", "selection", "n", "roi", "t"],
    "held_out": ["book", "selection", "n", "roi", "t", "season"],
    "clv_price": ["book", "selection", "n", "clv", "t", "clv_prob"],
    "lookahead": ["book", "selection", "threshold", "n", "roi", "t"],
    "movement": [
        "selection",
        "n_train",
        "n_test",
        "R2_train",
        "R2_test",
        "n",
        "roi",
        "t",
    ],
}

# One match with Pinnacle at a zero overround and B365 pricing home above the
# fair price. Only the home selection clears ``edge > 0``, so the group holds a
# single bet and the ROI is exactly ``B365H - 1``.
CRAFTED = {
    "b365": (2.10, 3.60, 3.60),
    "ps": (2.00, 4.00, 4.00),
    "psc": (2.05, 3.80, 3.80),
}


def _row(
    date: str,
    *,
    ftr: str = "H",
    b365: tuple[float, float, float] = CRAFTED["b365"],
    ps: tuple[float, float, float] = CRAFTED["ps"],
    psc: tuple[float, float, float] = CRAFTED["psc"],
    home: str = "Home",
    away: str = "Away",
) -> dict[str, object]:
    return {
        "Div": "E0",
        "Date": date,
        "HomeTeam": home,
        "AwayTeam": away,
        "FTR": ftr,
        "B365H": b365[0],
        "B365D": b365[1],
        "B365A": b365[2],
        "PSH": ps[0],
        "PSD": ps[1],
        "PSA": ps[2],
        "PSCH": psc[0],
        "PSCD": psc[1],
        "PSCA": psc[2],
    }


def _write(
    root: Path,
    name: str,
    rows: list[dict[str, object]],
    columns: list[str] | None = None,
) -> None:
    directory = root / "data" / "raw" / "football"
    directory.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=columns or COLUMNS).to_csv(
        directory / name, index=False
    )


def _varied(start: int, ftr: str = "H") -> dict[str, object]:
    """A match whose prices differ row to row, so the fit has something to fit."""
    shift = start * 0.05
    return _row(
        f"{start + 1:02d}/08/2024",
        ftr=ftr,
        b365=(1.80 + shift, 3.80 - shift, 4.60 - shift),
        ps=(1.90 + shift, 3.60, 4.20 - shift),
        psc=(1.85 + shift, 3.70, 4.30 - shift),
    )


def test_load_matches_reads_season_tag_and_keeps_only_settled(tmp_path: Path) -> None:
    rows = [
        _row("01/08/2024", ftr="H"),
        _row("02/08/2024", ftr="D"),
        _row("03/08/2024", ftr="A"),
        _row("04/08/2024", ftr=""),  # abandoned or future: no outcome
        _row("not a date", ftr="H"),  # no usable kick-off
    ]
    _write(tmp_path, "epl_2425.csv", rows)

    matches = load_matches(tmp_path)

    assert len(matches) == 3
    assert set(matches["season"]) == {"2425"}
    assert list(matches["ftr"]) == ["H", "D", "A"]
    assert matches["date"].notna().all()
    assert str(matches["date"].dtype) == "datetime64[ns]"
    assert matches.loc[0, "b365_h"] == pytest.approx(2.10)
    assert matches["b365_h"].dtype == "float64"
    # A book the file does not publish is present as NaN, not a missing column.
    assert "bw_h" in matches.columns
    assert matches["bw_h"].isna().all()
    assert matches.attrs["stats"]["files"] == 1


def test_run_backtest_returns_every_section_with_its_columns(tmp_path: Path) -> None:
    _write(tmp_path, "epl_1516.csv", [_varied(0), _varied(1, "D"), _varied(2, "A")])
    _write(tmp_path, "epl_2122.csv", [_varied(3), _varied(4, "A")])
    _write(tmp_path, "epl_2324.csv", [_varied(5), _varied(6, "D")])

    payload = run_backtest(tmp_path, min_sample=1)

    assert list(payload) == list(SECTION_ORDER)
    for key, columns in EXPECTED_COLUMNS.items():
        assert list(payload[key].columns) == columns, key
        assert not payload[key].empty, key
    # A file without the other soft books must not invent or drop a book.
    assert set(payload["same_timestamp"]["book"]) == {"b365"}


def test_min_sample_guard_omits_small_groups(tmp_path: Path) -> None:
    _write(tmp_path, "epl_2425.csv", [_row("01/08/2024")])

    payload = run_backtest(tmp_path)  # default MIN_SAMPLE

    for key, frame in payload.items():
        assert frame.empty, key
        assert list(frame.columns) == EXPECTED_COLUMNS[key]
    # The single qualifying bet is remembered as omitted, not silently lost.
    assert any("n=1" in label for label in payload["same_timestamp"].attrs["skipped"])
    lines = summary_lines(payload)
    assert any("groups with n<50 omitted" in line for line in lines)


def test_crafted_single_bet_matches_hand_computed_roi(tmp_path: Path) -> None:
    _write(tmp_path, "epl_2425.csv", [_row("01/08/2024", ftr="H")])

    payload = run_backtest(tmp_path, min_sample=1)
    same = payload["same_timestamp"]
    row = same[
        (same["book"] == "b365")
        & (same["selection"] == "H")
        & (same["threshold"] == 0.0)
    ].iloc[0]
    # n = 1, one unit staked at 2.10 and won: profit = 2.10 - 1.
    assert int(row["n"]) == 1
    assert row["roi"] == pytest.approx(1.10)

    # The book-level row pools the one qualifying bet, so it agrees.
    pooled = same[
        (same["book"] == "b365")
        & (same["selection"] == AGGREGATE_SELECTION)
        & (same["threshold"] == 0.0)
    ].iloc[0]
    assert int(pooled["n"]) == 1
    assert pooled["roi"] == pytest.approx(1.10)

    # Live rule threshold is (1.031746.../3 - 1/3) + 0.01 = 0.020582, below the
    # edge of 0.05, so the same bet is selected at the same price.
    live = payload["live_rule"]
    live_row = live[(live["book"] == "b365") & (live["selection"] == "H")].iloc[0]
    assert int(live_row["n"]) == 1
    assert live_row["roi"] == pytest.approx(1.10)

    # CLV: p_close(H) = (1/2.05) / (1/2.05 + 1/3.80 + 1/3.80) = 0.4810127.
    clv = payload["clv_price"]
    clv_row = clv[(clv["book"] == "b365") & (clv["selection"] == "H")].iloc[0]
    assert float(clv_row["clv"]) == pytest.approx(-0.010025, abs=1e-6)
    assert float(clv_row["clv_prob"]) == pytest.approx(0.004822, abs=1e-6)


def test_losing_bet_settles_at_minus_the_stake(tmp_path: Path) -> None:
    # The home bet is still the value selection, but the away side wins.
    _write(tmp_path, "epl_2425.csv", [_row("01/08/2024", ftr="A")])

    payload = run_backtest(tmp_path, min_sample=1)
    same = payload["same_timestamp"]
    row = same[
        (same["book"] == "b365")
        & (same["selection"] == "H")
        & (same["threshold"] == 0.0)
    ].iloc[0]
    assert int(row["n"]) == 1
    assert row["roi"] == pytest.approx(-1.0)


def test_held_out_keeps_only_seasons_from_2122(tmp_path: Path) -> None:
    _write(tmp_path, "epl_1516.csv", [_varied(0), _varied(1)])
    _write(tmp_path, "epl_2122.csv", [_varied(2), _varied(3)])

    payload = run_backtest(tmp_path, min_sample=1)

    seasons = set(payload["held_out"]["season"])
    assert "1516" not in seasons
    assert {"2122", "all"} <= seasons


def test_summary_marks_the_lookahead_section(tmp_path: Path) -> None:
    _write(tmp_path, "epl_2425.csv", [_row("01/08/2024")])

    lines = summary_lines(run_backtest(tmp_path, min_sample=1))

    assert isinstance(lines, list)
    assert all(isinstance(line, str) for line in lines)
    text = "\n".join(lines)
    assert "[LOOK-AHEAD: uses the future closing line]" in text
    for key in SECTION_ORDER:
        assert f"== {key} ::" in text


def test_movement_prices_only_bet365(tmp_path: Path) -> None:
    rows = [_varied(index) for index in range(4)]
    for row in rows:
        # Another book is priced, Bet365 is not. Line shopping is out of scope,
        # so movement must find neither a forecast nor a bet.
        row["B365H"], row["B365D"], row["B365A"] = "", "", ""
        row["BWH"], row["BWD"], row["BWA"] = 2.60, 3.40, 3.20
    columns = [*COLUMNS, "BWH", "BWD", "BWA"]
    _write(tmp_path, "epl_1516.csv", rows[:2], columns=columns)
    _write(tmp_path, "epl_2324.csv", rows[2:], columns=columns)

    payload = run_backtest(tmp_path, min_sample=1)

    assert payload["movement"].empty
    assert any(
        "train=0" in label for label in payload["movement"].attrs["skipped"]
    )
    header = next(
        line
        for line in summary_lines(payload)
        if line.startswith("== movement")
    )
    assert "b365" in header
