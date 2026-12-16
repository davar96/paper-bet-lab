from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from paperlab import unibet_scan
from paperlab.unibet import BASE_URL, UnibetError
from paperlab.unibet_scan import (
    COLUMNS,
    fetch_offers,
    find_arbitrage,
    margin_by_price_band,
    market_margins,
    parse_markets,
    price_band,
    store,
)

CAPTURED = datetime(2026, 10, 30, 10, 5, tzinfo=timezone.utc)


def outcome(
    label: str,
    odds: int | None,
    status: str = "OPEN",
    kind: str | None = None,
    line: int | None = None,
) -> dict:
    return {
        "label": label,
        "englishLabel": label,
        "odds": odds,
        "status": status,
        "type": kind,
        "line": line,
    }


def offer(
    criterion: str,
    offer_type: str,
    outcomes: list[dict],
) -> dict:
    return {
        "betOfferType": {"englishName": offer_type},
        "criterion": {"englishLabel": criterion},
        "outcomes": outcomes,
    }


def full_time(
    home: int | None = 1560,
    draw: int | None = 3400,
    away: int | None = 4200,
    statuses: dict[str, str] | None = None,
    criterion: str = "Full Time",
) -> dict:
    statuses = statuses or {}
    return offer(
        criterion,
        "Match",
        [
            outcome("1", home, statuses.get("1", "OPEN"), "OT_ONE"),
            outcome("X", draw, statuses.get("X", "OPEN"), "OT_CROSS"),
            outcome("2", away, statuses.get("2", "OPEN"), "OT_TWO"),
        ],
    )


def total_goals(over: int = 1460, under: int = 2400, line: int = 1500) -> dict:
    return offer(
        "Total Goals",
        "Over/Under",
        [
            outcome("Over", over, "OPEN", "OT_OVER", line),
            outcome("Under", under, "OPEN", "OT_UNDER", line),
        ],
    )


def path(*names: str) -> list[dict]:
    return [{"name": name, "englishName": name} for name in names]


def entry(
    event_id: int = 1001,
    home: str = "Arsenal",
    away: str = "Chelsea",
    start: str | None = "2026-10-31T19:00:00Z",
    names: tuple[str, ...] = ("Football", "England", "Premier League"),
    offers: list[dict] | None = None,
) -> dict:
    event = {
        "id": event_id,
        "englishName": f"{home} - {away}",
        "homeName": home,
        "awayName": away,
        "start": start,
        "group": names[-1] if names else None,
        "path": path(*names),
    }
    return {"event": event, "betOffers": offers if offers is not None else [full_time()]}


def payload(*entries: dict) -> dict:
    return {"events": list(entries), "range": {"from": 0, "to": 100}}


def test_parse_markets_reads_milliodds_and_the_kambi_hierarchy() -> None:
    frame = parse_markets(payload(entry()), "football", captured_at=CAPTURED)

    assert list(frame.columns) == COLUMNS
    assert len(frame) == 3
    assert frame.attrs["captured_at"] == CAPTURED.isoformat()

    home = frame[frame["selection"] == "1"].iloc[0]
    assert home["price"] == 1.56
    assert home["sport"] == "football"
    assert home["event_id"] == "1001"
    assert home["event_name"] == "Arsenal - Chelsea"
    assert home["start_time"] == "2026-10-31T19:00:00+00:00"
    assert home["country"] == "England"
    assert home["competition"] == "Premier League"
    assert home["market"] == "Full Time"
    assert home["market_type"] == "Match"
    assert home["n_outcomes"] == 3
    assert home["selection_type"] == "OT_ONE"
    assert home["status"] == "OPEN"
    assert set(frame["price"]) == {1.56, 3.40, 4.20}


def test_parse_markets_keeps_suspended_outcomes_without_a_price() -> None:
    suspended = full_time(home=2000, draw=5000, away=None, statuses={"2": "SUSPENDED"})
    frame = parse_markets(
        payload(entry(offers=[suspended])), "football", captured_at=CAPTURED
    )

    assert len(frame) == 3
    away = frame[frame["selection"] == "2"].iloc[0]
    assert away["status"] == "SUSPENDED"
    assert pd.isna(away["price"])


