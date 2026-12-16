from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from paperlab.valuebet import (
    CANDIDATE_COLUMNS,
    UNIBET_PRICE_COLUMNS,
    _read_table,
    candidate_clv,
    candidate_clv_summary,
    devig_power,
    prune_quotes,
    snapshot_unibet_prices,
    store_candidates,
    store_unibet_prices,
)

CAPTURED = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
KICKOFF = "2026-11-11T19:45:00Z"

#: The candidates are keyed by the Odds API id, the stored Unibet prices by the
#: Kambi id; only the names and kick-off are shared, so these must never agree.
ODDS_EVENT_ID = "abc123def"
KAMBI_EVENT_ID = "1023456789"

H2H_ROWS = (("1", "OT_ONE", 1.63), ("X", "OT_CROSS", 4.10), ("2", "OT_TWO", 6.00))
TOTALS_ROWS = (("Over", "OT_OVER", 2.10), ("Under", "OT_UNDER", 1.80))


def at(hours: float) -> str:
    return (CAPTURED + timedelta(hours=hours)).isoformat()


def kambi_rows(
    event_id: str,
    *,
    kickoff: str = KICKOFF,
    event_name: str = "Anderlecht - Westerlo",
    line: float = 2.5,
) -> list[dict]:
    rows = [
        {
            "sport": "football",
            "event_id": event_id,
            "event_name": event_name,
            "start_time": kickoff,
            "country": "Belgium",
            "competition": "First Division A",
            "market": market,
            "market_type": market_type,
            "n_outcomes": n_outcomes,
            "selection": selection,
            "selection_type": role,
            "price": price,
            "line": outcome_line,
            "status": "OPEN",
        }
        for market, market_type, n_outcomes, outcome_line, outcomes in (
            ("Full Time", "Match", 3, np.nan, H2H_ROWS),
            ("Total Goals", "Over/Under", 2, line, TOTALS_ROWS),
        )
        for selection, role, price in outcomes
    ]
    return rows


def kambi_frame(*events: tuple[str, str]) -> pd.DataFrame:
    frame = pd.DataFrame(
        [row for event_id, kickoff in events for row in kambi_rows(event_id, kickoff=kickoff)]
    )
    frame.attrs["captured_at"] = CAPTURED.isoformat()
    return frame


def price_frame(
    event_id: str,
    captured_at: datetime,
    prices: dict[str, float],
    *,
    market: str = "h2h",
    line: float | None = None,
    home: str = "Anderlecht",
    away: str = "Westerlo",
    start_time: str = KICKOFF,
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "captured_at": captured_at,
                "event_id": event_id,
                "home": home,
                "away": away,
                "start_time": start_time,
                "market": market,
                "line": line,
                "selection": role,
                "price": price,
            }
            for role, price in prices.items()
        ],
        columns=UNIBET_PRICE_COLUMNS,
    )


def candidate(
    event_id: str = "abc123def",
    *,
    selection: str = "Anderlecht",
    market: str = "h2h",
    price: float = 1.90,
    kickoff: str = KICKOFF,
    competition: str = "First Division A",
    home: str = "Anderlecht",
    away: str = "Westerlo",
) -> dict:
    return {
        "event_id": event_id,
        "sport": "football",
        "competition": competition,
        "home": home,
        "away": away,
        "start_time": kickoff,
        "market": market,
        "selection": selection,
        "unibet_price": price,
        "p_fair": 0.60,
        "edge": 0.14,
        "margin": 0.0111,
        "threshold": 0.0211,
        "is_value": True,
        "captured_at": CAPTURED,
    }


def candidate_frame(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=CANDIDATE_COLUMNS)


