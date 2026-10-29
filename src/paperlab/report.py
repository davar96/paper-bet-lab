from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from jinja2 import Template

from .config import AppContext
from .health import cycle_health, model_health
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
    main { max-width: 1180px; margin: 0 auto; padding: 28px 20px 60px; }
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
    .placeholder { background: white; border: 1px dashed #cbd2d9; border-radius: 10px;
                   padding: 28px 16px; text-align: center; color: #7b8794; }
    code { background: #eef1f4; padding: 1px 5px; border-radius: 4px; }
    .banner { padding: 10px 14px; border-radius: 8px; margin: 0 0 18px; font-size: 14px; border: 1px solid transparent; }
    .banner.ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
    .banner.warn { background: #fffaeb; border-color: #fedf89; color: #b54708; }
    .banner.error { background: #fef3f2; border-color: #fecdca; color: #b42318; }
    .tag { display: inline-block; padding: 1px 6px; border-radius: 999px; background: #eef1f4;
           color: #52606d; font-size: 11px; margin-left: 4px; }
  </style>
</head>
<body>
<main>
  <h1>Paper Bet Lab</h1>
  <div class="sub">
    Generated {{ generated_at }} · models {{ model_version }} · state {{ model_state_at or "unknown" }} · paper only, no real money.
  </div>

  {% if health %}
  <div class="banner {{ health.style }}">
    <strong>{{ health.label }}</strong> — {{ health.message }}
  </div>
  {% endif %}
  {% if model_health %}
  <div class="banner {{ model_health.style }}">
    <strong>{{ model_health.label }}</strong> — {{ model_health.message }}
  </div>
  {% endif %}

  <div class="grid">
    <div class="card"><div class="label">Paper capital</div><div class="value">{{ "%.2f"|format(m.starting_bankroll) }}</div></div>
    <div class="card"><div class="label">Paper bankroll</div><div class="value">{{ "%.2f"|format(m.bankroll) }}</div></div>
    <div class="card"><div class="label">Realized P&amp;L</div><div class="value {{ 'pos' if m.realized_pnl >= 0 else 'neg' }}">{{ "%+.2f"|format(m.realized_pnl) }}</div></div>
    <div class="card"><div class="label">ROI</div><div class="value">{{ "%+.1f"|format(m.roi * 100) }}%</div></div>
    <div class="card"><div class="label">CLV (n)</div><div class="value">{{ "%+.1f"|format(m.avg_clv * 100) }} pp <span class="tag">{{ m.clv_n }}</span></div></div>
    <div class="card"><div class="label">Net edge</div><div class="value {{ 'pos' if m.avg_net_edge >= 0 else 'neg' }}">{{ "%+.1f"|format(m.avg_net_edge * 100) }}% <span class="tag">{{ m.net_edge_n }}</span></div></div>
    <div class="card"><div class="label">Live net edge</div><div class="value {{ 'pos' if m.live_avg_net_edge >= 0 else 'neg' }}">{{ "%+.1f"|format(m.live_avg_net_edge * 100) }}% <span class="tag">{{ m.live_net_edge_n }}</span></div></div>
    <div class="card"><div class="label">Settled</div><div class="value">{{ m.settled }}</div></div>
    <div class="card"><div class="label">Open</div><div class="value">{{ m.open_bets }}</div></div>
    <div class="card"><div class="label">Win rate</div><div class="value">{{ "%.1f"|format(m.win_rate * 100) }}%</div></div>
    <div class="card"><div class="label">Open exposure</div><div class="value">{{ "%.2f"|format(m.open_exposure) }}</div></div>
  </div>

  <h2>Bankroll</h2>
  {% if has_chart %}
  <canvas id="bankroll" height="90"></canvas>
  {% else %}
  <div class="placeholder">No settled bets yet — the chart appears after the first settlement.</div>
  {% endif %}

  <h2>Sleeves</h2>
  <table>
    <thead><tr><th>Sleeve</th><th>Sport / league</th><th>Rule</th><th>Bets</th><th>Staked</th><th>P&amp;L</th><th>ROI</th><th>CLV (n)</th><th>Net edge (n)</th><th>Brier</th><th>Win rate</th><th>Open</th></tr></thead>
    <tbody>
    {% for row in by_sleeve %}
      <tr>
        <td><strong>{{ row.sleeve }}</strong>{% if row.retired %} <span class="tag">retired</span>{% endif %}</td>
        <td>{{ row.sport }}{% if row.league and row.league != row.sport %} / {{ row.league }}{% endif %}</td>
        <td>{{ row.rule }}</td>
        <td>{{ row.n }}</td><td>{{ "%.2f"|format(row.staked) }}</td>
        <td class="{{ 'pos' if row.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(row.profit) }}</td>
        <td>{{ "%+.1f"|format(row.roi * 100) }}%</td>
        <td>{{ "%+.1f"|format(row.avg_clv * 100) }} pp <span class="tag">{{ row.clv_n }}</span></td>
        <td class="{{ 'pos' if row.avg_net_edge >= 0 else 'neg' }}">{{ "%+.1f"|format(row.avg_net_edge * 100) }}% <span class="tag">{{ row.net_edge_n }}</span></td>
        <td>{{ "%.3f"|format(row.brier) if row.brier is not none else "-" }}</td>
        <td>{{ "%.1f"|format(row.win_rate * 100) }}%</td>
        <td>{{ row.open_bets }}</td>
      </tr>
    {% else %}
      <tr><td colspan="12" class="muted">No sleeves yet.</td></tr>
    {% endfor %}
    </tbody>
  </table>
  <p class="muted">CLV n counts valid closing prices. Net edge is CLV / entry price minus the entry fee — an ROI-equivalent that accounts for leverage on cheap contracts. Fees use Kalshi's un-rounded 0.07 x (1 - price) formula.</p>

  {% if gate_rows %}
  <h2>Decision gates</h2>
  <table>
    <thead><tr><th>Gate</th><th>n</th><th>Mean</th><th>CI95</th><th>Status</th></tr></thead>
    <tbody>
    {% for row in gate_rows %}
      <tr>
        <td>{{ row.name }}<br><span class="muted">{{ row.note }}</span></td>
        <td>{{ row.n }}</td>
        <td class="{{ 'pos' if row.mean >= 0 else 'neg' }}">{{ row.mean_display }}</td>
        <td>{{ row.ci_display }}</td>
        <td>{% if row.status in ('not fired', 'not established') %}<span class="muted">{{ row.status }}</span>{% else %}<span class="tag">{{ row.status }}</span>{% endif %}</td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  <p class="muted">Primary and control are event-clustered net edge. The skill gate is the paired Brier score (model vs market) on settled predictions; positive means the model is worse than the market.</p>
  {% endif %}

  <h2>Open bets</h2>
  <table>
    <thead><tr><th>Start</th><th>Sport</th><th>Match</th><th>Sleeve</th><th>Pick</th><th>Price</th><th>Model</th><th>Fair</th><th>Edge</th><th>Stake</th><th>Flags</th></tr></thead>
    <tbody>
    {% for bet in open_bets %}
      <tr>
        <td>{{ bet.start_time or "-" }}</td><td>{{ bet.sport or bet.tour }}</td><td>{{ bet.title }}</td>
        <td>{{ bet.sleeve or bet.strategy }}</td>
        <td>{{ bet.player }}</td><td>{{ "%.3f"|format(bet.entry_price) }}</td>
        <td>{{ "%.3f"|format(bet.model_prob) }}</td><td>{{ "%.3f"|format(bet.fair_prob) }}</td>
        <td>{{ "%+.1f"|format(bet.edge * 100) }} pp</td><td>{{ "%.2f"|format(bet.stake) }}</td>
        <td>{% if bet.flags %}<span class="tag">{{ bet.flags }}</span>{% endif %}</td>
      </tr>
    {% else %}
      <tr><td colspan="11" class="muted">No open bets.</td></tr>
    {% endfor %}
    </tbody>
  </table>

  <h2>Recent settled</h2>
  <table>
    <thead><tr><th>Settled</th><th>Sport</th><th>Match</th><th>Sleeve</th><th>Pick</th><th>Price</th><th>Close</th><th>CLV</th><th>Result</th><th>P&amp;L</th></tr></thead>
    <tbody>
    {% for bet in recent %}
      <tr>
        <td>{{ bet.settled_at or "-" }}</td><td>{{ bet.sport or bet.tour }}</td><td>{{ bet.title }}</td>
        <td>{{ bet.sleeve or bet.strategy }}</td><td>{{ bet.player }}</td><td>{{ "%.3f"|format(bet.entry_price) }}</td>
        <td>{{ "%.3f"|format(bet.closing_price) if bet.closing_price is not none else "-" }}</td>
        <td>{{ "%+.1f"|format(bet.clv * 100) if bet.clv is not none else "-" }}</td>
        <td>{{ bet.result }}</td><td class="{{ 'pos' if bet.profit and bet.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(bet.profit or 0) }}</td>
      </tr>
    {% else %}
      <tr><td colspan="10" class="muted">No settled bets yet.</td></tr>
    {% endfor %}
    </tbody>
  </table>

  <h2>Calibration</h2>
  <table>
    <thead><tr><th>Model probability</th><th>Bets</th><th>Avg model</th><th>Observed</th></tr></thead>
    <tbody>
    {% for row in calibration %}
      <tr><td>{{ row.bucket }}</td><td>{{ row.n }}</td><td>{{ "%.1f"|format(row.avg_prob * 100) }}%</td><td>{{ "%.1f"|format(row.observed * 100) }}%</td></tr>
    {% else %}
      <tr><td colspan="4" class="muted">No settled bets yet.</td></tr>
    {% endfor %}
    </tbody>
  </table>

  <p class="muted">Data: Kalshi public market data, ESPN schedules, Sackmann/tennis-data, football-data.co.uk, UFCStats. Research experiment, not betting advice.</p>
</main>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
{% if has_chart %}
<script>
const labels = {{ chart_labels|safe }};
const values = {{ chart_values|safe }};
const ctx = document.getElementById('bankroll');
if (ctx && window.Chart) {
  new Chart(ctx, {
    type: 'line',
    data: { labels: labels, datasets: [{ label: 'Paper bankroll', data: values,
      borderColor: '#2563eb', backgroundColor: 'rgba(37,99,235,.08)', fill: true, tension: .2 }] },
    options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: false } } }
  });
}
</script>
{% endif %}
</body>
</html>
"""
)


def _clean_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    records = frame.to_dict("records")
    for record in records:
        for key, value in record.items():
            if value is None:
                continue
            try:
                if pd.isna(value):
                    record[key] = None
            except (TypeError, ValueError):
                continue
    return records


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


def _net_edge_series(frame: pd.DataFrame) -> pd.Series:
    """Fee-adjusted edge per bet: CLV/entry - fee fraction.

    A price-point edge is levered on cheap contracts: a 3pp edge at a 30c
    entry is ~10% of stake, not 3%. This converts CLV into an ROI-equivalent
    net of the entry fee so decisions do not lean on raw CLV.
    """
    columns = {"clv", "entry_price", "entry_fee", "stake"}
    if frame.empty or not columns.issubset(frame.columns):
        return pd.Series(dtype=float)
    usable = frame[list(columns)].copy()
    usable = usable.dropna(subset=["clv", "entry_price"])
    usable = usable[usable["entry_price"] > 0]
    if usable.empty:
        return pd.Series(dtype=float)
    stake = usable["stake"].replace(0, np.nan)
    fee_fraction = (usable["entry_fee"] / stake).fillna(0.0)
    return (
        usable["clv"].astype(float) / usable["entry_price"].astype(float)
        - fee_fraction.astype(float)
    )


def _cluster_net_edge(frame: pd.DataFrame) -> dict[str, Any] | None:
    """Event-clustered net edge.

    ``model`` and ``underdog`` sleeves bet the same event often, so bet-level
    errors understate the variance. Collapse to one mean per event first.
    """
    if frame.empty or "event_ticker" not in frame.columns:
        return None
    edges = _net_edge_series(frame)
    if edges.empty:
        return None
    events = frame.loc[edges.index, "event_ticker"].astype(str)
    per_event = edges.groupby(events).mean()
    n = int(len(per_event))
    if n < 2:
        return {
            "n_events": n,
            "mean": float(per_event.mean()) if n else 0.0,
            "ci_low": None,
            "ci_high": None,
        }
    sem = float(stats.sem(per_event))
    mean = float(per_event.mean())
    if not np.isfinite(sem) or sem == 0.0:
        low = high = mean
    else:
        low, high = stats.t.interval(0.95, n - 1, loc=mean, scale=sem)
    return {
        "n_events": n,
        "mean": mean,
        "ci_low": float(low),
        "ci_high": float(high),
    }


def _skill_gate(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Paired Brier: model vs market. mean > 0 means the model is worse."""
    diffs: list[float] = []
    for row in rows:
        if row.get("closing_price") is None:
            continue
        if row.get("result") not in {"yes", "no"}:
            continue
        if row.get("model_prob") is None or row.get("fair_prob") is None:
            continue
        outcome = 1.0 if row["result"] == "yes" else 0.0
        diffs.append(
            (float(row["model_prob"]) - outcome) ** 2
            - (float(row["fair_prob"]) - outcome) ** 2
        )
    n = len(diffs)
    if n < 2:
        return {"n": n, "mean": 0.0, "ci_low": None, "ci_high": None}
    values = np.asarray(diffs, dtype=float)
    mean = float(values.mean())
    sem = float(values.std(ddof=1) / np.sqrt(n))
    if not np.isfinite(sem) or sem == 0.0:
        low = high = mean
    else:
        low, high = stats.t.interval(0.95, n - 1, loc=mean, scale=sem)
    return {"n": n, "mean": mean, "ci_low": float(low), "ci_high": float(high)}


def _gate_rows(gates: dict[str, Any]) -> list[dict[str, Any]]:
    def fmt(value: float | None, unit: str) -> str:
        if value is None:
            return "-"
        if unit == "brier":
            return f"{value:+.4f}"
        return f"{value * 100:+.1f}%"

    rows: list[dict[str, Any]] = []
    primary = gates.get("primary")
    if primary:
        low = primary.get("ci_low")
        rows.append(
            {
                "name": "primary: underdog (live)",
                "n": primary["n_events"],
                "mean": primary["mean"],
                "mean_display": fmt(primary["mean"], "pct"),
                "ci_display": f"[{fmt(low, 'pct')}, {fmt(primary.get('ci_high'), 'pct')}]",
                "status": "FIRED" if (low is not None and low > 0) else "not fired",
                "note": "fires when CI95 lower bound > 0",
            }
        )
    control = gates.get("control")
    if control:
        high = control.get("ci_high")
        rows.append(
            {
                "name": "control: favorite (live)",
                "n": control["n_events"],
                "mean": control["mean"],
                "mean_display": fmt(control["mean"], "pct"),
                "ci_display": (
                    f"[{fmt(control.get('ci_low'), 'pct')}, {fmt(high, 'pct')}]"
                ),
                "status": "FIRED" if (high is not None and high < 0) else "not fired",
                "note": "fires when CI95 upper bound < 0",
            }
        )
    skill = gates.get("skill")
    if skill:
        low = skill.get("ci_low")
        rows.append(
            {
                "name": "skill: model vs market (paired Brier)",
                "n": skill["n"],
                "mean": skill["mean"],
                "mean_display": fmt(skill["mean"], "brier"),
                "ci_display": f"[{fmt(low, 'brier')}, {fmt(skill.get('ci_high'), 'brier')}]",
                "status": (
                    "NO SKILL" if (low is not None and low > 0) else "not established"
                ),
                "note": "positive = model worse than market",
            }
        )
    return rows


def _metrics_for(frame: pd.DataFrame, config: AppContext) -> dict[str, Any]:
    if frame.empty:
        return {
            "n": 0,
            "settled": 0,
            "wins": 0,
            "losses": 0,
            "voids": 0,
            "scalars": 0,
            "staked": 0.0,
            "payout": 0.0,
            "profit": 0.0,
            "roi": 0.0,
            "win_rate": 0.0,
            "avg_clv": 0.0,
            "clv_n": 0,
            "clv_coverage": 0.0,
            "clv_positive_pct": 0.0,
            "avg_net_edge": 0.0,
            "net_edge_n": 0,
            "brier": None,
            "log_loss": None,
            "max_drawdown": 0.0,
        }
    decided = frame[frame["result"].isin(["yes", "no"])].copy()
    voided = frame[frame["result"] == "void"]
    scalars = frame[frame["result"] == "scalar"]
    wins = int((decided["result"] == "yes").sum()) if not decided.empty else 0
    losses = int((decided["result"] == "no").sum()) if not decided.empty else 0
    staked = float(frame["stake"].fillna(0).sum())
    payout = float(frame["payout"].fillna(0).sum())
    profit = float(frame["profit"].fillna(0).sum())
    clv = frame["clv"].dropna().astype(float) if "clv" in frame else pd.Series(dtype=float)
    net_edge = _net_edge_series(frame)
    if not decided.empty:
        decided_probs = decided["model_prob"].astype(float).clip(0.001, 0.999)
        outcomes = (decided["result"] == "yes").astype(float)
        brier = float(np.mean((decided_probs - outcomes) ** 2))
        log_loss_value = float(
            -np.mean(
                outcomes * np.log(decided_probs)
                + (1 - outcomes) * np.log(1 - decided_probs)
            )
        )
    else:
        brier = None
        log_loss_value = None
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
        "scalars": int(len(scalars)),
        "staked": round(staked, 2),
        "payout": round(payout, 2),
        "profit": round(profit, 2),
        "roi": profit / staked if staked else 0.0,
        "win_rate": wins / (wins + losses) if wins + losses else 0.0,
        "avg_clv": float(clv.mean()) if len(clv) else 0.0,
        "clv_n": int(len(clv)),
        "clv_coverage": float(len(clv) / len(frame)) if len(frame) else 0.0,
        "clv_positive_pct": float((clv > 0).mean()) if len(clv) else 0.0,
        "avg_net_edge": float(net_edge.mean()) if len(net_edge) else 0.0,
        "net_edge_n": int(len(net_edge)),
        "brier": brier,
        "log_loss": log_loss_value,
        "max_drawdown": round(drawdown, 2),
    }


def _by_sleeve(
    settled: pd.DataFrame,
    sleeve_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    metadata = {row["sleeve"]: row for row in (sleeve_rows or [])}
    rows: list[dict[str, Any]] = []
    if not settled.empty:
        key = "sleeve" if "sleeve" in settled.columns else "strategy"
        for sleeve, group in settled.groupby(key, dropna=False):
            metrics = _metrics_for(group, None)  # type: ignore[arg-type]
            meta = metadata.get(str(sleeve), {})
            metrics.update(
                {
                    "sleeve": str(sleeve),
                    "sport": meta.get("sport") or group.get("sport", pd.Series(["tennis"])).iloc[0],
                    "league": meta.get("league") or group.get("league", pd.Series([""])).iloc[0],
                    "rule": meta.get("rule") or group.get("rule", pd.Series([""])).iloc[0],
                    "open_bets": meta.get("open_bets", 0),
                    "retired": bool(meta.get("retired", False)),
                }
            )
            rows.append(metrics)
    if sleeve_rows:
        known = {row["sleeve"] for row in rows}
        for meta in sleeve_rows:
            if meta["sleeve"] in known:
                continue
            rows.append(
                {
                    **_metrics_for(pd.DataFrame(), None),  # type: ignore[arg-type]
                    "sleeve": meta["sleeve"],
                    "sport": meta.get("sport", ""),
                    "league": meta.get("league", ""),
                    "rule": meta.get("rule", ""),
                    "open_bets": meta.get("open_bets", 0),
                    "retired": bool(meta.get("retired", False)),
                }
            )
    rows.sort(key=lambda row: row["sleeve"])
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


def _model_state_at(ctx: AppContext) -> str | None:
    latest: str | None = None
    candidates = [
        ctx.model_dir / "elo_state.json",
        ctx.sport_model_dir("nba") / "state.json",
        ctx.sport_model_dir("ufc") / "state.json",
        *sorted(ctx.sport_model_dir("soccer").glob("*/state.json")),
        *sorted(ctx.sport_model_dir("soccer_v2").glob("*/state.json")),
        ctx.sport_model_dir("tennis_v2") / "model.json",
    ]
    for path in candidates:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        generated = (
            payload.get("generated_at")
            or payload.get("state_refreshed_at")
            or payload.get("trained_at")
        )
        if generated and (latest is None or generated > latest):
            latest = generated
    return latest


def build_report(
    bets: list[dict[str, Any]],
    ctx: AppContext,
    model_version: str,
    bankroll: float,
    health: dict[str, Any] | None = None,
    sleeve_rows: list[dict[str, Any]] | None = None,
    starting_bankroll: float | None = None,
    predictions: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], str]:
    frame = pd.DataFrame(bets)
    settled = _settled_frame(bets)
    all_metrics = _metrics_for(settled, ctx)
    retired = {
        row["sleeve"] for row in (sleeve_rows or []) if row.get("retired")
    }
    if retired and not settled.empty and "sleeve" in settled.columns:
        live_settled = settled[~settled["sleeve"].isin(retired)]
    else:
        live_settled = settled
    live_metrics = _metrics_for(live_settled, ctx)
    if "rule" in live_settled.columns:
        primary_frame = live_settled[live_settled["rule"] == "underdog"]
        control_frame = live_settled[live_settled["rule"] == "favorite"]
    else:
        primary_frame = live_settled.iloc[0:0]
        control_frame = live_settled.iloc[0:0]
    gate_rows = _gate_rows(
        {
            "primary": _cluster_net_edge(primary_frame),
            "control": _cluster_net_edge(control_frame),
            "skill": _skill_gate(predictions or []),
        }
    )
    if frame.empty:
        open_frame = frame
        open_bets: list[dict[str, Any]] = []
    else:
        open_frame = frame[frame["status"] == "open"].copy()
        open_bets = (
            _clean_records(open_frame.sort_values("start_time"))
            if not open_frame.empty
            else []
        )
    recent = (
        _clean_records(settled.sort_values("settled_at", ascending=False).head(20))
        if not settled.empty
        else []
    )
    ordered = settled.sort_values("settled_at") if not settled.empty else settled
    chart_labels: list[str] = []
    chart_values: list[float] = []
    if not ordered.empty:
        cumulative = ordered["profit"].fillna(0).cumsum()
        start = starting_bankroll
        if start is None:
            start = bankroll - all_metrics["profit"]
        bankroll_curve = start + cumulative
        chart_labels = [
            str(value)[:16] if value else "" for value in ordered["settled_at"]
        ]
        chart_values = [round(float(value), 2) for value in bankroll_curve]

    by_sleeve = _by_sleeve(settled, sleeve_rows)
    metrics = {
        **all_metrics,
        "starting_bankroll": round(
            starting_bankroll
            if starting_bankroll is not None
            else bankroll - all_metrics["profit"],
            2,
        ),
        "bankroll": round(bankroll, 2),
        "realized_pnl": all_metrics["profit"],
        "open_bets": int(len(open_bets)),
        "open_exposure": round(
            float(open_frame["stake"].sum()) if not open_frame.empty else 0.0, 2
        ),
        "live_roi": live_metrics["roi"],
        "live_avg_clv": live_metrics["avg_clv"],
        "live_clv_n": live_metrics["clv_n"],
        "live_avg_net_edge": live_metrics["avg_net_edge"],
        "live_net_edge_n": live_metrics["net_edge_n"],
        "gate_rows": gate_rows,
    }
    context = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "model_version": model_version,
        "model_state_at": _model_state_at(ctx),
        "m": metrics,
        "by_sleeve": by_sleeve,
        "gate_rows": gate_rows,
        "open_bets": open_bets,
        "recent": recent,
        "calibration": _calibration(settled),
        "chart_labels": json.dumps(chart_labels),
        "chart_values": json.dumps(chart_values),
        "has_chart": bool(chart_labels),
        "health": health,
        "model_health": model_health(ctx),
    }
    html = HTML_TEMPLATE.render(**context)
    html = re.sub(r"[ \t]+\n", "\n", html)
    return metrics, html


