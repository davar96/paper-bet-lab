from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from paperlab.config import AppContext
from paperlab.football_live import (
    LIVE_COLUMNS,
    capture_bucket,
    closing_line,
    latest_snapshots,
    live_db_path,
    record_sharp,
    record_unibet,
    summarize_live,
)
from paperlab.sharp import SharpEvent, SharpResult
from paperlab.unibet import UnibetEvent

AT = datetime(2026, 10, 29, 10, 0, tzinfo=timezone.utc)
START = datetime(2026, 10, 30, 19, 0, tzinfo=timezone.utc)
AS_OF = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)


def unibet_event(
    event_id: str = "u1",
    captured_at: datetime = AT,
    start: datetime | None = START,
    odds: tuple[float, float, float] = (2.0, 4.0, 4.0),
    home: str = "Arsenal",
    away: str = "Chelsea",
    league: str = "Premier League",
) -> UnibetEvent:
    return UnibetEvent(
        event_id=event_id,
        home=home,
        away=away,
        start=start,
        league=league,
        odds_1=odds[0],
        odds_x=odds[1],
        odds_2=odds[2],
        captured_at=captured_at,
        raw={"id": event_id},
    )


def sharp_event(
    event_id: str = "s1",
    captured_at: datetime = AT,
    start: datetime | None = START,
    odds: tuple[float, float, float] = (2.05, 3.60, 3.90),
) -> SharpEvent:
    return SharpEvent(
        event_id=event_id,
        league="epl",
        sport_key="soccer_epl",
        home="Arsenal",
        away="Chelsea",
        commence_time=start,
        odds_home=odds[0],
        odds_draw=odds[1],
        odds_away=odds[2],
        captured_at=captured_at,
        raw={"id": event_id},
    )


def row_count(ctx: AppContext) -> int:
    conn = sqlite3.connect(live_db_path(ctx))
    try:
        return int(conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0])
    finally:
        conn.close()


def prices_by_selection(frame: pd.DataFrame) -> dict[str, float]:
    return {
        str(selection): float(price)
        for selection, price in zip(frame["selection"], frame["price"])
    }


def test_capture_bucket_is_the_utc_hour() -> None:
    assert capture_bucket(AT) == "2026-10-29T10"
    later = AT.replace(minute=59, second=59)
    assert capture_bucket(later) == "2026-10-29T10"
    assert capture_bucket("2026-10-29T23:30:00Z") == "2026-10-29T23"
    naive = datetime(2026, 10, 29, 5, 0)
    assert capture_bucket(naive) == "2026-10-29T05"


def test_record_unibet_is_idempotent_within_the_hour(ctx: AppContext) -> None:
    assert record_unibet(ctx, events=[unibet_event()]) == 3
    assert record_unibet(ctx, events=[unibet_event(odds=(1.80, 4.20, 4.50))]) == 0
    assert row_count(ctx) == 3

    # The first observation in the hour wins, so a later poll cannot back-date.
    frame = latest_snapshots(ctx, hours=None, as_of=AS_OF)
    assert prices_by_selection(frame) == {"home": 2.0, "draw": 4.0, "away": 4.0}
    assert frame["captured_at"].unique().tolist() == [pd.Timestamp(AT)]


def test_record_unibet_keeps_one_snapshot_per_hour(ctx: AppContext) -> None:
    record_unibet(ctx, events=[unibet_event()])
    record_unibet(ctx, events=[unibet_event(captured_at=AT + timedelta(hours=1))])

    assert row_count(ctx) == 6
    frame = latest_snapshots(ctx, hours=None, as_of=AS_OF)
    assert frame["capture_bucket"].unique().tolist() == ["2026-10-29T11"]
    assert prices_by_selection(frame) == {"home": 2.0, "draw": 4.0, "away": 4.0}


def test_record_sharp_records_the_pinnacle_benchmark(ctx: AppContext) -> None:
    result = SharpResult(
        events=[sharp_event()], requests_remaining=41, sport_keys=("soccer_epl",)
    )
    assert record_sharp(ctx, result=result) == 3

    frame = latest_snapshots(ctx, hours=None, as_of=AS_OF)
    assert frame["book"].unique().tolist() == ["pinnacle"]
    assert frame["source"].unique().tolist() == ["sharp"]
    assert frame["league"].unique().tolist() == ["epl"]
    assert frame["selection"].tolist() == ["away", "draw", "home"]
    assert frame["price"].tolist() == [3.90, 3.60, 2.05]


def test_latest_snapshots_respects_as_of(ctx: AppContext) -> None:
    """A quote captured after the reference instant must stay invisible."""
    record_unibet(ctx, events=[unibet_event(captured_at=AT)])
    record_unibet(
        ctx,
        events=[
            unibet_event(captured_at=AT + timedelta(hours=2), odds=(1.5, 5.0, 7.0))
        ],
    )

    early = latest_snapshots(ctx, hours=None, as_of=AT + timedelta(minutes=30))
    later = latest_snapshots(ctx, hours=None, as_of=AS_OF)

    assert prices_by_selection(early) == {"home": 2.0, "draw": 4.0, "away": 4.0}
    assert prices_by_selection(later) == {"home": 1.5, "draw": 5.0, "away": 7.0}


def test_latest_snapshots_window_is_relative_to_as_of(ctx: AppContext) -> None:
    record_unibet(ctx, events=[unibet_event(captured_at=AT)])
    record_unibet(
        ctx,
        events=[
            unibet_event(captured_at=AT + timedelta(hours=3), odds=(1.5, 5.0, 7.0))
        ],
    )

    frame = latest_snapshots(ctx, hours=1, as_of=AT + timedelta(hours=3, minutes=10))

    assert frame["capture_bucket"].unique().tolist() == ["2026-10-29T13"]
    assert prices_by_selection(frame) == {"home": 1.5, "draw": 5.0, "away": 7.0}