def test_snapshot_keeps_only_fixtures_inside_the_window(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    frame = kambi_frame(
        ("soon", at(3)),
        ("far", at(20)),
        ("past", at(-2)),
    )

    assert snapshot_unibet_prices(frame, ctx, max_hours=6.0) == 5

    stored = _read_table(ctx, "unibet_prices")
    assert set(stored["event_id"]) == {"soon"}
    assert set(stored["market"]) == {"h2h", "totals 2.5"}
    assert set(stored["selection"]) == {"home", "draw", "away", "over", "under"}
    assert set(stored["home"]) == {"Anderlecht"}
    assert set(stored["away"]) == {"Westerlo"}
    assert stored["start_time"].notna().all()
    assert stored["captured_at"].nunique() == 1
    home = stored[stored["selection"] == "home"].iloc[0]
    assert home["price"] == pytest.approx(1.63)
    assert np.isnan(home["line"])
    totals = stored[stored["selection"] == "over"].iloc[0]
    assert totals["line"] == pytest.approx(2.5)

    assert snapshot_unibet_prices(frame, ctx, max_hours=1.0) == 0


def test_storing_the_same_snapshot_twice_inserts_nothing(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    frame = kambi_frame(("soon", at(3)))

    assert snapshot_unibet_prices(frame, ctx) == 5
    assert snapshot_unibet_prices(frame, ctx) == 0
    assert len(_read_table(ctx, "unibet_prices")) == 5

    later = kambi_frame(("soon", at(3)))
    later.attrs["captured_at"] = (CAPTURED + timedelta(minutes=40)).isoformat()
    assert snapshot_unibet_prices(later, ctx) == 0
    assert len(_read_table(ctx, "unibet_prices")) == 5


def test_candidate_clv_takes_the_last_price_before_kickoff(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(candidate_frame(candidate()), ctx)
    for stamp, prices in (
        (datetime(2026, 11, 11, 11, tzinfo=timezone.utc), {"home": 1.70, "draw": 4.20, "away": 5.60}),
        (datetime(2026, 11, 11, 18, tzinfo=timezone.utc), {"home": 1.80, "draw": 4.40, "away": 7.00}),
        (datetime(2026, 11, 11, 20, tzinfo=timezone.utc), {"home": 2.50, "draw": 3.20, "away": 2.90}),
    ):
        store_unibet_prices(price_frame(KAMBI_EVENT_ID, stamp, prices), ctx)

    # The two reports never share an event id: only the names and kick-off join.
    assert set(_read_table(ctx, "unibet_prices")["event_id"]) == {KAMBI_EVENT_ID}

    frame = candidate_clv(ctx)
    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["event_id"] == ODDS_EVENT_ID
    assert row["selection"] == "Anderlecht"
    assert row["entry"] == pytest.approx(1.90)
    assert row["close"] == pytest.approx(1.80)
    assert row["close_at"] == "2026-11-11T18:00:00+00:00"
    assert row["clv_price"] == pytest.approx(1.90 / 1.80 - 1.0)
    p_close = devig_power((1.80, 4.40, 7.00), method="proportional")[0]
    assert row["clv_prob"] == pytest.approx(p_close - 1.0 / 1.90)


def test_candidate_clv_leaves_probability_missing_for_an_incomplete_close(
    tmp_path,
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(candidate_frame(candidate()), ctx)
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 11, 11, tzinfo=timezone.utc),
            {"home": 1.70, "draw": 4.20, "away": 5.60},
        ),
        ctx,
    )
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 11, 18, tzinfo=timezone.utc),
            {"home": 1.80},
        ),
        ctx,
    )

    frame = candidate_clv(ctx)
    assert len(frame) == 1
    assert frame.iloc[0]["event_id"] == ODDS_EVENT_ID
    assert frame.iloc[0]["close"] == pytest.approx(1.80)
    assert np.isnan(frame.iloc[0]["clv_prob"])


def test_a_candidate_without_a_stored_price_is_absent_from_the_coverage(
    tmp_path,
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(event_id=ODDS_EVENT_ID),
            candidate(
                event_id="def456ghi",
                selection="Club Brugge",
                home="Club Brugge",
                away="Gent",
            ),
        ),
        ctx,
    )
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 11, 18, tzinfo=timezone.utc),
            {"home": 1.80, "draw": 4.40, "away": 7.00},
        ),
        ctx,
    )

    frame = candidate_clv(ctx)
    assert list(frame["event_id"]) == [ODDS_EVENT_ID]

    summary = candidate_clv_summary(ctx)
    assert summary["n"] == 1
    assert summary["eligible"] == 2
    assert summary["candidates"] == 2
    assert summary["coverage"] == pytest.approx(0.5)
    assert summary["clv_price"]["n"] == 1
    assert summary["clv_price"]["mean"] == pytest.approx(1.90 / 1.80 - 1.0)
    assert summary["clv_price"]["ci_low"] is None
    assert summary["by_competition"] == [
        {
            "competition": "First Division A",
            "n": 1,
            "clv_price": pytest.approx(1.90 / 1.80 - 1.0),
        }
    ]


def test_candidate_clv_never_pairs_a_womens_fixture_with_a_mens_one(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(
                event_id=ODDS_EVENT_ID,
                selection="Coventry City",
                home="Coventry City",
                away="Crystal Palace",
                kickoff="2026-11-21T15:00:00Z",
            )
        ),
        ctx,
    )
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 21, 11, tzinfo=timezone.utc),
            {"home": 1.80, "draw": 4.40, "away": 7.00},
            home="London City Lionesses (W)",
            away="Crystal Palace (W)",
            start_time="2026-11-21T17:15:00Z",
        ),
        ctx,
    )

    frame = candidate_clv(ctx)
    assert frame.empty