def test_parse_markets_reads_the_kambi_line_for_totals_only() -> None:
    frame = parse_markets(
        payload(
            entry(
                offers=[
                    full_time(),
                    total_goals(line=1500),
                    total_goals(over=1800, under=2000, line=2750),
                ]
            )
        ),
        "football",
        captured_at=CAPTURED,
    )

    assert list(frame.columns) == COLUMNS
    totals = frame[frame["market"] == "Total Goals"]
    lines = (
        totals[totals["selection"] == "Over"]["line"].sort_values().tolist()
    )
    assert lines == [1.5, 2.75]
    assert frame[frame["market"] == "Full Time"]["line"].isna().all()


def test_two_totals_lines_on_one_event_are_two_measurable_markets() -> None:
    frame = parse_markets(
        payload(
            entry(
                offers=[
                    total_goals(over=1460, under=2400, line=1500),
                    total_goals(over=2010, under=1850, line=2500),
                ]
            )
        ),
        "football",
        captured_at=CAPTURED,
    )

    markets = unibet_scan._market_frame(frame)
    assert len(markets) == 2
    assert sorted(markets["line"]) == [1.5, 2.5]
    assert markets.set_index("line").loc[
        2.5, "overround"
    ] == pytest.approx(1 / 2.01 + 1 / 1.85)


def test_store_round_trips_the_line(tmp_path) -> None:
    frame = parse_markets(
        payload(
            entry(
                offers=[
                    full_time(),
                    total_goals(over=1460, under=2400, line=1500),
                    total_goals(over=2010, under=1850, line=2500),
                ]
            )
        ),
        "football",
        captured_at=CAPTURED,
    )
    ctx = SimpleNamespace(root=tmp_path)

    assert store(frame, ctx) == len(frame)
    assert store(frame, ctx) == 0

    with sqlite3.connect(tmp_path / "data" / "unibet_scan.db") as conn:
        by_market = dict(
            conn.execute(
                "SELECT market, COUNT(*) FROM scan_outcomes GROUP BY market"
            ).fetchall()
        )
        lines = [
            row[0]
            for row in conn.execute(
                "SELECT line FROM scan_outcomes WHERE market = 'Total Goals' "
                "ORDER BY line, selection"
            ).fetchall()
        ]
        h2h_lines = conn.execute(
            "SELECT SUM(line IS NULL) FROM scan_outcomes WHERE market = 'Full Time'"
        ).fetchone()[0]
    assert by_market == {"Full Time": 3, "Total Goals": 4}
    assert lines == [1.5, 1.5, 2.5, 2.5]
    assert h2h_lines == 3