def _markdown(metrics: dict[str, Any], by_sleeve: list[dict[str, Any]]) -> str:
    lines = [
        "# Paper Bet Lab",
        "",
        f"- Paper capital: {metrics['starting_bankroll']:.2f}",
        f"- Paper bankroll: {metrics['bankroll']:.2f}",
        f"- Realized P&L: {metrics['profit']:+.2f}",
        f"- ROI: {metrics['roi'] * 100:+.1f}%",
        f"- CLV: {metrics['avg_clv'] * 100:+.1f} pp (n={metrics['clv_n']})",
        f"- Net edge: {metrics['avg_net_edge'] * 100:+.1f}% (n={metrics['net_edge_n']})",
        f"- Live CLV: {metrics['live_avg_clv'] * 100:+.1f} pp (n={metrics['live_clv_n']})",
        f"- Live net edge: {metrics['live_avg_net_edge'] * 100:+.1f}% (n={metrics['live_net_edge_n']})",
        f"- Settled: {metrics['settled']}",
        f"- Open: {metrics['open_bets']}",
        f"- Win rate: {metrics['win_rate'] * 100:.1f}%",
        f"- Brier: {metrics['brier']:.3f}" if metrics["brier"] is not None else "- Brier: n/a",
        "",
        "## Sleeves",
        "",
        "| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV (n) | Net edge (n) | Brier |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in by_sleeve:
        brier = f"{row['brier']:.3f}" if row["brier"] is not None else "n/a"
        label = f"{row['sleeve']} (retired)" if row.get("retired") else row["sleeve"]
        lines.append(
            f"| {label} | {row['sport']} | {row['league']} | {row['rule']} | "
            f"{row['n']} | {row['open_bets']} | {row['staked']:.2f} | {row['profit']:+.2f} | "
            f"{row['roi'] * 100:+.1f}% | {row['avg_clv'] * 100:+.1f} pp ({row['clv_n']}) | "
            f"{row['avg_net_edge'] * 100:+.1f}% ({row['net_edge_n']}) | {brier} |"
        )
    lines.extend(
        [
            "",
            "## Decision gates (event-clustered net edge)",
            "",
            "| Gate | n | Mean | CI95 | Status |",
            "|---|---:|---:|---|---|",
        ]
    )
    for row in metrics.get("gate_rows", []):
        lines.append(
            f"| {row['name']} | {row['n']} | {row['mean_display']} | "
            f"{row['ci_display']} | {row['status']} |"
        )
    lines.extend(
        [
            "",
            "Primary and control are event-clustered net edge. The skill gate is "
            "the paired Brier score (model vs market) on settled predictions; "
            "positive means the model is worse than the market.",
        ]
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
    predictions = ledger.all_predictions()
    health = health or cycle_health(ledger.last_cycle())
    sleeve_rows = ledger.sleeve_rows()
    starting = sum(float(row["starting"]) for row in sleeve_rows)
    metrics, html = build_report(
        bets,
        ctx,
        model_version,
        bankroll=ledger.current_bankroll(),
        health=health,
        sleeve_rows=sleeve_rows,
        starting_bankroll=starting,
        predictions=predictions,
    )
    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    (ctx.reports_dir / "latest.html").write_text(html, encoding="utf-8")
    by_sleeve = _by_sleeve(_settled_frame(bets), sleeve_rows)
    markdown = _markdown(metrics, by_sleeve)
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