def test_candidate_clv_joins_the_identical_fixture(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(
                event_id=ODDS_EVENT_ID,
                selection="Crystal Palace",
                home="Coventry City",
                away="Crystal Palace",
                kickoff="2026-11-21T15:00:00Z",
            )
        ),
        ctx,
    )
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 21, 11, tzinfo=timezone.utc),
            {"home": 2.10, "draw": 3.40, "away": 3.60},
            home="Coventry City",
            away="Crystal Palace",
            start_time="2026-11-21T15:00:00+00:00",
        ),
        ctx,
    )

    frame = candidate_clv(ctx)
    assert list(frame["event_id"]) == [ODDS_EVENT_ID]
    assert frame.iloc[0]["close"] == pytest.approx(3.60)
    assert frame.iloc[0]["clv_price"] == pytest.approx(1.90 / 3.60 - 1.0)


def test_candidate_clv_requires_the_same_kickoff_minute(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(
                selection="Coventry City",
                home="Coventry City",
                away="Crystal Palace",
                kickoff="2026-11-21T15:00:00Z",
            )
        ),
        ctx,
    )
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 21, 11, tzinfo=timezone.utc),
            {"home": 2.10, "draw": 3.40, "away": 3.60},
            home="Coventry City",
            away="Crystal Palace",
            start_time="2026-11-21T15:01:00Z",
        ),
        ctx,
    )

    assert candidate_clv(ctx).empty


def test_candidate_clv_leaves_an_ambiguous_fixture_unmatched(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(
                selection="Coventry City",
                home="Coventry City",
                away="Crystal Palace",
                kickoff="2026-11-21T15:00:00Z",
            )
        ),
        ctx,
    )
    for event_id in ("kam-1", "kam-2"):
        store_unibet_prices(
            price_frame(
                event_id,
                datetime(2026, 11, 21, 11, tzinfo=timezone.utc),
                {"home": 2.10, "draw": 3.40, "away": 3.60},
                home="Coventry City",
                away="Crystal Palace",
                start_time="2026-11-21T15:00:00Z",
            ),
            ctx,
        )

    assert len(_read_table(ctx, "unibet_prices")["event_id"].unique()) == 2
    assert candidate_clv(ctx).empty


def test_coverage_denominator_excludes_candidates_that_could_never_close(
    tmp_path,
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(event_id=ODDS_EVENT_ID),
            candidate(
                event_id="def456ghi",
                selection="Club Brugge",
                home="Club Brugge",
                away="Gent",
                kickoff="2026-11-11T17:00:00Z",
            ),
            candidate(
                event_id="ghi789jkl",
                selection="Standard",
                home="Standard",
                away="Kortrijk",
                kickoff="2026-11-11T18:00:00Z",
            ),
        ),
        ctx,
    )
    store_unibet_prices(
        price_frame(
            KAMBI_EVENT_ID,
            datetime(2026, 11, 11, 18, tzinfo=timezone.utc),
            {"home": 1.80, "draw": 4.40, "away": 7.00},
        ),
        ctx,
    )

    summary = candidate_clv_summary(ctx)
    assert summary["n"] == 1
    assert summary["eligible"] == 1
    assert summary["candidates"] == 3
    assert summary["coverage"] == pytest.approx(1.0)


def test_coverage_is_zero_when_no_unibet_price_was_ever_stored(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(candidate_frame(candidate()), ctx)

    summary = candidate_clv_summary(ctx)
    assert summary["n"] == 0
    assert summary["eligible"] == 0
    assert summary["candidates"] == 1
    assert summary["coverage"] == 0.0
    assert summary["clv_price"] == {
        "mean": None,
        "n": 0,
        "ci_low": None,
        "ci_high": None,
    }


def test_prune_quotes_also_drops_old_unibet_prices(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    old = datetime(2026, 1, 1, tzinfo=timezone.utc)
    store_unibet_prices(
        price_frame("s1", old, {"home": 1.80, "draw": 4.40, "away": 7.00}), ctx
    )
    store_unibet_prices(
        price_frame(
            "s2",
            datetime.now(timezone.utc),
            {"home": 1.90, "draw": 4.10, "away": 6.20},
        ),
        ctx,
    )

    result = prune_quotes(ctx, days=30)
    assert result["unibet_prices_deleted"] == 3
    assert len(_read_table(ctx, "unibet_prices")) == 3
    assert prune_quotes(ctx, days=30)["unibet_prices_deleted"] == 0