def test_empty_store_reads_cleanly(ctx: AppContext) -> None:
    frame = latest_snapshots(ctx, as_of=AS_OF)
    assert frame.empty
    assert list(frame.columns) == LIVE_COLUMNS

    summary = summarize_live(ctx, as_of=AS_OF)
    assert summary == {"quotes": 0, "events": 0, "snapshots": 0, "books": {}}

    assert closing_line(ctx, "unknown") == {
        "event_id": "unknown",
        "start_time": None,
        "books": {},
    }


def test_summarize_live_reports_counts_and_overrounds(ctx: AppContext) -> None:
    record_unibet(
        ctx,
        events=[
            unibet_event(event_id="u1", odds=(2.0, 4.0, 4.0)),
            unibet_event(event_id="u2", odds=(1.5, 4.0, 8.0), away="Fulham"),
        ],
    )
    record_sharp(ctx, result=SharpResult(events=[sharp_event()]))

    summary = summarize_live(ctx, as_of=AS_OF)

    assert summary["quotes"] == 9
    assert summary["events"] == 3
    assert sorted(summary["books"]) == ["pinnacle", "unibet"]

    unibet = summary["books"]["unibet"]
    assert unibet["source"] == "unibet"
    assert unibet["quotes"] == 6
    assert unibet["snapshots"] == 6
    assert unibet["events"] == 2
    assert unibet["markets"] == 2
    assert unibet["overround_min"] == pytest.approx(0.0)
    assert unibet["overround_max"] == pytest.approx(0.0416667, abs=1e-6)
    assert unibet["overround_mean"] == pytest.approx(0.0208333, abs=1e-6)

    pinnacle = summary["books"]["pinnacle"]
    assert pinnacle["source"] == "sharp"
    assert pinnacle["markets"] == 1
    assert pinnacle["overround_mean"] == pytest.approx(
        1 / 2.05 + 1 / 3.60 + 1 / 3.90 - 1.0
    )


def test_summarize_live_ignores_in_play_updates(ctx: AppContext) -> None:
    record_unibet(ctx, events=[unibet_event(odds=(2.0, 4.0, 4.0))])
    # In-play prices are wildly different and must not reach the pre-match summary.
    record_unibet(
        ctx,
        events=[
            unibet_event(
                captured_at=START + timedelta(minutes=30), odds=(1.05, 15.0, 30.0)
            )
        ],
    )

    summary = summarize_live(ctx, as_of=AS_OF)
    unibet = summary["books"]["unibet"]

    assert summary["quotes"] == 6
    assert unibet["snapshots"] == 3
    assert unibet["markets"] == 1
    assert unibet["overround_max"] == pytest.approx(0.0)


def test_closing_line_uses_last_snapshot_before_kickoff(ctx: AppContext) -> None:
    record_unibet(ctx, events=[unibet_event(odds=(2.0, 4.0, 4.0))])
    record_unibet(
        ctx,
        events=[
            unibet_event(
                captured_at=AT + timedelta(hours=1),
                odds=(1.9, 4.1, 4.4),
            )
        ],
    )
    record_unibet(
        ctx,
        events=[
            unibet_event(
                captured_at=START + timedelta(minutes=30),
                odds=(2.5, 3.0, 3.2),
            )
        ],
    )
    record_sharp(
        ctx,
        result=SharpResult(
            events=[sharp_event(captured_at=AT + timedelta(hours=2))]
        ),
    )

    line = closing_line(ctx, "u1")

    assert line["event_id"] == "u1"
    assert line["start_time"] == START
    assert list(line["books"]) == ["unibet"]
    book = line["books"]["unibet"]
    assert book["captured_at"] == AT + timedelta(hours=1)
    assert book["prices"] == {"home": 1.9, "draw": 4.1, "away": 4.4}
    assert book["overround"] == pytest.approx(
        1 / 1.9 + 1 / 4.1 + 1 / 4.4 - 1.0
    )

    other = closing_line(ctx, "s1")["books"]["pinnacle"]
    assert other["captured_at"] == AT + timedelta(hours=2)
    assert other["prices"] == {"home": 2.05, "draw": 3.60, "away": 3.90}


def test_closing_line_without_start_time_has_no_answer(ctx: AppContext) -> None:
    record_unibet(ctx, events=[unibet_event(start=None)])
    assert closing_line(ctx, "u1") == {
        "event_id": "u1",
        "start_time": None,
        "books": {},
    }


def test_closing_line_requires_a_price_before_kickoff(ctx: AppContext) -> None:
    record_unibet(
        ctx,
        events=[
            unibet_event(
                captured_at=START + timedelta(minutes=5), odds=(2.5, 3.0, 3.2)
            )
        ],
    )
    line = closing_line(ctx, "u1")
    assert line["start_time"] == START
    assert line["books"] == {}


def test_record_sharp_without_key_writes_nothing(
    ctx: AppContext, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("THE_ODDS_API_KEY", raising=False)

    assert record_sharp(ctx) == 0
    assert not live_db_path(ctx).exists()
    assert "THE_ODDS_API_KEY" in capsys.readouterr().out


def test_latest_snapshots_is_a_dataframe_with_utc_timestamps(ctx: AppContext) -> None:
    record_unibet(ctx, events=[unibet_event()])
    frame = latest_snapshots(ctx, as_of=AS_OF)
    assert isinstance(frame, pd.DataFrame)
    assert frame["captured_at"].dt.tz is not None
    assert frame["start_time"].iloc[0] == pd.Timestamp(START)
