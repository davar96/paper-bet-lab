from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from .backfill import backfill_missing_closing
from .config import AppContext, load_context
from .dashboard import serve_dashboard
from .health import cycle_health, model_health
from .kalshi import KalshiClient, fetch_upcoming_events
from .kalshi_history import download_series_history
from .ledger import Ledger
from .model import backtest, build_model
from .models import ModelRegistry
from .nba import build_nba_model
from .report import write_reports
from .schedules import enrich_home_away
from .soccer import build_soccer_model, build_ucl_model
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


def closing_target(
    start: datetime | None,
    close_time: datetime | None,
) -> datetime | None:
    if start is None:
        return None
    target = start - timedelta(minutes=45)
    if close_time is not None and close_time < start:
        target = min(target, close_time - timedelta(minutes=60))
    return target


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
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        bets_by_ticker: dict[str, list] = {}
        for bet in ledger.open_bets():
            start = _start_time(bet["start_time"])
            if start is not None and not (
                now - timedelta(hours=2) <= start <= now + timedelta(hours=8)
            ):
                continue
            bets_by_ticker.setdefault(str(bet["market_ticker"]), []).append(bet)
        predictions_by_ticker: dict[str, list] = {}
        for prediction in ledger.open_predictions(
            within_hours=8, lookback_hours=2
        ):
            predictions_by_ticker.setdefault(
                str(prediction["market_ticker"]), []
            ).append(prediction)
        tickers = sorted(set(bets_by_ticker) | set(predictions_by_ticker))
        captured = 0
        candidates = 0
        for ticker in tickers:
            try:
                market = client.get_market(ticker)
            except Exception as error:  # noqa: BLE001
                print(f"close failed {ticker}: {error}")
                continue
            eligible = False
            for bet in bets_by_ticker.get(ticker, []):
                start = _start_time(bet["start_time"])
                target = closing_target(start, market.close_time)
                if target is None or now < target:
                    continue
                deadline = (
                    market.close_time
                    if market.close_time is not None
                    and market.close_time < (start or now)
                    else start
                )
                if deadline is not None and now >= deadline:
                    continue
                eligible = True
                if ledger.capture_closing(bet, market):
                    captured += 1
            for prediction in predictions_by_ticker.get(ticker, []):
                start = _start_time(prediction["start_time"])
                target = closing_target(start, market.close_time)
                if target is None or now < target:
                    continue
                deadline = (
                    market.close_time
                    if market.close_time is not None
                    and market.close_time < (start or now)
                    else start
                )
                if deadline is not None and now >= deadline:
                    continue
                eligible = True
                ledger.capture_prediction_closing(ticker, market)
            if eligible:
                candidates += 1
        print(f"closing_candidates={candidates} captured={captured}")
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
        rows = [
            row
            for row in ledger.all_predictions()
            if row.get("closing_price") is not None
            and row.get("entry_price") is not None
            and row.get("result") in {"yes", "no"}
        ]
    if not rows:
        print(json.dumps({"n": 0, "message": "no settled predictions with a close"}))
        return 0
    outcomes = [1.0 if row["result"] == "yes" else 0.0 for row in rows]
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
        "entry_brier": round(entry_brier, 4),
        "close_brier": round(close_brier, 4),
        "entry_log_loss": round(entry_ll, 4),
        "close_log_loss": round(close_ll, 4),
        "close_better": close_brier < entry_brier,
        "message": (
            "closing line is better calibrated; CLV is a valid edge proxy"
            if close_brier < entry_brier
            else "closing line is NOT better calibrated; CLV is questionable"
        ),
    }
    payload["skill"] = _skill_report(rows, outcomes)
    print(json.dumps(payload))
    return 0


def _skill_report(
    rows: list[dict[str, Any]], outcomes: list[float]
) -> dict[str, Any]:
    """Paired Brier: model vs market. mean > 0 means the model is worse."""

    def block(indices: list[int]) -> dict[str, Any]:
        diffs = [
            (float(rows[i]["model_prob"]) - outcomes[i]) ** 2
            - (float(rows[i]["fair_prob"]) - outcomes[i]) ** 2
            for i in indices
            if rows[i].get("model_prob") is not None
            and rows[i].get("fair_prob") is not None
        ]
        n = len(diffs)
        if n < 2:
            return {"n": n, "mean": None, "ci_low": None, "ci_high": None}
        mean = sum(diffs) / n
        var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
        sem = math.sqrt(var / n)
        if sem == 0:
            low = high = mean
        else:
            t = _t_critical(n - 1)
            low, high = mean - t * sem, mean + t * sem
        return {
            "n": n,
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
        if args.command == "report":
            return cmd_report(ctx, args)
        if args.command == "backfill-closing":
            return cmd_backfill_closing(ctx, args)
        if args.command == "audit-closes":
            return cmd_audit_closes(ctx, args)
        if args.command == "validate-clv":
            return cmd_validate_clv(ctx, args)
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
