from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from .config import AppContext, load_context
from .dashboard import serve_dashboard
from .health import cycle_health
from .kalshi import KalshiClient, fetch_upcoming_events
from .ledger import Ledger
from .model import TennisModel, backtest, build_model
from .report import write_reports
from .strategy import build_control_pick, evaluate_event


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


def cmd_scan(ctx: AppContext, args: argparse.Namespace) -> int:
    model = TennisModel.load(ctx)
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        events, warnings = fetch_upcoming_events(ctx, client=client)
        for warning in warnings:
            print(f"warning: {warning}")
        model_picks = []
        for event in events:
            pick = evaluate_event(event, model, ctx.config)
            if pick is not None:
                model_picks.append((event, pick))

        if args.dry_run:
            for event, pick in model_picks:
                control = build_control_pick(event, ctx.config, model.version)
                print(
                    f"[dry-run] {pick.start_time} {pick.tour} {pick.title} | "
                    f"{pick.player} @ {pick.entry_price:.3f} "
                    f"model={pick.model_prob:.3f} fair={pick.fair_prob:.3f} "
                    f"edge={pick.edge * 100:+.1f}pp ev={pick.ev * 100:+.1f}% "
                    f"control={control.player if control else '-'}"
                )
            print(f"events={len(events)} model_picks={len(model_picks)}")
            return 0

        placed = 0
        skipped = 0
        for event, pick in model_picks:
            ok, reason = ledger.place_pick(pick)
            if ok:
                placed += 1
            else:
                skipped += 1
                print(f"skip model {pick.event_ticker}: {reason}")
            control = build_control_pick(event, ctx.config, model.version)
            if control is not None:
                ledger.place_pick(control)

        print(
            f"events={len(events)} picks={len(model_picks)} "
            f"placed={placed} skipped={skipped} "
            f"bankroll={ledger.current_bankroll():.2f}"
        )
    return 0


def cmd_close(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        bets = ledger.bets_starting_within(
            ctx.config.strategy.closing_window_minutes
        )
        captured = 0
        for bet in bets:
            try:
                market = client.get_market(bet["market_ticker"])
            except Exception as error:  # noqa: BLE001
                print(f"close failed {bet['market_ticker']}: {error}")
                continue
            if ledger.capture_closing(bet, market):
                captured += 1
        print(f"closing_candidates={len(bets)} captured={captured}")
    return 0


def cmd_settle(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        bets = ledger.open_bets()
        settled = 0
        for bet in bets:
            try:
                market = client.get_market(bet["market_ticker"])
            except Exception as error:  # noqa: BLE001
                print(f"settle failed {bet['market_ticker']}: {error}")
                continue
            if ledger.settle(bet, market):
                settled += 1
        voided = ledger.void_stale()
        print(f"open={len(bets)} settled={settled} voided={voided}")
    return 0


def cmd_report(ctx: AppContext, args: argparse.Namespace) -> int:
    with Ledger(ctx) as ledger:
        metrics = write_reports(ctx, ledger, ctx.config.model.version)
        metrics["bankroll"] = round(ledger.current_bankroll(), 2)
        print(metrics)
    return 0


def cmd_status(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        print(ledger.status())
    return 0


def cmd_health(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        payload = {
            "health": cycle_health(ledger.last_cycle()),
            "status": ledger.status(),
            "last_cycle": ledger.last_cycle(),
        }
    print(json.dumps(payload, indent=2, default=str))
    return 0


def cmd_dashboard(ctx: AppContext, args: argparse.Namespace) -> int:
    serve_dashboard(ctx, host=args.host, port=args.port)
    return 0


def cmd_cycle(ctx: AppContext) -> int:
    with Ledger(ctx) as ledger:
        run_id = ledger.begin_cycle()
    try:
        cmd_close(ctx)
        cmd_settle(ctx)
        now = datetime.now(timezone.utc)
        if now.hour % 6 == 0 and now.minute < 20:
            args = argparse.Namespace(dry_run=False)
            cmd_scan(ctx, args)
        with Ledger(ctx) as ledger:
            ledger.finish_cycle(run_id, "success", "cycle completed")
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
    subparsers.add_parser("backtest", help="Evaluate the frozen model on the test window")
    scan = subparsers.add_parser("scan", help="Fetch markets and place paper bets")
    scan.add_argument("--dry-run", action="store_true", help="Print picks without placing")
    subparsers.add_parser("close", help="Capture closing prices for open bets")
    subparsers.add_parser("settle", help="Settle open bets")
    subparsers.add_parser("report", help="Regenerate HTML and Markdown reports")
    subparsers.add_parser("status", help="Print bankroll and ledger status")
    subparsers.add_parser("health", help="Print scheduler health and last cycle")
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
        if args.command == "status":
            return cmd_status(ctx)
        if args.command == "health":
            return cmd_health(ctx)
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