def test_migration_adds_the_line_column_to_a_live_table(tmp_path) -> None:
    path = tmp_path / "data" / "unibet_scan.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE scan_outcomes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                captured_at TEXT NOT NULL,
                capture_bucket TEXT NOT NULL,
                sport TEXT NOT NULL,
                event_id TEXT NOT NULL,
                event_name TEXT,
                start_time TEXT,
                country TEXT,
                competition TEXT,
                market TEXT NOT NULL,
                market_type TEXT,
                n_outcomes INTEGER NOT NULL,
                selection TEXT NOT NULL,
                selection_type TEXT,
                price REAL,
                status TEXT NOT NULL
            );
            CREATE UNIQUE INDEX idx_scan_unique ON scan_outcomes(
                sport, event_id, market, market_type, selection, capture_bucket
            );
            INSERT INTO scan_outcomes (
                captured_at, capture_bucket, sport, event_id, market,
                n_outcomes, selection, price, status
            ) VALUES (
                '2026-10-29T09:00:00+00:00', '2026-10-29T09', 'football',
                '1001', 'Full Time', 3, '1', 1.56, 'OPEN'
            );
            """
        )
    ctx = SimpleNamespace(root=tmp_path)
    frame = parse_markets(
        payload(
            entry(
                offers=[
                    full_time(),
                    total_goals(over=1460, under=2400, line=1500),
                    total_goals(over=2010, under=1850, line=2500),
                ]
            )
        ),
        "football",
        captured_at=CAPTURED,
    )

    assert store(frame, ctx) == len(frame)
    assert store(frame, ctx) == 0

    with sqlite3.connect(path) as conn:
        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(scan_outcomes)")
        }
        indexes = {
            row[1] for row in conn.execute("PRAGMA index_list(scan_outcomes)")
        }
        legacy = conn.execute(
            "SELECT COUNT(*) FROM scan_outcomes "
            "WHERE selection = '1' AND market = 'Full Time'"
        ).fetchone()[0]
    assert "line" in columns
    assert "idx_scan_unique" not in indexes
    assert "idx_scan_outcomes_unique" in indexes
    assert legacy == 2


def test_suspended_market_is_excluded_and_cannot_fake_arbitrage() -> None:
    # The two OPEN prices sum to 0.70, so treating the missing outcome as zero
    # would look like a 30% Dutch book. It is not a market.
    suspended = full_time(home=2000, draw=5000, away=None, statuses={"2": "SUSPENDED"})
    frame = parse_markets(
        payload(entry(offers=[suspended])), "football", captured_at=CAPTURED
    )

    margins = market_margins(frame)
    assert margins["by_competition"].empty
    assert margins["by_sport"].empty
    assert margins["by_country"].empty
    assert find_arbitrage(frame) == []
    bands = margin_by_price_band(frame)
    assert bands["3-way"]["selections"].sum() == 0


def test_genuine_sub_one_overround_is_detected_with_a_stake_split() -> None:
    dutch = full_time(home=2100, draw=4000, away=5500)
    frame = parse_markets(
        payload(entry(offers=[dutch])), "football", captured_at=CAPTURED
    )
    expected = 1 / 2.10 + 1 / 4.00 + 1 / 5.50

    arbs = find_arbitrage(frame)
    assert len(arbs) == 1
    arb = arbs[0]
    assert arb["event_id"] == "1001"
    assert arb["market"] == "Full Time"
    assert arb["overround"] == pytest.approx(expected)
    assert arb["overround"] < 1.0
    assert arb["profit"] == pytest.approx(1 / expected - 1)
    assert sum(arb["stakes"].values()) == pytest.approx(1.0)
    for selection, stake in arb["stakes"].items():
        assert stake * arb["prices"][selection] == pytest.approx(1 / expected)

    margins = market_margins(frame)
    row = margins["by_competition"].iloc[0]
    assert row["n"] == 1
    assert row["median"] == pytest.approx(expected)
    assert row["margin"] == pytest.approx((expected - 1) / 3)


def test_a_normal_market_is_not_arbitrage() -> None:
    frame = parse_markets(payload(entry()), "football", captured_at=CAPTURED)
    assert find_arbitrage(frame) == []


def test_price_band_boundaries_are_left_closed() -> None:
    assert price_band(1.0) == "1.0-1.3"
    assert price_band(1.2999) == "1.0-1.3"
    assert price_band(1.3) == "1.3-1.6"
    assert price_band(1.5999) == "1.3-1.6"
    assert price_band(1.6) == "1.6-2.2"
    assert price_band(2.2) == "2.2-3.5"
    assert price_band(3.5) == "3.5-6"
    assert price_band(5.999) == "3.5-6"
    assert price_band(6.0) == "6+"
    assert price_band(25.0) == "6+"
    assert price_band(0.95) is None
    assert price_band(float("nan")) is None
    assert price_band(None) is None


def test_margin_by_price_band_buckets_each_selection() -> None:
    event_a = entry(
        event_id=1,
        offers=[
            full_time(home=1300, draw=2200, away=6000),
            total_goals(over=2500, under=1500),
        ],
    )
    event_b = entry(
        event_id=2,
        names=("Football", "Germany", "Bundesliga"),
        offers=[full_time(home=1700, draw=3500, away=12000)],
    )
    frame = parse_markets(payload(event_a, event_b), "football", captured_at=CAPTURED)
    overround_a = 1 / 1.30 + 1 / 2.20 + 1 / 6.00
    overround_b = 1 / 1.70 + 1 / 3.50 + 1 / 12.00

    bands = margin_by_price_band(frame)
    three = bands["3-way"].set_index("band")
    assert three.loc["1.3-1.6", "selections"] == 1
    assert three.loc["1.6-2.2", "selections"] == 1
    assert three.loc["2.2-3.5", "selections"] == 1
    assert three.loc["3.5-6", "selections"] == 1
    assert three.loc["6+", "selections"] == 2
    assert three.loc["1.0-1.3", "selections"] == 0
    assert three.loc["1.3-1.6", "median"] == pytest.approx(overround_a)
    assert three.loc["1.6-2.2", "median"] == pytest.approx(overround_b)
    assert three.loc["6+", "median"] == pytest.approx(
        (overround_a + overround_b) / 2
    )

    two = bands["2-way"].set_index("band")
    assert two["selections"].sum() == 2
    assert two.loc["2.2-3.5", "selections"] == 1
    assert two.loc["1.3-1.6", "selections"] == 1


def test_market_margins_aggregates_sport_country_and_competition() -> None:
    england_one = entry(
        event_id=1, offers=[full_time(home=1560, draw=3400, away=4200)]
    )
    england_two = entry(
        event_id=2, offers=[full_time(home=2000, draw=3300, away=3700)]
    )
    germany = entry(
        event_id=3,
        names=("Football", "Germany", "Bundesliga"),
        offers=[full_time(home=1500, draw=4000, away=6000)],
    )
    frame = parse_markets(
        payload(england_one, england_two, germany),
        "football",
        captured_at=CAPTURED,
    )
    first = 1 / 1.56 + 1 / 3.40 + 1 / 4.20
    second = 1 / 2.00 + 1 / 3.30 + 1 / 3.70
    third = 1 / 1.50 + 1 / 4.00 + 1 / 6.00

    margins = market_margins(frame)

    sport = margins["by_sport"].iloc[0]
    assert sport["sport"] == "football"
    assert sport["n"] == 3
    assert sport["median"] == pytest.approx(third)  # sorted: second, third, first
    assert sport["margin"] == pytest.approx((third - 1) / 3)
    assert sport["n_outcomes"] == 3

    countries = margins["by_country"].set_index("country")
    assert countries.loc["England", "n"] == 2
    assert countries.loc["England", "median"] == pytest.approx((first + second) / 2)
    assert countries.loc["Germany", "n"] == 1
    assert countries.loc["Germany", "median"] == pytest.approx(third)
    assert countries.loc["Germany", "margin"] == pytest.approx((third - 1) / 3)

    competitions = margins["by_competition"].set_index("competition")
    assert competitions.loc["Premier League", "n"] == 2
    assert competitions.loc["Bundesliga", "n"] == 1

    by_market = margins["by_market"].iloc[0]
    assert by_market["sport"] == "football"
    assert by_market["market"] == "Full Time"
    assert by_market["n"] == 3


def test_two_way_and_three_way_markets_are_measured_separately() -> None:
    frame = parse_markets(
        payload(entry(offers=[full_time(), total_goals()])),
        "football",
        captured_at=CAPTURED,
    )
    margins = market_margins(frame)
    by_market = margins["by_competition"].set_index("market")

    assert by_market.loc["Full Time", "n_outcomes"] == 3
    assert by_market.loc["Full Time", "median"] == pytest.approx(
        1 / 1.56 + 1 / 3.40 + 1 / 4.20
    )
    assert by_market.loc["Total Goals", "n_outcomes"] == 2
    assert by_market.loc["Total Goals", "margin"] == pytest.approx(
        (1 / 1.46 + 1 / 2.40 - 1) / 2
    )


def test_duplicate_market_labels_are_not_summed() -> None:
    # Two offers sharing a label would otherwise merge into a six-outcome
    # "market" with an overround near 2.0. The group-size guard drops them.
    frame = parse_markets(
        payload(entry(offers=[full_time(), full_time()])),
        "football",
        captured_at=CAPTURED,
    )
    assert market_margins(frame)["by_sport"].empty
    assert find_arbitrage(frame) == []


def test_parse_markets_handles_junk_and_duplicates() -> None:
    empty = parse_markets(None, "tennis", captured_at=CAPTURED)
    assert empty.empty
    assert list(empty.columns) == COLUMNS
    assert empty.attrs["captured_at"] == CAPTURED.isoformat()

    assert parse_markets({"events": None}, "tennis").empty
    assert parse_markets({"events": ["nope"]}, "tennis").empty
    assert parse_markets("payload", "tennis").empty  # type: ignore[arg-type]

    frame = parse_markets(
        payload(entry(), entry()), "football", captured_at=CAPTURED
    )
    assert len(frame) == 3
    assert frame["event_id"].nunique() == 1


def test_store_is_idempotent_within_the_capture_hour(tmp_path) -> None:
    frame = parse_markets(
        payload(
            entry(offers=[full_time(), total_goals()]),
            entry(
                event_id=2,
                names=("Football", "Germany", "Bundesliga"),
                offers=[
                    full_time(
                        home=2000,
                        draw=5000,
                        away=None,
                        statuses={"2": "SUSPENDED"},
                    )
                ],
            ),
        ),
        "football",
        captured_at=CAPTURED,
    )
    ctx = SimpleNamespace(root=tmp_path)

    first = store(frame, ctx)
    assert first == len(frame)
    assert store(frame, ctx) == 0

    with sqlite3.connect(tmp_path / "data" / "unibet_scan.db") as conn:
        count, unpriced = conn.execute(
            "SELECT COUNT(*), SUM(price IS NULL) FROM scan_outcomes"
        ).fetchone()
        bucket = conn.execute(
            "SELECT DISTINCT capture_bucket FROM scan_outcomes"
        ).fetchone()[0]
    assert count == len(frame)
    assert unpriced == 1
    assert bucket == "2026-10-30T10"


def test_empty_frame_stores_nothing(tmp_path) -> None:
    empty = parse_markets(None, "football", captured_at=CAPTURED)
    assert store(empty, SimpleNamespace(root=tmp_path)) == 0
    assert not (tmp_path / "data" / "unibet_scan.db").exists()


class _Clock:
    """Stand-in for the ``time`` module so the retry does not actually sleep."""

    @staticmethod
    def sleep(_: float) -> None:
        return None


def test_fetch_offers_generalises_the_sport_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json=payload(entry()))

    monkeypatch.setattr(unibet_scan, "time", _Clock)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        result = fetch_offers("tennis", client=client)

    assert len(calls) == 2
    assert calls[0].url.path.endswith("/listView/tennis")
    assert calls[0].url.params["lang"] == "en_GB"
    assert calls[0].url.params["market"] == "BE"
    assert calls[0].url.params["useCombined"] == "true"
    assert [item["event"]["id"] for item in result["events"]] == [1001]


def test_fetch_offers_rejects_other_http_errors_and_bad_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(UnibetError, match="503"):
            fetch_offers("tennis", client=client)

    with pytest.raises(ValueError):
        fetch_offers("../../etc/passwd")


def test_market_and_band_aggregates_are_stable_on_empty_input() -> None:
    empty = parse_markets(None, "football", captured_at=CAPTURED)
    margins = market_margins(empty)
    assert all(value.empty for value in margins.values())
    bands = margin_by_price_band(empty)
    assert bands["3-way"]["selections"].sum() == 0
    assert bands["2-way"]["selections"].sum() == 0
    assert len(bands["3-way"]) == 6
