from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from jinja2 import Template

from .config import AppContext
from .health import cycle_health
from .ledger import Ledger


HTML_TEMPLATE = Template(
    """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Paper Bet Lab</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
           margin: 0; background: #f6f7f9; color: #1f2933; }
    main { max-width: 1100px; margin: 0 auto; padding: 28px 20px 60px; }
    h1 { margin: 0 0 6px; font-size: 28px; }
    h2 { margin-top: 32px; font-size: 18px; }
    .sub { color: #616e7c; margin-bottom: 24px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
    .card { background: white; border: 1px solid #e4e7eb; border-radius: 10px; padding: 14px; }
    .label { color: #7b8794; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
    .value { font-size: 22px; font-weight: 600; margin-top: 4px; }
    table { width: 100%; border-collapse: collapse; background: white; border: 1px solid #e4e7eb; border-radius: 8px; overflow: hidden; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #eef1f4; font-size: 13px; }
    th { background: #f9fafb; color: #52606d; font-weight: 600; }
    tr:last-child td { border-bottom: 0; }
    .pos { color: #0b7a4b; }
    .neg { color: #b42318; }
    .muted { color: #7b8794; }
    canvas { background: white; border: 1px solid #e4e7eb; border-radius: 10px; padding: 10px; }
    code { background: #eef1f4; padding: 1px 5px; border-radius: 4px; }
    .banner { padding: 10px 14px; border-radius: 8px; margin: 0 0 18px; font-size: 14px; border: 1px solid transparent; }
    .banner.ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
    .banner.warn { background: #fffaeb; border-color: #fedf89; color: #b54708; }
    .banner.error { background: #fef3f2; border-color: #fecdca; color: #b42318; }
  </style>
</head>
<body>
<main>
  <h1>Paper Bet Lab</h1>
  <div class="sub">
    Generated {{ generated_at }} · model {{ model_version }} · state {{ model_state_at or "unknown" }} · paper only, no real money.
  </div>

  {% if health %}
  <div class="banner {{ health.style }}">
    <strong>{{ health.label }}</strong> — {{ health.message }}
  </div>
  {% endif %}

  <div class="grid">
    <div class="card"><div class="label">Bankroll</div><div class="value">{{ "%.2f"|format(m.bankroll) }}</div></div>
    <div class="card"><div class="label">Realized P&amp;L</div><div class="value {{ 'pos' if m.realized_pnl >= 0 else 'neg' }}">{{ "%+.2f"|format(m.realized_pnl) }}</div></div>
    <div class="card"><div class="label">ROI</div><div class="value">{{ "%+.1f"|format(m.roi * 100) }}%</div></div>
    <div class="card"><div class="label">CLV</div><div class="value">{{ "%+.1f"|format(m.avg_clv * 100) }} pp</div></div>
    <div class="card"><div class="label">Settled</div><div class="value">{{ m.settled }}</div></div>
    <div class="card"><div class="label">Open</div><div class="value">{{ m.open_bets }}</div></div>
    <div class="card"><div class="label">Win rate</div><div class="value">{{ "%.1f"|format(m.win_rate * 100) }}%</div></div>
    <div class="card"><div class="label">Open exposure</div><div class="value">{{ "%.2f"|format(m.open_exposure) }}</div></div>
  </div>

  <h2>Bankroll</h2>
  <canvas id="bankroll" height="90"></canvas>

  <h2>Strategies</h2>
  <table>
    <thead><tr><th>Strategy</th><th>Bets</th><th>Staked</th><th>P&amp;L</th><th>ROI</th><th>CLV</th><th>Brier</th><th>Win rate</th></tr></thead>
    <tbody>
    {% for row in by_strategy %}
      <tr>
        <td>{{ row.strategy }}</td><td>{{ row.n }}</td><td>{{ "%.2f"|format(row.staked) }}</td>
        <td class="{{ 'pos' if row.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(row.profit) }}</td>
        <td>{{ "%+.1f"|format(row.roi * 100) }}%</td>
        <td>{{ "%+.1f"|format(row.avg_clv * 100) }} pp</td>
        <td>{{ "%.3f"|format(row.brier) if row.brier is not none else "-" }}</td>
        <td>{{ "%.1f"|format(row.win_rate * 100) }}%</td>
      </tr>
    {% endfor %}
    </tbody>
  </table>

  <h2>Open bets</h2>
  <table>
    <thead><tr><th>Start</th><th>Tour</th><th>Match</th><th>Pick</th><th>Price</th><th>Model</th><th>Fair</th><th>Edge</th><th>Stake</th></tr></thead>
    <tbody>
    {% for bet in open_bets %}
      <tr>
        <td>{{ bet.start_time or "-" }}</td><td>{{ bet.tour }}</td><td>{{ bet.title }}</td>
        <td>{{ bet.player }}</td><td>{{ "%.3f"|format(bet.entry_price) }}</td>
        <td>{{ "%.3f"|format(bet.model_prob) }}</td><td>{{ "%.3f"|format(bet.fair_prob) }}</td>
        <td>{{ "%+.1f"|format(bet.edge * 100) }} pp</td><td>{{ "%.2f"|format(bet.stake) }}</td>
      </tr>
    {% else %}
      <tr><td colspan="9" class="muted">No open bets.</td></tr>
    {% endfor %}
    </tbody>
  </table>

  <h2>Recent settled</h2>
  <table>
    <thead><tr><th>Settled</th><th>Tour</th><th>Match</th><th>Pick</th><th>Price</th><th>Close</th><th>CLV</th><th>Result</th><th>P&amp;L</th></tr></thead>
    <tbody>
    {% for bet in recent %}
      <tr>
        <td>{{ bet.settled_at or "-" }}</td><td>{{ bet.tour }}</td><td>{{ bet.title }}</td>
        <td>{{ bet.player }}</td><td>{{ "%.3f"|format(bet.entry_price) }}</td>
        <td>{{ "%.3f"|format(bet.closing_price) if bet.closing_price is not none else "-" }}</td>
        <td>{{ "%+.1f"|format(bet.clv * 100) if bet.clv is not none else "-" }}</td>
        <td>{{ bet.result }}</td><td class="{{ 'pos' if bet.profit and bet.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(bet.profit or 0) }}</td>
      </tr>
    {% else %}
      <tr><td colspan="9" class="muted">No settled bets yet.</td></tr>
    {% endfor %}
    </tbody>
  </table>

  <h2>Calibration</h2>
  <table>
    <thead><tr><th>Model probability</th><th>Bets</th><th>Avg model</th><th>Observed</th></tr></thead>
    <tbody>
    {% for row in calibration %}
      <tr><td>{{ row.bucket }}</td><td>{{ row.n }}</td><td>{{ "%.1f"|format(row.avg_prob * 100) }}%</td><td>{{ "%.1f"|format(row.observed * 100) }}%</td></tr>
    {% endfor %}
    </tbody>
  </table>

  <p class="muted">Data: Kalshi public market data, ESPN results, Sackmann archive. This is a research experiment, not betting advice.</p>
</main>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<script>
const labels = {{ chart_labels|safe }};
const values = {{ chart_values|safe }};
const ctx = document.getElementById('bankroll');
if (ctx && window.Chart && labels.length) {
  new Chart(ctx, {
    type: 'line',
    data: { labels: labels, datasets: [{ label: 'Paper bankroll', data: values,
      borderColor: '#2563eb', backgroundColor: 'rgba(37,99,235,.08)', fill: true, tension: .2 }] },
    options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: false } } }
  });
}
</script>
</body>
</html>
"""
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _settled_frame(bets: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame(bets)
    if frame.empty:
        return frame
    return frame[frame["status"] == "settled"].copy()


def _metrics_for(frame: pd.DataFrame, config: AppContext) -> dict[str, Any]:
    if frame.empty:
        return {
            "n": 0,
            "settled": 0,
            "wins": 0,
            "losses": 0,
            "voids": 0,
            "staked": 0.0,
            "payout": 0.0,
            "profit": 0.0,
            "roi": 0.0,
            "win_rate": 0.0,
            "avg_clv": 0.0,
            "clv_positive_pct": 0.0,
            "brier": None,
            "log_loss": None,
            "max_drawdown": 0.0,
        }
    decided = frame[frame["result"].isin(["yes", "no"])].copy()
    voided = frame[frame["result"] == "void"]
    wins = int((decided["result"] == "yes").sum()) if not decided.empty else 0
    losses = int((decided["result"] == "no").sum()) if not decided.empty else 0
    staked = float(frame["stake"].sum())
    payout = float(frame["payout"].fillna(0).sum())
    profit = float(frame["profit"].fillna(0).sum())
    clv = frame["clv"].dropna().astype(float)
    decided_probs = decided["model_prob"].astype(float).clip(0.001, 0.999)
    outcomes = (decided["result"] == "yes").astype(float)
    if not decided.empty:
        brier = float(np.mean((decided_probs - outcomes) ** 2))
        log_loss = float(
            -np.mean(
                outcomes * np.log(decided_probs)
                + (1 - outcomes) * np.log(1 - decided_probs)
            )
        )
    else:
        brier = None
        log_loss = None
    ordered = frame.sort_values("settled_at")
    cumulative = ordered["profit"].fillna(0).cumsum()
    running_max = cumulative.cummax()
    drawdown = float((cumulative - running_max).min()) if len(cumulative) else 0.0
    return {
        "n": int(len(frame)),
        "settled": int(len(frame)),
        "wins": wins,
        "losses": losses,
        "voids": int(len(voided)),
        "staked": round(staked, 2),
        "payout": round(payout, 2),
        "profit": round(profit, 2),
        "roi": profit / staked if staked else 0.0,
        "win_rate": wins / (wins + losses) if wins + losses else 0.0,
        "avg_clv": float(clv.mean()) if len(clv) else 0.0,
        "clv_positive_pct": float((clv > 0).mean()) if len(clv) else 0.0,
        "brier": brier,
        "log_loss": log_loss,
        "max_drawdown": round(drawdown, 2),
    }


def _by_strategy(settled: pd.DataFrame, config: AppContext) -> list[dict[str, Any]]:
    if settled.empty:
        return []
    rows = []
    for strategy, group in settled.groupby("strategy"):
        metrics = _metrics_for(group, config)
        metrics["strategy"] = strategy
        rows.append(metrics)
    return rows


def _calibration(settled: pd.DataFrame) -> list[dict[str, Any]]:
    if settled.empty:
        return []
    frame = settled[settled["result"].isin(["yes", "no"])].copy()
    if frame.empty:
        return []
    bins = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    frame["bucket"] = pd.cut(
        frame["model_prob"].astype(float),
        bins=bins,
        include_lowest=True,
        right=False,
    )
    rows = []
    for bucket, group in frame.groupby("bucket", observed=True):
        if group.empty:
            continue
        rows.append(
            {
                "bucket": str(bucket),
                "n": int(len(group)),
                "avg_prob": float(group["model_prob"].astype(float).mean()),
                "observed": float((group["result"] == "yes").mean()),
            }
        )
    return rows


def build_report(
    bets: list[dict[str, Any]],
    ctx: AppContext,
    model_version: str,
    bankroll: float,
    health: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    frame = pd.DataFrame(bets)
    settled = _settled_frame(bets)
    all_metrics = _metrics_for(settled, ctx)
    open_frame = frame[frame["status"] == "open"].copy() if not frame.empty else frame
    open_bets = (
        open_frame.sort_values("start_time").to_dict("records")
        if not open_frame.empty
        else []
    )
    recent = (
        settled.sort_values("settled_at", ascending=False).head(20).to_dict("records")
        if not settled.empty
        else []
    )
    ordered = settled.sort_values("settled_at") if not settled.empty else settled
    chart_labels: list[str] = []
    chart_values: list[float] = []
    if not ordered.empty:
        cumulative = ordered["profit"].fillna(0).cumsum()
        bankroll_curve = ctx.config.bankroll.starting + cumulative
        chart_labels = [
            str(value)[:16] if value else "" for value in ordered["settled_at"]
        ]
        chart_values = [round(float(value), 2) for value in bankroll_curve]

    model_state_at = None
    try:
        state_payload = json.loads(
            (ctx.model_dir / "elo_state.json").read_text(encoding="utf-8")
        )
        model_state_at = state_payload.get("generated_at")
    except (OSError, ValueError):
        model_state_at = None

    metrics = {
        **all_metrics,
        "bankroll": round(bankroll, 2),
        "realized_pnl": all_metrics["profit"],
        "open_bets": int(len(open_bets)),
        "open_exposure": round(float(open_frame["stake"].sum()) if not open_frame.empty else 0.0, 2),
    }
    context = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "model_version": model_version,
        "model_state_at": model_state_at,
        "m": metrics,
        "by_strategy": _by_strategy(settled, ctx),
        "open_bets": open_bets,
        "recent": recent,
        "calibration": _calibration(settled),
        "chart_labels": json.dumps(chart_labels),
        "chart_values": json.dumps(chart_values),
        "health": health,
    }
    return metrics, HTML_TEMPLATE.render(**context)


def _markdown(metrics: dict[str, Any], by_strategy: list[dict[str, Any]]) -> str:
    lines = [
        "# Paper Bet Lab",
        "",
        f"- Bankroll: {metrics['bankroll']:.2f}",
        f"- Realized P&L: {metrics['profit']:+.2f}",
        f"- ROI: {metrics['roi'] * 100:+.1f}%",
        f"- CLV: {metrics['avg_clv'] * 100:+.1f} pp",
        f"- Settled: {metrics['settled']}",
        f"- Open: {metrics['open_bets']}",
        f"- Win rate: {metrics['win_rate'] * 100:.1f}%",
        f"- Brier: {metrics['brier']:.3f}" if metrics["brier"] is not None else "- Brier: n/a",
        "",
        "## Strategies",
        "",
        "| Strategy | Bets | Staked | P&L | ROI | CLV | Brier |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in by_strategy:
        lines.append(
            f"| {row['strategy']} | {row['n']} | {row['staked']:.2f} | "
            f"{row['profit']:+.2f} | {row['roi'] * 100:+.1f}% | "
            f"{row['avg_clv'] * 100:+.1f} pp | "
            f"{row['brier']:.3f} |"
            if row["brier"] is not None
            else f"| {row['strategy']} | {row['n']} | {row['staked']:.2f} | "
            f"{row['profit']:+.2f} | {row['roi'] * 100:+.1f}% | "
            f"{row['avg_clv'] * 100:+.1f} pp | n/a |"
        )
    lines.extend(
        [
            "",
            "Paper trading only. No real money is placed.",
        ]
    )
    return "\n".join(lines)


def write_reports(
    ctx: AppContext,
    ledger: Ledger,
    model_version: str,
    health: dict[str, Any] | None = None,
) -> dict[str, Any]:
    bets = ledger.all_bets()
    health = health or cycle_health(ledger.last_cycle())
    metrics, html = build_report(
        bets,
        ctx,
        model_version,
        bankroll=ledger.current_bankroll(),
        health=health,
    )
    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    (ctx.reports_dir / "latest.html").write_text(html, encoding="utf-8")
    by_strategy = _by_strategy(_settled_frame(bets), ctx)
    markdown = _markdown(metrics, by_strategy)
    (ctx.reports_dir / "latest.md").write_text(markdown, encoding="utf-8")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    (ctx.reports_dir / "daily" / f"{today}.md").write_text(
        markdown, encoding="utf-8"
    )
    week = datetime.now(timezone.utc).strftime("%G-W%V")
    (ctx.reports_dir / "weekly" / f"{week}.md").write_text(
        markdown, encoding="utf-8"
    )
    return metrics
