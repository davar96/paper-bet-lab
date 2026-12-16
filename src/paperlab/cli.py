from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from .backfill import backfill_missing_closing
from .config import AppContext, load_context
from .dashboard import serve_dashboard
from .eventtime import resolve_event_start
from .football_data import load_matches, load_quotes
from .football_eval import (
    StrategySpec,
    expected_roi,
    expected_roi_own_close,
    fair_probabilities,
    run_strategy,
    summarize,
)
from .health import cycle_health, model_health
from .kalshi import KalshiClient, fetch_upcoming_events
from .kalshi_history import download_series_history
from .ledger import Ledger
from .model import backtest, build_model
from .models import ModelRegistry
from .nba import build_nba_model
from .report import write_reports
from .schedules import enrich_home_away
from .soccer import DIVISIONS, build_soccer_model, build_ucl_model, download_soccer
from .soccer_v2 import build_soccer_v2_model
from .strategy import build_rule_pick, evaluate_model_event, sleeve_for
from .tennis_v2 import build_tennis_v2_model
from .ufc import build_ufc_model


def _ctx(args: argparse.Namespace) -> AppContext:
    return load_context(args.config)


def cmd_init(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        print(ledger.status())
    return 0


def cmd_build_model(ctx: AppContext, args: argparse.Namespace) -> int:
    build_model(
        ctx,
        force_download=args.force,
        freeze_calibration=args.freeze_calibration,
    )
    return 0


def cmd_backtest(ctx: AppContext) -> int:
    backtest(ctx)
    return 0


def cmd_build_models(ctx: AppContext, args: argparse.Namespace) -> int:
    sport = getattr(args, "sport", "all")
    force = bool(getattr(args, "force", False))
    freeze = bool(getattr(args, "freeze_calibration", False))
    if sport in {"all", "tennis"}:
        build_model(ctx, force_download=force, freeze_calibration=freeze)
        # tennis_v2 is retired (see PREREGISTRATION.md, 2026-10-28); restore
        # build_tennis_v2_model(...) here and the extra_sleeves entry to re-enable.
    if sport in {"all", "nba"}:
        build_nba_model(ctx, force=force, freeze_calibration=freeze)
    if sport in {"all", "soccer"}:
        build_soccer_model(ctx, force=force, freeze_calibration=freeze)
        try:
            build_ucl_model(ctx, force=force, freeze_calibration=freeze)
        except Exception as error:  # noqa: BLE001 - UCL data is optional
            print(f"skip UCL model: {error}")
        # soccer_v2 is retired (see PREREGISTRATION.md, 2026-10-28); restore
        # build_soccer_v2_model(...) here and the extra_sleeves entry to re-enable.
    if sport in {"all", "ufc"}:
        build_ufc_model(ctx, force=force, freeze_calibration=freeze)
    return 0


def _picks_for_event(
    event: object,
    registry: ModelRegistry,
    ctx: AppContext,
) -> list:
    from .kalshi import Event

    assert isinstance(event, Event)
    picks = []
    rules = ctx.config.rules_for(event.sport)
    probabilities = registry.probabilities(event)
    version = registry.version_for(event)
    if probabilities and "model" in rules:
        model_pick = evaluate_model_event(
            event, probabilities, ctx.config, version
        )
        if model_pick is not None:
            picks.append(model_pick)
    for rule in rules:
        if rule == "model":
            continue
        pick = build_rule_pick(event, rule, ctx.config, version)
        if pick is not None:
            picks.append(pick)
    return picks


def _prediction_gaps(
    seen: dict[str, int], predicted: dict[str, int]
) -> list[str]:
    """Sports that had events but produced no model predictions."""
    return [
        f"{sport}({count})"
        for sport, count in sorted(seen.items())
        if not predicted.get(sport)
    ]


def _run_scan(ctx: AppContext, args: argparse.Namespace) -> dict[str, Any]:
    registry = ModelRegistry.load(ctx)
    seen: dict[str, int] = {}
    predicted: dict[str, int] = {}
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        events, warnings = fetch_upcoming_events(ctx, client=client)
        for warning in warnings:
            print(f"warning: {warning}")
        events = enrich_home_away(events, ctx)
        by_event = []
        for event in events:
            seen[event.sport] = seen.get(event.sport, 0) + 1
            probabilities = registry.probabilities(event)
            if probabilities:
                predicted[event.sport] = predicted.get(event.sport, 0) + 1
                ledger.log_predictions(
                    event,
                    probabilities,
                    registry.version_for(event),
                    sleeve_for(event.sport, "model"),
                )
            picks = _picks_for_event(event, registry, ctx)
            v2_sleeve = registry.v2_sleeve(event)
            if v2_sleeve and v2_sleeve in ctx.config.sleeves.extra_sleeves:
                v2_probabilities = registry.v2_probabilities(event)
                if v2_probabilities:
                    v2_version = registry.v2_version(event)
                    ledger.log_predictions(
                        event,
                        v2_probabilities,
                        v2_version,
                        v2_sleeve,
                    )
                    v2_pick = evaluate_model_event(
                        event,
                        v2_probabilities,
                        ctx.config,
                        v2_version,
                        sleeve=v2_sleeve,
                    )
                    if v2_pick is not None:
                        picks.append(v2_pick)
            if picks:
                by_event.append((event, picks))

        # A sport with events but no model predictions is a bug, not a quiet day.
        gaps = _prediction_gaps(seen, predicted)
        for gap in gaps:
            print(
                f"warning: prediction gap {gap}: "
                "events present but no model predictions logged"
            )

        if args.dry_run:
            for event, picks in by_event:
                for pick in picks:
                    print(
                        f"[dry-run] {pick.sport}/{pick.league} "
                        f"{pick.start_time} {pick.title} | "
                        f"{pick.sleeve} {pick.player} @ {pick.entry_price:.3f} "
                        f"model={pick.model_prob:.3f} fair={pick.fair_prob:.3f} "
                        f"edge={pick.edge * 100:+.1f}pp ev={pick.ev * 100:+.1f}% "
                        f"{pick.flags}"
                    )
            print(
                f"events={len(events)} pick_events={len(by_event)} "
                f"picks={sum(len(picks) for _, picks in by_event)}"
            )
            return {"events": seen, "predictions": predicted, "gaps": gaps}

        placed = 0
        skipped = 0
        for event, picks in by_event:
            for pick in picks:
                ok, reason = ledger.place_pick(pick)
                if ok:
                    placed += 1
                else:
                    skipped += 1
                    print(f"skip {pick.sleeve} {pick.event_ticker}: {reason}")

        print(
            f"events={len(events)} pick_events={len(by_event)} "
            f"placed={placed} skipped={skipped} "
            f"bankroll={ledger.current_bankroll():.2f}"
        )
    return {"events": seen, "predictions": predicted, "gaps": gaps}


def cmd_scan(ctx: AppContext, args: argparse.Namespace) -> int:
    _run_scan(ctx, args)
    return 0


def _start_time(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def cmd_close(ctx: AppContext) -> int:
    now = datetime.now(timezone.utc)
    horizons = list(ctx.config.event_time.closing_horizons_minutes)
    primary = ctx.config.event_time.primary_horizon_minutes
    margin = ctx.config.event_time.validity_margin_minutes
    durations = ctx.config.event_time.durations_hours
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        by_ticker: dict[str, list[dict]] = {}
        for bet in ledger.open_bets():
            if bet["closing_price"] is not None:
                continue
            by_ticker.setdefault(str(bet["market_ticker"]), []).append(dict(bet))
        for prediction in ledger.open_predictions(within_hours=8, lookback_hours=2):
            if prediction["closing_price"] is not None:
                continue
            by_ticker.setdefault(
                str(prediction["market_ticker"]), []
            ).append(dict(prediction))
        captured = 0
        candidates = 0
        for ticker, rows in by_ticker.items():
            try:
                market = client.get_market(ticker)
            except Exception as error:  # noqa: BLE001
                print(f"close failed {ticker}: {error}")
                continue
            price = Ledger._quote_price(market)
            if price is None:
                continue
            for row in rows:
                start, _ = resolve_event_start(
                    market.occurrence_time or market.start_time,
                    market.close_time,
                    str(row.get("sport") or "tennis"),
                    durations,
                )
                if start is None:
                    continue
                if now >= start - timedelta(minutes=margin):
                    continue
                closes = {
                    horizon: (price, now.isoformat())
                    for horizon in horizons
                    if start - timedelta(minutes=horizon)
                    <= now
                    < start - timedelta(minutes=horizon) + timedelta(minutes=45)
                }
                if not closes:
                    continue
                candidates += 1
                captured += ledger.apply_closes(
                    ticker,
                    closes,
                    event_start=start.isoformat(),
                    source="live",
                    primary_horizon=primary,
                    margin_minutes=margin,
                )
        print(f"closing_candidates={candidates} captured={captured}")
    return 0


def cmd_void_retired(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        retired = list(ctx.config.sleeves.retired_sleeves)
        if not retired:
            print("void-retired: no sleeves are configured as retired")
            return 0
        ids = ledger.void_sleeves(retired)
    if not ids:
        print(f"void-retired: no open bets on {len(retired)} retired sleeves")
        return 0
    print(
        f"void-retired: voided {len(ids)} open bet(s) on retired sleeves "
        f"({', '.join(str(value) for value in ids)}); stake returned"
    )
    return 0


def cmd_settle(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        bets = ledger.open_bets()
        bets_by_ticker: dict[str, list] = {}
        for bet in bets:
            bets_by_ticker.setdefault(str(bet["market_ticker"]), []).append(bet)
        prediction_tickers = {
            str(row["market_ticker"])
            for row in ledger.open_predictions(
                within_hours=0, lookback_hours=72
            )
        }
        tickers = sorted(set(bets_by_ticker) | prediction_tickers)
        settled = 0
        for ticker in tickers:
            try:
                market = client.get_market(ticker)
            except Exception as error:  # noqa: BLE001
                print(f"settle failed {ticker}: {error}")
                continue
            for bet in bets_by_ticker.get(ticker, []):
                if ledger.settle(bet, market):
                    settled += 1
            ledger.settle_predictions(market)
        voided = ledger.void_stale()
        print(f"open={len(bets)} settled={settled} voided={voided}")
    return 0


def cmd_backfill_closing(ctx: AppContext, args: argparse.Namespace) -> int:
    print(backfill_missing_closing(ctx, days=args.days))
    return 0


def cmd_audit_closes(ctx: AppContext, args: argparse.Namespace) -> int:
    with Ledger(ctx) as ledger:
        late = ledger.late_closes(grace_minutes=args.grace)
        if not args.fix:
            for row in late:
                print(
                    f"{row['id']:>5} {row['sleeve']:<18} "
                    f"start={row['start_time']} close_at={row['closing_at']} "
                    f"price={row['closing_price']} clv={row['clv']}"
                )
            print({"flagged": len(late), "fixed": False})
            return 0
        tickers = sorted({str(row["market_ticker"]) for row in late})
        for ticker in tickers:
            ledger.clear_closing(ticker)
    result = backfill_missing_closing(ctx, days=args.days, tickers=tickers)
    with Ledger(ctx) as ledger:
        remaining = ledger.late_closes(grace_minutes=args.grace)
    print(
        {
            "flagged": len(late),
            "cleared": len(tickers),
            "rebackfilled": result,
            "remaining_late": len(remaining),
            "fixed": True,
        }
    )
    return 0


def cmd_validate_clv(ctx: AppContext, args: argparse.Namespace) -> int:
    with Ledger(ctx) as ledger:
        all_rows = ledger.all_predictions()
    settled = [
        row
        for row in all_rows
        if row.get("closing_price") is not None
        and row.get("entry_price") is not None
        and row.get("result") in {"yes", "no"}
    ]
    rows = [row for row in settled if row.get("clv_valid") == 1]
    if not rows:
        print(
            json.dumps(
                {
                    "n": 0,
                    "settled_with_close": len(settled),
                    "message": (
                        "no valid pre-event closes; run backfill-closing first. "
                        "Closes without clv_valid=1 are in-play captures."
                    ),
                }
            )
        )
        return 0
    outcomes = [1.0 if row["result"] == "yes" else 0.0 for row in rows]
    settled_outcomes = [1.0 if row["result"] == "yes" else 0.0 for row in settled]
    entry = [float(row["entry_price"]) for row in rows]
    close = [float(row["closing_price"]) for row in rows]

    def brier(values: list[float]) -> float:
        return sum((v - y) ** 2 for v, y in zip(values, outcomes)) / len(rows)

    def log_loss(values: list[float]) -> float:
        total = 0.0
        for v, y in zip(values, outcomes):
            p = min(max(v, 0.001), 0.999)
            total += -(y * math.log(p) + (1 - y) * math.log(1 - p))
        return total / len(rows)

    entry_brier, close_brier = brier(entry), brier(close)
    entry_ll, close_ll = log_loss(entry), log_loss(close)
    payload: dict[str, Any] = {
        "n": len(rows),
        "settled_with_close": len(settled),
        "excluded_invalid": len(settled) - len(rows),
        "entry_brier": round(entry_brier, 4),
        "close_brier": round(close_brier, 4),
        "entry_log_loss": round(entry_ll, 4),
        "close_log_loss": round(close_ll, 4),
        "close_better": close_brier < entry_brier,
        "brier_gap": round(entry_brier - close_brier, 4),
        "message": (
            "closing line is better calibrated; CLV is a usable edge proxy, but "
            "the gap is now small, so treat CLV magnitudes as indicative"
            if close_brier < entry_brier
            else "closing line is NOT better calibrated; CLV is questionable"
        ),
    }
    payload["skill"] = _skill_report(settled, settled_outcomes)
    print(json.dumps(payload))
    return 0


def _skill_report(
    rows: list[dict[str, Any]], outcomes: list[float]
) -> dict[str, Any]:
    """Paired Brier: model vs market. mean > 0 means the model is worse."""

    def block(indices: list[int]) -> dict[str, Any]:
        # Collapse to per-event means first: the same event is logged once per
        # model version, and bet-level errors would understate the variance.
        per_event: dict[str, list[float]] = {}
        for i in indices:
            if rows[i].get("model_prob") is None or rows[i].get("fair_prob") is None:
                continue
            diff = (float(rows[i]["model_prob"]) - outcomes[i]) ** 2 - (
                float(rows[i]["fair_prob"]) - outcomes[i]
            ) ** 2
            key = str(rows[i].get("event_ticker") or f"row-{i}")
            per_event.setdefault(key, []).append(diff)
        diffs = [sum(values) / len(values) for values in per_event.values()]
        n = len(indices)
        n_events = len(diffs)
        if n_events < 2:
            return {
                "n": n,
                "n_events": n_events,
                "mean": None,
                "ci_low": None,
                "ci_high": None,
            }
        mean = sum(diffs) / n_events
        var = sum((d - mean) ** 2 for d in diffs) / (n_events - 1)
        sem = math.sqrt(var / n_events)
        if sem == 0:
            low = high = mean
        else:
            t = _t_critical(n_events - 1)
            low, high = mean - t * sem, mean + t * sem
        return {
            "n": n,
            "n_events": n_events,
            "mean": round(mean, 4),
            "ci_low": round(low, 4),
            "ci_high": round(high, 4),
            "no_skill": low > 0,
        }

    by_sport: dict[str, dict[str, Any]] = {}
    sports = sorted({str(rows[i].get("sport") or "unknown") for i in range(len(rows))})
    for sport in sports:
        indices = [
            i for i in range(len(rows)) if str(rows[i].get("sport") or "unknown") == sport
        ]
        by_sport[sport] = block(indices)
    return {"pooled": block(list(range(len(rows)))), "by_sport": by_sport}


def _t_critical(df: int) -> float:
    """Two-sided 95% t critical value without a scipy dependency here."""
    table = {
        1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447,
        7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 15: 2.131, 20: 2.086,
        30: 2.042, 50: 2.009, 100: 1.984,
    }
    for key in sorted(table):
        if df <= key:
            return table[key]
    return 1.96


def _football_suite(devig: str) -> list[StrategySpec]:
    """Control and candidate rules, all decided on Pinnacle's pre-match line."""
    controls = [
        StrategySpec(name, price_book=book, edge_threshold=-1.0,
                     selection=sel, devig_method=devig)
        for name, book, sel in (
            ("control favourite@ps", "ps", "favourite"),
            ("control longshot@ps", "ps", "longshot"),
            ("control draw@ps", "ps", "draw"),
            ("control favourite@best", "best", "favourite"),
            ("control longshot@best", "best", "longshot"),
        )
    ]
    candidates = [
        StrategySpec(name, price_book=book, edge_threshold=0.02,
                     selection=sel, devig_method=devig)
        for name, book, sel in (
            ("value@ps 2%", "ps", "value"),
            ("value@b365 2%", "b365", "value"),
            ("value@iw 2%", "iw", "value"),
            ("value@best 2%", "best", "value"),
            ("longshot@best 2%", "best", "longshot"),
            ("draw@best 2%", "best", "draw"),
        )
    ]
    return controls + candidates


def cmd_football_backtest(ctx: AppContext, args: argparse.Namespace) -> int:
    if args.fetch:
        download_soccer(ctx)
    quotes = load_quotes(ctx)
    matches = load_matches(ctx)
    if quotes.empty or matches.empty:
        print("no football data; run with --fetch")
        return 1
    rows: list[dict[str, Any]] = []
    for spec in _football_suite(args.devig):
        bets = run_strategy(quotes, matches, spec)
        summary = summarize(bets)
        expected = expected_roi(bets)
        own_close = expected_roi_own_close(bets, quotes, method=args.devig)
        ci = summary["roi_ci"]
        rows.append(
            {
                "strategy": spec.name,
                "n": summary["n"],
                "events": summary["events"],
                "roi": summary["roi"],
                "roi_ci": ci,
                "expected_roi": expected,
                "expected_roi_own_close": own_close,
                "clv": summary["clv_mean"],
                "hit_rate": summary["hit_rate"],
                "books": (
                    bets["book"].value_counts().index[0]
                    if len(bets) and bets["book"].nunique()
                    else None
                ),
            }
        )
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    print(
        f"{'strategy':26s} {'n':>6s} {'ROI':>8s} {'ROI 95% CI':>17s} "
        f"{'expROI':>7s} {'expROI@own':>10s} {'CLV':>7s} {'hit':>6s}  book"
    )
    for row in rows:
        ci = row["roi_ci"]
        ci_text = f"[{ci[0] * 100:+6.1f},{ci[1] * 100:+6.1f}]" if ci else "      -      "
        expected = (
            f"{row['expected_roi'] * 100:+6.2f}%"
            if row["expected_roi"] is not None
            else "     -"
        )
        own = (
            f"{row['expected_roi_own_close'] * 100:+6.2f}%"
            if row["expected_roi_own_close"] is not None
            else "     -"
        )
        print(
            f"{row['strategy']:26s} {row['n']:6d} {row['roi'] * 100:+7.2f}% {ci_text} "
            f"{expected} {own:>10s} {row['clv'] * 100:+6.2f} {row['hit_rate'] * 100:5.1f}  {row['books'] or '-'}"
        )
    print(
        "\nexpROI = mean(CLV_prob x entry_odds), the ROI implied by Pinnacle's "
        "de-vigged closing line.\nexpROI@own = the same against the entry book's "
        "own de-vigged close. When expROI is clearly positive but expROI@own is "
        "not, the gain is a snapshot mismatch between two books, not a price you "
        "could have captured."
    )
    return 0


def _calibration(joined: pd.DataFrame) -> dict[str, float] | None:
    """Log loss and Brier for the model and Pinnacle's close on joined rows."""
    outcomes = ["p_home", "p_draw", "p_away"]
    model_ll = close_ll = 0.0
    model_brier = close_brier = 0.0
    scored = 0
    for row in joined.itertuples(index=False):
        index = int(getattr(row, "result_index"))
        one_hot = [0.0, 0.0, 0.0]
        one_hot[index] = 1.0
        model_vector = [getattr(row, column) for column in outcomes]
        close_vector = [getattr(row, column) for column in
                        ("close_home", "close_draw", "close_away")]
        if any(value is None for value in (*model_vector, *close_vector)):
            continue
        scored += 1
        model_ll -= math.log(max(1e-9, model_vector[index]))
        close_ll -= math.log(max(1e-9, close_vector[index]))
        model_brier += sum(
            (value - target) ** 2 for value, target in zip(model_vector, one_hot)
        )
        close_brier += sum(
            (value - target) ** 2 for value, target in zip(close_vector, one_hot)
        )
    if not scored:
        return None
    return {
        "n": scored,
        "model_log_loss": model_ll / scored,
        "close_log_loss": close_ll / scored,
        "model_brier": model_brier / scored,
        "close_brier": close_brier / scored,
    }


def _conditional_information(joined: pd.DataFrame) -> dict[str, object]:
    """Does the model add information beyond Pinnacle's closing price?

    Fits ``won ~ logit(close_prob) + logit(model_prob)`` on all three outcomes
    of every match. The interval is match-clustered: each match contributes one
    influence pseudo-value, so the three correlated outcomes of one match never
    count as independent draws. A match-level bootstrap reproduces it.
    """
    from .football_eval import _cluster_interval
    from .football_markets import _fit_fractional, _logit

    records: list[tuple[str, float, float, float]] = []
    for row in joined.itertuples(index=False):
        index = int(row.result_index)
        close = (row.close_home, row.close_draw, row.close_away)
        probs = (row.p_home, row.p_draw, row.p_away)
        for position in range(3):
            records.append(
                (
                    row.match_id,
                    float(close[position]),
                    float(probs[position]),
                    float(position == index),
                )
            )
    frame = pd.DataFrame(
        records, columns=["match_id", "close_prob", "model_prob", "won"]
    ).dropna()
    result: dict[str, object] = {
        "coefficient": None,
        "coefficient_ci": None,
        "events": int(frame["match_id"].nunique()),
    }
    if len(frame) < 30 or frame["won"].nunique() < 2:
        return result
    slopes = np.column_stack(
        [
            _logit(frame["close_prob"].to_numpy(dtype=float)),
            _logit(frame["model_prob"].to_numpy(dtype=float)),
        ]
    )
    target = frame["won"].to_numpy(dtype=float)
    model = _fit_fractional(slopes, target)
    coefficient = float(model.coef_[0][1])
    design = np.column_stack([np.ones(len(frame)), slopes])
    probability = model.predict_proba(slopes)[:, 1]
    weight = probability * (1.0 - probability)
    bread = design.T @ (design * weight[:, None]) + np.diag([0.0, 1.0, 1.0])
    try:
        inverse = np.linalg.inv(bread)
    except np.linalg.LinAlgError:
        return result
    score = design * (target - probability)[:, None]
    per_match = pd.DataFrame(
        {"match_id": frame["match_id"], "shift": (score @ inverse)[:, 2]}
    )
    per_match = (
        per_match.groupby("match_id", sort=False)["shift"].sum().reset_index()
    )
    clusters = len(per_match)
    per_match["shift"] = clusters * (
        per_match["shift"] - per_match["shift"].mean()
    )
    interval = _cluster_interval(per_match, "shift")
    result["coefficient"] = coefficient
    result["coefficient_ci"] = (
        (coefficient + interval[0], coefficient + interval[1])
        if interval is not None
        else None
    )
    return result


def _football_model_by_division(
    ctx: AppContext,
    args: argparse.Namespace,
    quotes: pd.DataFrame,
    matches: pd.DataFrame,
) -> int:
    from .football_model import run_model_strategy, walk_forward
    from .soccer_v2 import load_soccer_rich

    leagues = list(ctx.config.data.football_leagues)
    rich = load_soccer_rich(ctx, leagues)
    spec = StrategySpec(
        "model value@best 2%",
        price_book="best",
        edge_threshold=0.02,
        selection="value",
        devig_method=args.devig,
    )
    rows: list[dict[str, object]] = []
    joined_parts: list[pd.DataFrame] = []
    bet_parts: list[pd.DataFrame] = []
    for league in leagues:
        league_quotes = quotes[quotes["league"] == league]
        league_matches = matches[matches["league"] == league]
        row: dict[str, object] = {
            "division": league,
            "code": DIVISIONS.get(league, "-"),
            "n": 0,
            "model_log_loss": None,
            "close_log_loss": None,
            "coefficient": None,
            "coefficient_ci": None,
            "expected_roi_own_close": None,
            "roi": None,
            "roi_ci": None,
            "bets": 0,
        }
        rows.append(row)
        frame = rich.get(league)
        if frame is None or frame.empty or league_quotes.empty:
            continue
        probs = walk_forward(
            {league: frame},
            league_quotes,
            league_matches,
            start_season=args.start_season,
            verbose=False,
        )
        if probs.empty:
            continue
        fair = fair_probabilities(
            league_quotes, "ps", "close", method=args.devig
        ).rename(
            columns={
                "p_home": "close_home",
                "p_draw": "close_draw",
                "p_away": "close_away",
            }
        )
        joined = probs.merge(fair.reset_index(), on="match_id", how="inner").merge(
            league_matches[["match_id", "outcome"]].rename(
                columns={"outcome": "result_index"}
            ),
            on="match_id",
            how="inner",
        )
        row["n"] = int(len(joined))
        calibration = _calibration(joined)
        if calibration is not None:
            row["model_log_loss"] = calibration["model_log_loss"]
            row["close_log_loss"] = calibration["close_log_loss"]
        information = _conditional_information(joined)
        row["coefficient"] = information["coefficient"]
        row["coefficient_ci"] = information["coefficient_ci"]
        bets = run_model_strategy(league_quotes, league_matches, probs, spec)
        row["expected_roi_own_close"] = expected_roi_own_close(
            bets, league_quotes, method=args.devig
        )
        if not bets.empty:
            summary = summarize(bets)
            row["bets"] = summary["n"]
            row["roi"] = summary["roi"]
            row["roi_ci"] = summary["roi_ci"]
        if not joined.empty:
            joined_parts.append(joined)
        if not bets.empty:
            bet_parts.append(bets)

    pooled: dict[str, object] | None = None
    if joined_parts:
        pooled_joined = pd.concat(joined_parts, ignore_index=True)
        pooled = {
            "division": "pooled",
            "code": "-",
            "n": int(len(pooled_joined)),
            "model_log_loss": None,
            "close_log_loss": None,
            "coefficient": None,
            "coefficient_ci": None,
            "expected_roi_own_close": None,
            "roi": None,
            "roi_ci": None,
            "bets": 0,
        }
        calibration = _calibration(pooled_joined)
        if calibration is not None:
            pooled["model_log_loss"] = calibration["model_log_loss"]
            pooled["close_log_loss"] = calibration["close_log_loss"]
        information = _conditional_information(pooled_joined)
        pooled["coefficient"] = information["coefficient"]
        pooled["coefficient_ci"] = information["coefficient_ci"]
        if bet_parts:
            pooled_bets = pd.concat(bet_parts, ignore_index=True)
            summary = summarize(pooled_bets)
            pooled["bets"] = summary["n"]
            pooled["roi"] = summary["roi"]
            pooled["roi_ci"] = summary["roi_ci"]
            pooled["expected_roi_own_close"] = expected_roi_own_close(
                pooled_bets, quotes, method=args.devig
            )

    if args.json:
        payload: dict[str, object] = {"divisions": rows}
        if pooled is not None:
            payload["pooled"] = pooled
        print(json.dumps(payload, indent=2, default=str))
        return 0

    print(
        f"{'division':16s} {'code':>5s} {'n':>6s} {'modelLL':>8s} "
        f"{'closeLL':>8s} {'coef':>7s} {'coef 95% CI':>18s} "
        f"{'expROI@own':>10s} {'ROI':>8s} {'bets':>6s}"
    )
    for row in rows + ([pooled] if pooled is not None else []):
        ci = row["coefficient_ci"]
        ci_text = (
            f"[{ci[0]:+.3f},{ci[1]:+.3f}]"
            if isinstance(ci, tuple)
            else "-"
        )
        model_ll = row["model_log_loss"]
        close_ll = row["close_log_loss"]
        coefficient = row["coefficient"]
        own = row["expected_roi_own_close"]
        roi = row["roi"]
        model_text = f"{model_ll:8.4f}" if isinstance(model_ll, float) else "-"
        close_text = f"{close_ll:8.4f}" if isinstance(close_ll, float) else "-"
        coef_text = f"{coefficient:+7.3f}" if isinstance(coefficient, float) else "-"
        own_text = f"{own * 100:+8.2f}%" if isinstance(own, float) else "-"
        roi_text = f"{roi * 100:+7.2f}%" if isinstance(roi, float) else "-"
        print(
            f"{row['division']:16s} {row['code']:>5s} {row['n']:6d} "
            f"{model_text:>8s} {close_text:>8s} {coef_text:>7s} "
            f"{ci_text:>18s} {own_text:>10s} {roi_text:>8s} {row['bets']:6d}"
        )
    print(
        "\nEach division gets its own Poisson state, so a Championship attack is "
        "never compared against a Premier League defence. n is out-of-sample "
        "matches with a Pinnacle close; the coefficient comes from "
        "won ~ logit(close) + logit(model) over all three outcomes with a "
        "match-clustered 95% CI. At or below zero the model adds nothing beyond "
        f"the price. expROI@own is the `{spec.name}` selection at the best "
        "obtainable price, measured against the entry book's own de-vigged "
        "close."
    )
    return 0


def cmd_football_model(ctx: AppContext, args: argparse.Namespace) -> int:
    from .football_model import run_model_strategy, walk_forward
    from .soccer_v2 import load_soccer_rich

    quotes = load_quotes(ctx)
    matches = load_matches(ctx)
    if quotes.empty or matches.empty:
        print("no football data; run `paperlab football-backtest --fetch` first")
        return 1
    if args.by_division:
        return _football_model_by_division(ctx, args, quotes, matches)
    rich = load_soccer_rich(ctx)
    probs = walk_forward(
        rich, quotes, matches, start_season=args.start_season, verbose=False
    )
    if probs.empty:
        print("no walk-forward predictions")
        return 1

    fair = fair_probabilities(quotes, "ps", "close", method=args.devig).rename(
        columns={"p_home": "close_home", "p_draw": "close_draw", "p_away": "close_away"}
    )
    joined = probs.merge(
        fair.reset_index(), on="match_id", how="inner"
    ).merge(
        matches[["match_id", "outcome"]].rename(columns={"outcome": "result_index"}),
        on="match_id",
        how="inner",
    )
    calibration = _calibration(joined)

    specs = [
        StrategySpec(
            name, price_book=book, edge_threshold=threshold,
            selection=selection, devig_method=args.devig,
        )
        for name, book, threshold, selection in (
            ("model favourite@ps 2%", "ps", 0.02, "favourite"),
            ("model value@ps 2%", "ps", 0.02, "value"),
            ("model value@ps 5%", "ps", 0.05, "value"),
            ("model value@best 2%", "best", 0.02, "value"),
            ("model longshot@ps 2%", "ps", 0.02, "longshot"),
        )
    ]
    rows: list[dict[str, Any]] = []
    for spec in specs:
        bets = run_model_strategy(quotes, matches, probs, spec)
        summary = summarize(bets)
        rows.append(
            {
                "strategy": spec.name,
                "n": summary["n"],
                "roi": summary["roi"],
                "roi_ci": summary["roi_ci"],
                "expected_roi": expected_roi(bets),
                "expected_roi_own_close": expected_roi_own_close(
                    bets, quotes, method=args.devig
                ),
                "clv": summary["clv_mean"],
                "hit_rate": summary["hit_rate"],
            }
        )
    if args.json:
        print(json.dumps({"calibration": calibration, "strategies": rows}, indent=2, default=str))
        return 0
    if calibration:
        print(
            f"walk-forward calibration (n={calibration['n']}): "
            f"model log loss {calibration['model_log_loss']:.4f} vs close "
            f"{calibration['close_log_loss']:.4f} | model Brier "
            f"{calibration['model_brier']:.4f} vs close {calibration['close_brier']:.4f}"
        )
    print()
    print(
        f"{'strategy':26s} {'n':>6s} {'ROI':>8s} {'ROI 95% CI':>17s} "
        f"{'expROI':>7s} {'expROI@own':>10s} {'CLV':>7s} {'hit':>6s}"
    )
    for row in rows:
        ci = row["roi_ci"]
        ci_text = f"[{ci[0] * 100:+6.1f},{ci[1] * 100:+6.1f}]" if ci else "      -      "
        expected = (
            f"{row['expected_roi'] * 100:+6.2f}%"
            if row["expected_roi"] is not None
            else "     -"
        )
        own = (
            f"{row['expected_roi_own_close'] * 100:+6.2f}%"
            if row["expected_roi_own_close"] is not None
            else "     -"
        )
        print(
            f"{row['strategy']:26s} {row['n']:6d} {row['roi'] * 100:+7.2f}% {ci_text} "
            f"{expected} {own:>10s} {row['clv'] * 100:+6.2f} {row['hit_rate'] * 100:5.1f}"
        )
    print(
        "\nThe model is fitted on all matches before each season and predicts "
        "that season only. expROI tracks realised ROI when the probabilities "
        "are genuinely worse than the close; it diverges when the result is a "
        "snapshot artifact."
    )
    return 0


def cmd_football_capture(ctx: AppContext, args: argparse.Namespace) -> int:
    from .football_live import record_sharp, record_unibet, summarize_live

    unibet_rows = record_unibet(ctx)
    sharp_rows = 0 if args.no_sharp else record_sharp(ctx)
    payload = {
        "recorded": {"unibet": unibet_rows, "pinnacle": sharp_rows},
        "summary": summarize_live(ctx, hours=args.hours),
    }
    print(json.dumps(payload, indent=2, default=str))
    return 0


def cmd_unibet_scan(ctx: AppContext, args: argparse.Namespace) -> int:
    from .unibet_scan import (
        BAND_LABELS,
        PRIMARY_MARKETS,
        fetch_offers,
        find_arbitrage,
        margin_by_price_band,
        market_margins,
        parse_markets,
        store,
    )

    sports = ["football", "tennis"] if args.sport == "all" else [args.sport]
    report: dict[str, Any] = {"sports": {}, "arbitrage": [], "stored_rows": 0}
    sport_summary: list[dict[str, Any]] = []

    def records(table: pd.DataFrame) -> list[dict[str, Any]]:
        return (
            table.astype(object).where(pd.notna(table), None).to_dict("records")
        )

    for sport in sports:
        try:
            offers = fetch_offers(sport)
        except Exception as error:  # noqa: BLE001 - one sport must not kill the scan
            print(f"warning: {sport} fetch failed: {error}")
            continue
        frame = parse_markets(offers, sport)
        inserted = store(frame, ctx)
        report["stored_rows"] += inserted
        if sport == "football":
            # Free: the same Kambi frame that was just fetched supplies a
            # per-competition 1X2 margin for every league Unibet lists, which is
            # how the threshold stops being a hardcoded guess.
            from .valuebet import store_margins

            store_margins(frame, ctx)
        margins = market_margins(frame)
        bands = margin_by_price_band(frame)
        arbitrage = find_arbitrage(frame)
        sport_summary.extend(records(margins["by_sport"]))
        report["sports"][sport] = {
            "captured_at": frame.attrs.get("captured_at"),
            "events": int(frame["event_id"].nunique()) if not frame.empty else 0,
            "outcomes": int(len(frame)),
            "stored_rows": inserted,
            "primary_market": PRIMARY_MARKETS.get(sport),
            "margins": {
                name: records(table) for name, table in margins.items()
            },
            "price_bands": {
                name: records(table) for name, table in bands.items()
            },
            "arbitrage": arbitrage,
        }
        report["arbitrage"].extend(arbitrage)
    if not report["sports"]:
        print("unibet-scan: no sport could be fetched")
        return 1
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0

    def table(
        rows: list[dict[str, Any]],
        key: str,
        title: str,
        limit: int | None = None,
    ) -> None:
        ordered = sorted(rows, key=lambda row: (-int(row["n"]), str(row.get(key) or "")))
        shown = ordered if limit is None else ordered[:limit]
        print(f"\n{title}")
        print(f"{key:<30s} {'n':>5s} {'median':>8s} {'mean':>8s} {'per-side':>9s}")
        for row in shown:
            name = str(row.get(key) or "-")[:30]
            print(
                f"{name:<30s} {int(row['n']):5d} {row['median']:8.4f} "
                f"{row['mean']:8.4f} {row['margin'] * 100:8.2f}%"
            )
        if len(ordered) > len(shown):
            print(f"  (+{len(ordered) - len(shown)} more in --json)")

    print(
        f"Unibet (Kambi) margin scan | stored {report['stored_rows']} new rows "
        "in data/unibet_scan.db"
    )
    for sport in sports:
        block = report["sports"].get(sport)
        if block is not None:
            print(
                f"\n{sport}: {block['events']} events, {block['outcomes']} "
                f"outcome rows | captured {block['captured_at']}"
            )
    table(sport_summary, "sport", "per-sport, all measurable markets")
    for sport in sports:
        block = report["sports"].get(sport)
        if block is None:
            continue
        table(
            block["margins"]["by_market"],
            "market",
            f"{sport} | per-market, all events",
        )
    for sport in sports:
        block = report["sports"].get(sport)
        if block is None:
            continue
        primary = block["primary_market"]
        countries = [
            row
            for row in block["margins"]["by_country"]
            if primary is None or row["market"] == primary
        ]
        table(countries, "country", f"{sport} | {primary} by country")
        competitions = [
            row
            for row in block["margins"]["by_competition"]
            if primary is None or row["market"] == primary
        ]
        table(
            competitions,
            "competition",
            f"{sport} | {primary} by competition (top 20 by markets)",
            limit=20,
        )
    for sport in sports:
        block = report["sports"].get(sport)
        if block is None:
            continue
        three = {row["band"]: row for row in block["price_bands"]["3-way"]}
        two = {row["band"]: row for row in block["price_bands"]["2-way"]}
        print(
            f"\n{sport} price-band allocation "
            "(median overround; selections bucketed by their own price)"
        )
        print(
            f"{'band':<10s} {'3-way sel':>9s} {'median':>8s} "
            f"{'2-way sel':>9s} {'median':>8s}"
        )
        for band in BAND_LABELS:
            three_row, two_row = three[band], two[band]
            three_median, two_median = three_row["median"], two_row["median"]
            print(
                f"{band:<10s} {int(three_row['selections']):9d} "
                f"{'-' if pd.isna(three_median) else f'{three_median:8.4f}'} "
                f"{int(two_row['selections']):9d} "
                f"{'-' if pd.isna(two_median) else f'{two_median:8.4f}'}"
            )
    print(
        "\narbitrage: fully OPEN markets priced below 1.0 "
        "(a single-bookmaker Dutch book)"
    )
    if not report["arbitrage"]:
        print("  none")
    else:
        for arb in report["arbitrage"]:
            print(
                f"  {arb['sport']} | {arb['event_name']} | {arb['market']} "
                f"overround={arb['overround']:.4f} "
                f"profit={arb['profit'] * 100:.2f}%"
            )
            for selection, stake in arb["stakes"].items():
                print(
                    f"      {selection:<28s} "
                    f"price={arb['prices'][selection]:.3f} "
                    f"stake={stake * 100:6.2f}%"
                )
    return 0


def cmd_football_markets(ctx: AppContext, args: argparse.Namespace) -> int:
    from .football_markets import (
        MarketSpec,
        calibrated_strategy,
        conditional_information,
        download_market_leagues,
        load_market_frames,
        load_two_way_quotes,
        market_margins,
        run_market_strategy,
        selection_table,
        strategy_table,
        summarize_bets,
    )
    from .football_model import walk_forward_rates
    from .soccer_v2 import load_soccer_rich

    if args.fetch:
        download_market_leagues(ctx)
    quotes = load_quotes(ctx)
    matches = load_matches(ctx)
    if quotes.empty or matches.empty:
        print("no football data; run `paperlab football-backtest --fetch` first")
        return 1
    rich = {**load_soccer_rich(ctx), **load_market_frames(ctx)}
    rates = walk_forward_rates(
        rich, quotes, matches, by_league=True, verbose=False
    )
    two_way = load_two_way_quotes(ctx)
    if rates.empty or two_way.empty:
        print("no walk-forward rates or two-way quotes")
        return 1

    payload: dict[str, Any] = {"margins": market_margins(two_way).to_dict("records")}
    for market in ("totals", "handicap"):
        raw = run_market_strategy(
            two_way,
            rates,
            MarketSpec(
                name=f"{market} raw",
                market=market,
                price_book="best",
                edge_threshold=0.02,
            ),
        )
        raw_summary = summarize_bets(raw)
        table = strategy_table(two_way, rates, market, "best")
        blend = calibrated_strategy(table, threshold=args.threshold)
        blend_summary = summarize_bets(blend)
        info = conditional_information(selection_table(two_way, rates, market))
        payload[market] = {
            "raw": raw_summary,
            "blend": blend_summary,
            "information": info,
        }
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
        return 0

    print("Market margins (mean overround):")
    for row in payload["margins"]:
        print(
            f"  {row['market']:9s} {row['book']:4s} {row['phase']:5s} "
            f"n={row['events']:5d} margin={row['margin'] * 100:5.2f}%"
        )
    print()
    print(
        f"{'test':28s} {'n':>6s} {'ROI':>8s} {'ROI 95% CI':>17s} "
        f"{'hit':>6s} {'push':>6s}"
    )
    for market in ("totals", "handicap"):
        for label, summary in (
            ("raw model @ best", payload[market]["raw"]),
            ("calibrated blend @ best", payload[market]["blend"]),
        ):
            ci = summary["roi_ci"]
            ci_text = (
                f"[{ci[0] * 100:+6.1f},{ci[1] * 100:+6.1f}]" if ci else "      -      "
            )
            print(
                f"{market + ' ' + label:28s} {summary['n']:6d} "
                f"{summary['roi'] * 100:+7.2f}% {ci_text} "
                f"{summary['hit_rate'] * 100:5.1f} {summary['push_rate'] * 100:5.1f}"
            )
        info = payload[market]["information"]
        print(
            f"  information given the close: market "
            f"{info['market_coefficient']:.3f}, model "
            f"{info['model_coefficient'] if info['model_coefficient'] is None else round(info['model_coefficient'], 3)} "
            f"(n={info['n']})"
        )
    print(
        "\nThe calibrated blend refits the market/model weights on prior seasons "
        "only. A positive model coefficient means the scoreline model adds "
        "information the price lacks; ROI still has to clear that market's margin."
    )
    return 0


def cmd_football_lineups(ctx: AppContext, args: argparse.Namespace) -> int:
    from .football_model import fit_poisson_state, predict_state
    from .fotmob import DEFAULT_SEASONS, LEAGUES, download, load_dataset
    from .lineup_model import (
        align_to_market,
        load_market_frame,
        score_predictions,
        walk_forward_player,
    )

    leagues = [
        item.strip()
        for item in (args.leagues or ",".join(LEAGUES)).split(",")
        if item.strip()
    ]
    seasons = [
        item.strip()
        for item in (args.seasons or ",".join(DEFAULT_SEASONS)).split(",")
        if item.strip()
    ]
    if args.fetch:
        print(download(ctx, leagues=leagues, seasons=seasons, workers=4))
    matches, lineups = load_dataset(ctx)
    if matches.empty or lineups.empty:
        print("no FotMob data; run `paperlab football-lineups --fetch` first")
        return 1
    matches = matches[
        matches["league"].isin(leagues) & matches["season"].isin(seasons)
    ]
    lineups = lineups[
        lineups["league"].isin(leagues) & lineups["season"].isin(seasons)
    ]
    test_season = args.test_season or max(seasons)
    rows: list[dict[str, Any]] = []
    for league in leagues:
        league_matches = matches[matches["league"] == league]
        league_lineups = lineups[lineups["league"] == league]
        if league_matches.empty or league_lineups.empty:
            continue
        prior = sorted(
            season
            for season in league_matches["season"].unique()
            if season < test_season
        )
        if not prior:
            continue
        train_through = prior[-1]
        market = load_market_frame(ctx, league)
        if market.empty:
            continue
        aligned = align_to_market(league_matches, market)
        if aligned.empty:
            continue
        probs = walk_forward_player(
            league_matches,
            league_lineups,
            train_through=train_through,
            alpha=args.alpha,
        )
        player = score_predictions(probs, aligned, market.reset_index(drop=True))

        train = league_matches[league_matches["season"] <= train_through]
        test = league_matches[league_matches["season"] == test_season]
        team = {"n": 0}
        if not train.empty and not test.empty:
            frame = pd.DataFrame(
                {
                    "date": pd.to_datetime(train["date"]),
                    "home_team": train["home_team"],
                    "away_team": train["away_team"],
                    "home_goals": train["home_goals"],
                    "away_goals": train["away_goals"],
                    "home_xg": np.nan,
                    "away_xg": np.nan,
                }
            )
            state = fit_poisson_state(
                frame, pd.Timestamp(test["date"].min()), alpha=1e-4
            )
            predictions = []
            for match in test.itertuples(index=False):
                p_home, p_draw, p_away = predict_state(
                    state, match.home_team, match.away_team, pd.Timestamp(match.date)
                )
                predictions.append(
                    {
                        "match_id": match.match_id,
                        "date": pd.Timestamp(match.date),
                        "home_team": match.home_team,
                        "away_team": match.away_team,
                        "p_home": p_home,
                        "p_draw": p_draw,
                        "p_away": p_away,
                        "season": match.season,
                    }
                )
            team = score_predictions(
                pd.DataFrame(predictions), aligned, market.reset_index(drop=True)
            )
        rows.append(
            {
                "league": league,
                "n": player.get("n", 0),
                "player_ll": player.get("model_log_loss"),
                "team_ll": team.get("model_log_loss"),
                "market_ll": player.get("market_log_loss"),
                "coef": player.get("model_coefficient"),
            }
        )

    if not rows:
        print("no evaluable league-season; check coverage with --fetch")
        return 1
    print(
        f"\n{'league':12s} {'n':>5s} {'player LL':>10s} {'team LL':>9s} "
        f"{'market LL':>10s} {'coef|mkt':>9s}"
    )
    for row in rows:
        print(
            f"{row['league']:12s} {row['n']:5d} "
            f"{(row['player_ll'] if row['player_ll'] is not None else float('nan')):10.4f} "
            f"{(row['team_ll'] if row['team_ll'] is not None else float('nan')):9.4f} "
            f"{(row['market_ll'] if row['market_ll'] is not None else float('nan')):10.4f} "
            f"{(row['coef'] if row['coef'] is not None else float('nan')):9.3f}"
        )
    total = sum(row["n"] for row in rows)
    if total:
        def weighted(key: str) -> float:
            values = [row[key] for row in rows if row[key] is not None]
            counts = [row["n"] for row in rows if row[key] is not None]
            return sum(v * c for v, c in zip(values, counts)) / sum(counts) if counts else float("nan")
        print(
            f"{'pooled':12s} {total:5d} {weighted('player_ll'):10.4f} "
            f"{weighted('team_ll'):9.4f} {weighted('market_ll'):10.4f}"
        )
    print(
        "\nGate: the player model must beat the team-level model on the same "
        "holdout before this direction continues."
    )
    return 0


def cmd_valuebet_sports(ctx: AppContext, args: argparse.Namespace) -> int:
    from .sharp import fetch_sports

    sports = fetch_sports()
    if not sports:
        print(
            "valuebet-sports: no sports returned; put "
            f"THE_ODDS_API_KEY in {ctx.root / '.env'}"
        )
        return 1
    if args.json:
        print(json.dumps(sports, indent=2))
        return 0
    prefix = args.prefix or ""
    rows = [s for s in sports if s["key"].startswith(prefix)]
    print(f"{'key':38s} {'active':>7s}  title")
    for row in rows:
        print(f"{row['key']:38s} {str(row['active']):>7s}  {row['title']}")
    print(f"\n{len(rows)} keys (prefix {prefix!r}); /sports costs no credits")
    return 0


def cmd_valuebet_scan(ctx: AppContext, args: argparse.Namespace) -> int:
    from .sharp import fetch_market_quotes, fetch_sports
    from .unibet_scan import fetch_offers, parse_markets
    from .valuebet import (
        active_competitions,
        build_candidates,
        competition_sport_keys,
        last_capture,
        measured_margins,
        store_candidates,
        store_capture,
        store_margins,
        store_quotes,
    )

    if args.min_hours:
        previous = last_capture(ctx)
        if previous is not None:
            age = (
                datetime.now(timezone.utc) - previous
            ).total_seconds() / 3600.0
            if age < args.min_hours:
                print(
                    f"valuebet-scan: last capture {age:.1f}h ago, "
                    f"min interval {args.min_hours}h; skipping to save credits"
                )
                return 0

    sports = ["football", "tennis"] if args.sport == "all" else [args.sport]
    cushion = ctx.config.data.valuebet_cushion
    football_keys = list(ctx.config.data.odds_sport_keys)
    explicit_keys = [
        part.strip() for part in str(args.sport_keys or "").split(",") if part.strip()
    ]
    markets = ",".join(
        dict.fromkeys(
            part.strip() for part in str(args.markets).split(",") if part.strip()
        )
    ) or "h2h"
    market_count = len(markets.split(","))
    summary: list[dict[str, Any]] = []
    fetched_keys: list[str] = []
    remaining: int | None = None
    spent = 0
    margin_overrides = measured_margins(ctx)
    for sport in sports:
        try:
            unibet_frame = parse_markets(fetch_offers(sport), sport)
        except Exception as error:  # noqa: BLE001 - one sport must not kill the scan
            print(f"warning: unibet {sport} fetch failed: {error}")
            continue
        store_margins(unibet_frame, ctx)
        if explicit_keys:
            keys = list(explicit_keys)
        elif sport == "tennis":
            keys = [
                row["key"]
                for row in fetch_sports()
                if row["key"].startswith("tennis_") and row["active"]
            ]
        else:
            keys = football_keys
        if not keys:
            print(f"warning: no odds-api sport keys for {sport}; unibet only")
            continue
        # The join needs a same-day fixture, and The Odds API returns a
        # competition's future fixtures even when it does not play today. Without
        # this filter a dead day still costs one credit per competition and can
        # match nothing.
        if sport == "football" and not explicit_keys:
            mapping = competition_sport_keys(ctx)
            todays = active_competitions(
                unibet_frame,
                unibet_frame.attrs.get("captured_at") or datetime.now(timezone.utc),
            )
            if mapping:
                wanted: list[str] = []
                for key in keys:
                    competitions = {
                        name for name, value in mapping.items() if value == key
                    }
                    if not competitions or competitions & todays:
                        wanted.append(key)
                if not wanted:
                    print(
                        "valuebet-scan: none of the tracked competitions has a "
                        "fixture today; no credits spent"
                    )
                    continue
                keys = wanted
        result = fetch_market_quotes(keys, markets=markets)
        if result.requests_remaining is not None:
            remaining = result.requests_remaining
        if result.warning:
            print(f"warning: {result.warning}")
            continue
        fetched_keys.extend(key for key in keys if key not in fetched_keys)
        spent += int(result.requests_used) * market_count
        candidates = build_candidates(
            unibet_frame,
            result.quotes,
            cushion=cushion,
            margin_overrides=margin_overrides,
        )
        store_quotes(result.quotes, ctx)
        stored = store_candidates(candidates, ctx)
        stats = dict(candidates.attrs.get("stats") or {})
        summary.append(
            {
                "sport": sport,
                "sport_keys": len(keys),
                "candidates": int(len(candidates)),
                "value": int(candidates["is_value"].sum())
                if not candidates.empty
                else 0,
                "stored": stored,
                **stats,
            }
        )
        if not candidates.empty:
            top = candidates.sort_values("edge", ascending=False).head(10)
            print(f"\n{sport}: top edges")
            print(
                f"{'event':34s} {'selection':18s} {'unibet':>7s} "
                f"{'fair':>6s} {'edge':>8s}  value"
            )
            for _, row in top.iterrows():
                name = f"{row['home']} v {row['away']}"[:34]
                selection = str(row["selection"])[:18]
                print(
                    f"{name:34s} {selection:18s} {row['unibet_price']:7.2f} "
                    f"{row['p_fair']:6.3f} {row['edge']:+8.2%}"
                    f"  {'yes' if bool(row['is_value']) else ''}"
                )
    if fetched_keys:
        store_capture(ctx, "scan", fetched_keys, markets, spent, remaining)
    if not summary:
        print("valuebet-scan: nothing captured")
        return 1
    print("\nsummary")
    print(
        f"{'sport':10s} {'keys':>4s} {'unibet':>7s} {'matched':>8s} "
        f"{'cand':>5s} {'value':>6s} {'stored':>7s}"
    )
    for row in summary:
        print(
            f"{row['sport']:10s} {row['sport_keys']:4d} "
            f"{row.get('unibet_events', 0):7d} {row.get('matched_events', 0):8d} "
            f"{row['candidates']:5d} {row['value']:6d} {row['stored']:7d}"
        )
    if remaining is not None:
        print(f"\nodds-api credits remaining: {remaining}")
    print(
        f"odds-api credits spent: {spent} "
        f"({len(fetched_keys)} keys x {market_count} markets)"
    )
    if args.json:
        print(json.dumps(summary, indent=2, default=str))
    return 0


def cmd_valuebet_prune(ctx: AppContext, args: argparse.Namespace) -> int:
    from .valuebet import prune_quotes

    result = prune_quotes(ctx, days=args.days)
    freed = max(0, result["bytes_before"] - result["bytes_after"]) / 1e6
    print(
        f"valuebet-prune: deleted {result['deleted']} quotes older than "
        f"{args.days} days; {result['bytes_before']/1e6:.1f} MB -> "
        f"{result['bytes_after']/1e6:.1f} MB (freed {freed:.1f} MB"
        f"{', vacuumed' if result['vacuumed'] else ''})"
    )
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_valuebet_report(ctx: AppContext, args: argparse.Namespace) -> int:
    from .valuebet import report

    payload = report(ctx)
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
        return 0
    if not payload.get("candidates"):
        print("valuebet-report: no stored candidates; run `valuebet-scan` first")
        return 1
    def cell(value: Any, spec: str) -> str:
        if isinstance(value, dict):
            value = value.get("mean")
        try:
            return format(float(value), spec)
        except (TypeError, ValueError):
            return " " * len(format(0.0, spec))

    print(
        f"candidates={payload['candidates']} value={payload['value']} "
        f"with_an_unibet_close={payload.get('clv_price', {}).get('n', 0)}"
        f" (coverage {payload.get('clv_price', {}).get('n', 0) / payload['value'] * 100:.0f}%)"
        if payload.get("value")
        else f"candidates={payload['candidates']} value=0"
    )
    print(
        f"clv_price is Unibet entry vs Unibet close; edge_vs_sharp is "
        f"Unibet entry vs the Pinnacle close and is not CLV"
    )
    for block_name in ("by_competition", "by_sport", "by_market"):
        block = payload.get(block_name) or {}
        if not block:
            continue
        print(f"\n{block_name}")
        print(
            f"{'label':28s} {'n_clv':>5s} {'mean_edge':>10s} "
            f"{'clv_prob':>9s} {'clv_price':>10s} {'vs_sharp':>9s}  "
            f"clv_price 95% CI"
        )
        for label, row in block.items():
            ci = (row.get("clv_price") or {}).get("ci") if isinstance(row.get("clv_price"), dict) else None
            ci_text = (
                f"[{ci[0]:+.3%}, {ci[1]:+.3%}]" if isinstance(ci, list) and len(ci) == 2 else "-"
            )
            count = (row.get("clv_price") or {}).get("n", 0) if isinstance(row.get("clv_price"), dict) else 0
            print(
                f"{str(label)[:28]:28s} {int(count):5d} "
                f"{cell(row.get('mean_edge'), '.3%'):>10s} "
                f"{cell(row.get('clv_prob'), '.3%'):>9s} "
                f"{cell(row.get('clv_price'), '.3%'):>10s} "
                f"{cell(row.get('edge_vs_sharp'), '.3%'):>9s}  {ci_text}"
            )

    realised = payload.get("realised") or {}
    print("\nrealised")
    print(
        f"settled={realised.get('n', 0)} won={realised.get('won', 0)} "
        f"lost={realised.get('lost', 0)} push={realised.get('push', 0)}"
    )
    print(
        f"yield={_percent(realised.get('yield'))} "
        f"{_ci_text(realised.get('profit_ci'))}"
    )
    by_competition = realised.get("by_competition") or {}
    if by_competition:
        print(
            f"{'label':28s} {'n':>5s} {'won':>4s} {'lost':>5s} "
            f"{'push':>5s} {'yield':>9s}  yield 95% CI"
        )
        for label, row in by_competition.items():
            print(
                f"{str(label)[:28]:28s} {int(row.get('n', 0)):5d} "
                f"{int(row.get('won', 0)):4d} {int(row.get('lost', 0)):5d} "
                f"{int(row.get('push', 0)):5d} "
                f"{cell(row.get('yield'), '+.3%'):>9s}  "
                f"{_ci_text(row.get('profit_ci'))}"
            )

    credits = payload.get("credits") or {}
    print(
        f"\ncredits (last {credits.get('days', 0)} days): "
        f"spent={credits.get('spent_total', 0)} "
        f"remaining={credits.get('remaining')}"
    )
    for kind, spent in (credits.get("spent") or {}).items():
        print(f"  {kind:10s} {spent:5d}")
    return 0


def _ci_text(summary: Any) -> str:
    ci = (summary or {}).get("ci") if isinstance(summary, dict) else None
    if isinstance(ci, list) and len(ci) == 2:
        return f"95% CI [{ci[0]:+.3%}, {ci[1]:+.3%}]"
    return "95% CI -"


def _percent(value: Any) -> str:
    try:
        return format(float(value), "+.3%")
    except (TypeError, ValueError):
        return "-"


def cmd_valuebet_close(ctx: AppContext, args: argparse.Namespace) -> int:
    from .sharp import BOOK, fetch_market_quotes
    from .unibet_scan import fetch_offers, parse_markets
    from .valuebet import (
        UNIBET_BOOK,
        close_events,
        close_market_keys,
        store_capture,
        store_closes,
        unibet_closes,
    )

    targets = close_events(
        ctx, min_minutes=args.min_minutes, max_minutes=args.max_minutes
    )
    if targets.empty:
        print(
            "valuebet-close: no value bets in the "
            f"{args.min_minutes}-{args.max_minutes} min closing window"
        )
        return 0
    markets = args.markets or ",".join(close_market_keys(targets)) or "h2h"
    keys = list(dict.fromkeys(targets["sport_key"].dropna().astype(str)))
    event_ids = set(targets["event_id"].astype(str))
    if not keys:
        print("valuebet-close: closing targets have no sport key; nothing fetched")
        return 1
    result = fetch_market_quotes(keys, markets=markets)
    if result.warning:
        print(f"warning: {result.warning}")
        return 1
    sports = list(dict.fromkeys(targets["sport"].dropna().astype(str)))
    offers = []
    for sport in sports:
        for attempt in (1, 2):
            try:
                offers.append(parse_markets(fetch_offers(sport), sport))
                break
            except Exception as error:  # noqa: BLE001 - the sharp close is already bought
                if attempt == 2:
                    print(f"warning: unibet {sport} fetch failed twice: {error}")
                else:
                    continue
    book_frame = (
        pd.concat(offers, ignore_index=True)
        if offers
        else pd.DataFrame()
    )
    market_count = len(markets.split(","))
    spent = int(result.requests_used) * market_count
    stored = store_closes(result.quotes, ctx, event_ids=event_ids)
    book_stored = store_closes(
        unibet_closes(book_frame, targets),
        ctx,
        event_ids=event_ids,
        source=UNIBET_BOOK,
    )
    store_capture(ctx, "close", keys, markets, spent, result.requests_remaining)
    print(f"valuebet-close: markets={markets} events={len(event_ids)}")
    for key in keys:
        print(f"  {key}")
    print(f"closes stored: {stored} ({BOOK}); {book_stored} ({UNIBET_BOOK})")
    print(f"credits spent: {spent}; remaining: {result.requests_remaining}")
    if args.json:
        print(
            json.dumps(
                {
                    "sport_keys": keys,
                    "events": len(event_ids),
                    "markets": markets,
                    "stored": stored,
                    "unibet_stored": book_stored,
                    "credits_spent": spent,
                    "credits_remaining": result.requests_remaining,
                },
                indent=2,
                default=str,
            )
        )
    return 0


def _unibet_window_events(frame: pd.DataFrame, max_hours: float) -> int:
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return 0
    captured = pd.to_datetime(
        (getattr(frame, "attrs", None) or {}).get("captured_at"), utc=True
    )
    if pd.isna(captured):
        captured = pd.Timestamp.now(tz="UTC")
    starts = pd.to_datetime(frame["start_time"], utc=True, errors="coerce")
    imminent = (starts > captured) & (
        starts <= captured + pd.Timedelta(hours=float(max_hours))
    )
    return int(frame.loc[imminent, "event_id"].nunique())


def cmd_unibet_prices(ctx: AppContext, args: argparse.Namespace) -> int:
    from .unibet_scan import fetch_offers, parse_markets
    from .valuebet import snapshot_unibet_prices

    try:
        frame = parse_markets(fetch_offers("football"), "football")
    except Exception as error:  # noqa: BLE001 - a fetch failure must not break the cycle
        print(f"warning: unibet football fetch failed: {error}")
        return 1
    considered = _unibet_window_events(frame, args.max_hours)
    try:
        stored = snapshot_unibet_prices(frame, ctx, max_hours=args.max_hours)
    except Exception as error:  # noqa: BLE001 - the snapshot is free, never fatal
        print(f"warning: unibet price snapshot failed: {error}")
        return 1
    print(
        f"unibet-prices: events considered={considered} rows stored={stored} "
        f"window=next {args.max_hours:g}h (football, Kambi list view; "
        f"no Odds API credits)"
    )
    if args.json:
        print(
            json.dumps(
                {
                    "events": considered,
                    "rows": stored,
                    "max_hours": float(args.max_hours),
                },
                indent=2,
            )
        )
    return 0


def cmd_valuebet_clv_candidates(ctx: AppContext, args: argparse.Namespace) -> int:
    from .valuebet import candidate_clv_summary

    payload = candidate_clv_summary(ctx)
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
        return 0
    price = payload.get("clv_price") or {}
    prob = payload.get("clv_prob") or {}
    low, high = price.get("ci_low"), price.get("ci_high")
    price_ci = (
        f"95% CI [{float(low):+.3%}, {float(high):+.3%}]"
        if isinstance(low, (int, float)) and isinstance(high, (int, float))
        else "95% CI -"
    )
    print(
        f"candidates={payload.get('candidates', 0)} "
        f"eligible={payload.get('eligible', 0)} "
        f"matched={payload.get('n', 0)} "
        f"coverage={float(payload.get('coverage') or 0.0):.1%} of eligible"
    )
    print(
        f"clv_price mean={_percent(price.get('mean')):>9s} {price_ci} "
        f"n={int(price.get('n') or 0)}  <- the gate metric"
    )
    print(
        f"clv_prob  mean={_percent(prob.get('mean')):>9s} "
        f"n={int(prob.get('n') or 0)}  <- descriptive, not a gate input"
    )
    print(
        "clv_prob is not mechanically positive in this comparison: the entry "
        "fair price comes from Pinnacle while the close comes from Unibet, so "
        "the selection rule imposes no tautology and the measured value is "
        "evidence neither way; clv_price (Unibet entry/close-1 at the same "
        "book) is the metric that decides the gate"
    )
    rows = payload.get("by_competition") or []
    if rows:
        print("\nby competition")
        print(f"{'competition':28s} {'n':>5s} {'clv_price':>10s}")
        for row in rows:
            print(
                f"{str(row.get('competition') or 'unknown')[:28]:28s} "
                f"{int(row.get('n') or 0):5d} "
                f"{_percent(row.get('clv_price')):>10s}"
            )
    return 0


def cmd_backtest_value_rule(ctx: AppContext, args: argparse.Namespace) -> int:
    from pathlib import Path

    from .vbacktest import run_backtest, summary_lines

    payload = run_backtest(Path(ctx.root))
    if args.json:
        print(
            json.dumps(
                {
                    key: json.loads(frame.to_json(orient="records"))
                    for key, frame in payload.items()
                },
                indent=2,
            )
        )
        return 0
    print("\n".join(summary_lines(payload)).rstrip())
    return 0


def cmd_valuebet_settle(ctx: AppContext, args: argparse.Namespace) -> int:
    from .sharp import SCORES_CREDITS, fetch_scores
    from .valuebet import (
        credit_summary,
        last_run,
        pending_settlement,
        report,
        settle_from_scores,
        store_capture,
    )

    if getattr(args, "min_hours", 0.0):
        previous = last_run(ctx, "settle")
        if previous is not None:
            age = (
                datetime.now(timezone.utc) - previous
            ).total_seconds() / 3600.0
            if age < args.min_hours:
                print(
                    f"valuebet-settle: last sweep {age:.1f}h ago, "
                    f"min interval {args.min_hours}h; skipping to save credits"
                )
                return 0
    pending = pending_settlement(ctx)
    if pending.empty:
        print("valuebet-settle: nothing pending")
        return 0
    pending_keys = pending.get("sport_key", pd.Series(dtype="object"))
    keys = sorted(
        {str(value) for value in pending_keys.dropna() if str(value).strip()}
    )
    if not keys:
        print("valuebet-settle: pending bets have no sport key; nothing fetched")
        return 1
    result = fetch_scores(keys, days_from=args.days_from)
    if result.warning:
        print(f"warning: {result.warning}")
        return 1
    settled = settle_from_scores(result.scores, ctx)
    spent = int(result.requests_used) * SCORES_CREDITS
    store_capture(ctx, "settle", keys, "scores", spent, result.requests_remaining)
    realised = report(ctx).get("realised") or {}
    print(f"valuebet-settle: {settled} settled of {len(pending)} pending")
    print(
        f"realised n={realised.get('n', 0)} "
        f"yield={_percent(realised.get('yield'))} "
        f"{_ci_text(realised.get('profit_ci'))}"
    )
    print(f"credits spent: {spent}; remaining: {result.requests_remaining}")
    if args.json:
        credits = credit_summary(ctx)
        print(
            json.dumps(
                {
                    "settled": settled,
                    "pending": int(len(pending)),
                    "sport_keys": keys,
                    "realised": realised,
                    "credits_spent": spent,
                    "credits_remaining": result.requests_remaining,
                    "credits": credits,
                },
                indent=2,
                default=str,
            )
        )
    return 0


def cmd_tennis_eval(ctx: AppContext, args: argparse.Namespace) -> int:
    from .tennis_eval import run

    years = None
    if args.years:
        bounds = [int(item) for item in args.years.split("-") if item.strip()]
        years = (bounds[0], bounds[-1]) if bounds else None
    overrides = {
        key: value
        for key, value in (
            ("half_life_days", args.half_life),
            ("first_season", args.first_season),
            ("last_season", args.last_season),
        )
        if value is not None
    }
    payload = run(ctx, years=years, **overrides)
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    return 0


def cmd_history(ctx: AppContext, args: argparse.Namespace) -> int:
    download_series_history(
        ctx,
        args.series,
        max_events=args.limit,
        interval=args.interval,
    )
    return 0


def cmd_report(ctx: AppContext, args: argparse.Namespace) -> int:
    with Ledger(ctx) as ledger:
        metrics = write_reports(ctx, ledger, "multi-sport")
        metrics["bankroll"] = round(ledger.current_bankroll(), 2)
        print(metrics)
    return 0


def cmd_status(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        print(ledger.status())
    return 0


def cmd_coverage(ctx: AppContext, args: argparse.Namespace) -> int:
    with Ledger(ctx) as ledger:
        coverage = ledger.prediction_coverage(days=args.days)
        last_cycle = ledger.last_cycle()
    gaps = ""
    if last_cycle and "prediction gaps:" in str(last_cycle.get("message") or ""):
        gaps = str(last_cycle["message"]).split("prediction gaps:", 1)[1].strip()
    print(json.dumps({"days": args.days, "coverage": coverage, "last_gaps": gaps}, default=str))
    return 0


def cmd_health(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        payload = {
            "health": cycle_health(ledger.last_cycle()),
            "model_health": model_health(ctx),
            "status": ledger.status(),
            "last_cycle": ledger.last_cycle(),
            "prediction_coverage": ledger.prediction_coverage(),
        }
    print(json.dumps(payload, indent=2, default=str))
    return 0


def _macos_notify(title: str, message: str) -> bool:
    try:
        result = subprocess.run(
            [
                "osascript",
                "-e",
                f"display notification {json.dumps(message)} "
                f"with title {json.dumps(title)}",
            ],
            check=False,
            timeout=10,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def cmd_alert_check(ctx: AppContext, args: argparse.Namespace) -> int:
    with Ledger(ctx) as ledger:
        last_cycle = ledger.last_cycle()
        cycle = cycle_health(last_cycle)
    models = model_health(ctx)
    issues = [
        health
        for health in (cycle, models)
        if str(health.get("status")) in {"delayed", "stale", "error"}
    ]
    message_text = str((last_cycle or {}).get("message") or "")
    if "prediction gaps:" in message_text:
        gap = message_text.split("prediction gaps:", 1)[1].strip()
        issues.append(
            {
                "status": "gap",
                "label": "Prediction gap",
                "message": f"Events present with no model predictions: {gap}",
            }
        )
    if not issues:
        print(
            json.dumps(
                {"status": cycle.get("status"), "alerted": False}
            )
        )
        return 0
    status = "+".join(str(health.get("status")) for health in issues)
    state_path = ctx.root / "data" / ".alert.state"
    now = datetime.now(timezone.utc)
    last_at = None
    last_status = None
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        last_status = raw.get("status")
        last_at = datetime.fromisoformat(str(raw.get("at")))
    except (OSError, ValueError, TypeError):
        pass
    if (
        last_status == status
        and last_at is not None
        and (now - last_at).total_seconds() < args.cooldown_minutes * 60
    ):
        print(
            json.dumps({"status": status, "alerted": False, "reason": "cooldown"})
        )
        return 0
    message = " | ".join(
        f"{health.get('label')}: {health.get('message')}" for health in issues
    )
    notified = _macos_notify("Paper Bet Lab", message) if args.notify else False
    state_path.write_text(
        json.dumps({"status": status, "at": now.isoformat()}), encoding="utf-8"
    )
    print(
        json.dumps(
            {"status": status, "alerted": True, "notified": notified, "message": message}
        )
    )
    return 0


def cmd_dashboard(ctx: AppContext, args: argparse.Namespace) -> int:
    serve_dashboard(ctx, host=args.host, port=args.port)
    return 0


def cmd_cycle(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        previous = ledger.last_cycle()
        last_scan = ledger.last_prediction_at()
        run_id = ledger.begin_cycle()
    try:
        cmd_close(ctx)
        cmd_settle(ctx)
        now = datetime.now(timezone.utc)
        paused = (ctx.root / "data" / "PAUSE_BETTING").exists()
        gap_minutes = None
        if previous:
            previous_at = previous.get("finished_at") or previous.get("started_at")
            try:
                parsed = datetime.fromisoformat(
                    str(previous_at).replace("Z", "+00:00")
                )
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                gap_minutes = (now - parsed.astimezone(timezone.utc)).total_seconds() / 60
            except (TypeError, ValueError):
                gap_minutes = None
        scan_due = (
            (now.hour % 6 == 0 and now.minute < 20)
            or (last_scan is None)
            or (now - last_scan).total_seconds() > 5 * 3600
            or (gap_minutes is not None and gap_minutes > 90)
        )
        gaps: list[str] = []
        if paused:
            print("betting paused: data/PAUSE_BETTING exists")
        elif scan_due:
            if gap_minutes is not None and gap_minutes > 90:
                print(f"catch-up scan after {gap_minutes:.0f} min gap")
            args = argparse.Namespace(dry_run=False)
            gaps = _run_scan(ctx, args)["gaps"]
        with Ledger(ctx) as ledger:
            message = "cycle completed"
            if gaps:
                message = "cycle completed; prediction gaps: " + ", ".join(gaps)
            ledger.finish_cycle(run_id, "success", message)
        if now.hour == 23 and now.minute < 20:
            cmd_report(ctx, argparse.Namespace())
        cmd_status(ctx)
        return 0
    except Exception as error:  # noqa: BLE001 - recorded for the dashboard
        with Ledger(ctx) as ledger:
            ledger.finish_cycle(run_id, "error", str(error))
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paperlab")
    parser.add_argument(
        "--config",
        default=None,
        help="Path to config.yaml (default: ./config.yaml)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Initialize the SQLite ledger")
    build = subparsers.add_parser("build-model", help="Download data and build the Elo model")
    build.add_argument("--force", action="store_true", help="Re-download raw data")
    build.add_argument(
        "--freeze-calibration",
        action="store_true",
        help="Keep the existing calibration coefficients and only refresh Elo state",
    )
    build_all = subparsers.add_parser(
        "build-models", help="Download data and build all configured sport models"
    )
    build_all.add_argument(
        "--sport",
        default="all",
        choices=["all", "tennis", "nba", "soccer", "ufc"],
    )
    build_all.add_argument("--force", action="store_true", help="Re-download raw data")
    build_all.add_argument(
        "--freeze-calibration",
        action="store_true",
        help="Keep existing calibration coefficients and only refresh Elo state",
    )
    subparsers.add_parser("refresh-models", help="Refresh all model states with frozen calibration")
    subparsers.add_parser("backtest", help="Evaluate the frozen tennis model on the test window")
    scan = subparsers.add_parser("scan", help="Fetch markets and place paper bets")
    scan.add_argument("--dry-run", action="store_true", help="Print picks without placing")
    subparsers.add_parser("close", help="Capture closing prices for open bets")
    subparsers.add_parser("settle", help="Settle open bets")
    subparsers.add_parser(
        "void-retired",
        help="Void open bets on retired sleeves (stake returned)",
    )
    subparsers.add_parser("report", help="Regenerate HTML and Markdown reports")
    backfill = subparsers.add_parser(
        "backfill-closing", help="Backfill missing closing prices from Kalshi candles"
    )
    backfill.add_argument("--days", type=int, default=14)
    audit = subparsers.add_parser(
        "audit-closes", help="Find (and optionally re-fetch) late closing captures"
    )
    audit.add_argument("--fix", action="store_true", help="Clear and re-backfill")
    audit.add_argument("--days", type=int, default=14)
    audit.add_argument("--grace", type=float, default=0.5)
    subparsers.add_parser(
        "validate-clv", help="Check the closing line is better calibrated than entry"
    )
    football = subparsers.add_parser(
        "football-backtest",
        help="Walk-forward price-selection research on football-data.co.uk",
    )
    football.add_argument("--fetch", action="store_true", help="Refresh cached CSVs first")
    football.add_argument(
        "--devig", default="power", choices=["power", "shin", "proportional"]
    )
    football.add_argument("--json", action="store_true", help="Print JSON instead of a table")
    football_model = subparsers.add_parser(
        "football-model",
        help="Walk-forward Poisson model: calibration and model-driven strategies",
    )
    football_model.add_argument(
        "--json", action="store_true", help="Print JSON instead of a table"
    )
    football_model.add_argument(
        "--start-season", default="2016-17", help="First season to predict"
    )
    football_model.add_argument(
        "--devig", default="power", choices=["power", "shin", "proportional"]
    )
    football_model.add_argument(
        "--by-division",
        action="store_true",
        help="Fit each division separately and report the per-division guardrail",
    )
    football_capture = subparsers.add_parser(
        "football-capture",
        help="Snapshot Unibet (Kambi) and Pinnacle live prices",
    )
    football_capture.add_argument(
        "--no-sharp", action="store_true", help="Skip The Odds API (no key/credits)"
    )
    football_capture.add_argument("--hours", type=int, default=48)
    unibet_scan = subparsers.add_parser(
        "unibet-scan",
        help="Scan Unibet (Kambi) margins by sport, competition and price band",
    )
    unibet_scan.add_argument(
        "--sport", default="football", choices=["football", "tennis", "all"]
    )
    unibet_scan.add_argument(
        "--json", action="store_true", help="Print JSON instead of tables"
    )
    football_markets = subparsers.add_parser(
        "football-markets",
        help="Totals and Asian-handicap research on the scoreline model",
    )
    football_markets.add_argument(
        "--threshold", type=float, default=0.0, help="Blend edge threshold"
    )
    football_markets.add_argument(
        "--fetch", action="store_true", help="Download the extra divisions first"
    )
    football_markets.add_argument("--json", action="store_true")
    football_lineups = subparsers.add_parser(
        "football-lineups",
        help="Player-level (lineup-aware) feasibility test on StatsBomb data",
    )
    football_lineups.add_argument("--fetch", action="store_true")
    football_lineups.add_argument(
        "--leagues", default=None, help="Comma-separated: epl,laliga,bundesliga,seriea,ligue1"
    )
    football_lineups.add_argument(
        "--seasons", default=None, help="Comma-separated FotMob seasons, e.g. 2019/2020,2020/2021"
    )
    football_lineups.add_argument("--test-season", default=None)
    football_lineups.add_argument("--alpha", type=float, default=1.0)
    tennis_eval = subparsers.add_parser(
        "tennis-eval",
        help="Walk-forward serve/return model with the Pinnacle-close guardrail",
    )
    tennis_eval.add_argument(
        "--years",
        default=None,
        help="tennis-data odds range, e.g. 2004-2026 (default: full archive)",
    )
    tennis_eval.add_argument(
        "--first-season", type=int, default=None, help="First out-of-sample season"
    )
    tennis_eval.add_argument(
        "--last-season", type=int, default=None, help="Last out-of-sample season"
    )
    tennis_eval.add_argument(
        "--half-life", type=float, default=None, help="Feature decay half-life in days"
    )
    tennis_eval.add_argument("--json", action="store_true")
    valuebet_sports = subparsers.add_parser(
        "valuebet-sports",
        help="List The Odds API sport keys (free, no credits)",
    )
    valuebet_sports.add_argument("--prefix", default=None, help="Filter keys by prefix")
    valuebet_sports.add_argument("--json", action="store_true")
    valuebet_scan = subparsers.add_parser(
        "valuebet-scan",
        help="Capture Unibet and Pinnacle, store value-bet candidates",
    )
    valuebet_scan.add_argument(
        "--sport", default="football", choices=["football", "tennis", "all"]
    )
    valuebet_scan.add_argument(
        "--markets", default="h2h", help="Odds API markets; each costs a credit"
    )
    valuebet_scan.add_argument(
        "--sport-keys",
        default=None,
        help=(
            "Odds API sport keys, comma-separated (e.g. "
            "soccer_belgium_first_div); overrides config.data.odds_sport_keys"
        ),
    )
    valuebet_scan.add_argument("--json", action="store_true")
    valuebet_scan.add_argument(
        "--min-hours",
        type=float,
        default=0.0,
        help="Skip if the last capture is newer than this many hours",
    )
    valuebet_report = subparsers.add_parser(
        "valuebet-report",
        help="Edge, closing-line value and realised yield on the stored value bets",
    )
    valuebet_report.add_argument("--json", action="store_true")
    valuebet_prune = subparsers.add_parser(
        "valuebet-prune",
        help="Delete scan quotes older than N days and compact the database",
    )
    valuebet_prune.add_argument("--days", type=int, default=30)
    valuebet_prune.add_argument("--json", action="store_true")
    valuebet_close = subparsers.add_parser(
        "valuebet-close",
        help="Capture the Pinnacle and Unibet close for value bets near kick-off",
    )
    valuebet_close.add_argument(
        "--markets",
        default=None,
        help="Odds API markets; derived from the window unless given",
    )
    valuebet_close.add_argument("--min-minutes", type=int, default=30)
    valuebet_close.add_argument("--max-minutes", type=int, default=70)
    valuebet_close.add_argument("--json", action="store_true")
    valuebet_settle = subparsers.add_parser(
        "valuebet-settle",
        help="Settle pending value bets from The Odds API scores",
    )
    valuebet_settle.add_argument(
        "--days-from", type=int, default=3, help="Scores look-back in days"
    )
    valuebet_settle.add_argument(
        "--min-hours",
        type=float,
        default=0.0,
        help="Skip if the last sweep is newer than this many hours",
    )
    valuebet_settle.add_argument("--json", action="store_true")
    unibet_prices = subparsers.add_parser(
        "unibet-prices",
        help="Snapshot Unibet's own prices for the imminent fixtures (free)",
    )
    unibet_prices.add_argument(
        "--max-hours",
        type=float,
        default=6.0,
        help="Only fixtures kicking off within this many hours",
    )
    unibet_prices.add_argument("--json", action="store_true")
    valuebet_clv = subparsers.add_parser(
        "valuebet-clv-candidates",
        help="Closing-line value of every value-bet candidate (free)",
    )
    valuebet_clv.add_argument("--json", action="store_true")
    backtest_value = subparsers.add_parser(
        "backtest-value-rule",
        help="Offline replay of the live value rule on the cached season files",
    )
    backtest_value.add_argument("--json", action="store_true")
    history = subparsers.add_parser(
        "history", help="Download settled Kalshi event/candlestick history"
    )
    history.add_argument("--series", default="KXNBAGAME")
    history.add_argument("--limit", type=int, default=10)
    history.add_argument("--interval", type=int, default=60, choices=[1, 60, 1440])
    subparsers.add_parser("status", help="Print bankroll and ledger status")
    subparsers.add_parser("health", help="Print scheduler health and last cycle")
    coverage = subparsers.add_parser(
        "coverage", help="Show per-sport prediction coverage and last gaps"
    )
    coverage.add_argument("--days", type=int, default=7)
    alert = subparsers.add_parser(
        "alert-check", help="Notify if the cycle is delayed, stale, or failed"
    )
    alert.add_argument("--notify", action="store_true", help="Send a macOS notification")
    alert.add_argument("--cooldown-minutes", type=int, default=60)
    dashboard = subparsers.add_parser("dashboard", help="Serve the local dashboard")
    dashboard.add_argument("--host", default="127.0.0.1")
    dashboard.add_argument("--port", type=int, default=8765)
    subparsers.add_parser("cycle", help="Run close/settle/scan/report for automation")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    ctx = _ctx(args)
    try:
        if args.command == "init":
            return cmd_init(ctx)
        if args.command == "build-model":
            return cmd_build_model(ctx, args)
        if args.command == "build-models":
            return cmd_build_models(ctx, args)
        if args.command == "refresh-models":
            args.sport = "all"
            args.force = False
            args.freeze_calibration = True
            return cmd_build_models(ctx, args)
        if args.command == "backtest":
            return cmd_backtest(ctx)
        if args.command == "scan":
            return cmd_scan(ctx, args)
        if args.command == "close":
            return cmd_close(ctx)
        if args.command == "settle":
            return cmd_settle(ctx)
        if args.command == "void-retired":
            return cmd_void_retired(ctx)
        if args.command == "report":
            return cmd_report(ctx, args)
        if args.command == "backfill-closing":
            return cmd_backfill_closing(ctx, args)
        if args.command == "audit-closes":
            return cmd_audit_closes(ctx, args)
        if args.command == "validate-clv":
            return cmd_validate_clv(ctx, args)
        if args.command == "football-backtest":
            return cmd_football_backtest(ctx, args)
        if args.command == "football-model":
            return cmd_football_model(ctx, args)
        if args.command == "football-capture":
            return cmd_football_capture(ctx, args)
        if args.command == "unibet-scan":
            return cmd_unibet_scan(ctx, args)
        if args.command == "football-markets":
            return cmd_football_markets(ctx, args)
        if args.command == "football-lineups":
            return cmd_football_lineups(ctx, args)
        if args.command == "tennis-eval":
            return cmd_tennis_eval(ctx, args)
        if args.command == "valuebet-sports":
            return cmd_valuebet_sports(ctx, args)
        if args.command == "valuebet-scan":
            return cmd_valuebet_scan(ctx, args)
        if args.command == "valuebet-report":
            return cmd_valuebet_report(ctx, args)
        if args.command == "valuebet-prune":
            return cmd_valuebet_prune(ctx, args)
        if args.command == "valuebet-close":
            return cmd_valuebet_close(ctx, args)
        if args.command == "valuebet-settle":
            return cmd_valuebet_settle(ctx, args)
        if args.command == "unibet-prices":
            return cmd_unibet_prices(ctx, args)
        if args.command == "valuebet-clv-candidates":
            return cmd_valuebet_clv_candidates(ctx, args)
        if args.command == "backtest-value-rule":
            return cmd_backtest_value_rule(ctx, args)
        if args.command == "history":
            return cmd_history(ctx, args)
        if args.command == "status":
            return cmd_status(ctx)
        if args.command == "health":
            return cmd_health(ctx)
        if args.command == "coverage":
            return cmd_coverage(ctx, args)
        if args.command == "alert-check":
            return cmd_alert_check(ctx, args)
        if args.command == "dashboard":
            return cmd_dashboard(ctx, args)
        if args.command == "cycle":
            return cmd_cycle(ctx)
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"error: {error}", file=sys.stderr)
        return 1
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
