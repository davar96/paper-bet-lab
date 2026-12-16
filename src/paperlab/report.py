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
    <div class="card"><div class="label">ROI</div><div class="value">{{ "%+.1f"|format(m.roi * 100) }}%{% if m.void_fees %}<span class="tag">{{ "%.2f"|format(m.void_fees) }} void fees</span>{% endif %}</div></div>
    <div class="card"><div class="label">CLV (valid n)</div><div class="value">{{ "%+.1f"|format(m.avg_clv * 100) }} pp <span class="tag">{{ m.clv_valid_n }}</span>{% if m.clv_invalid_n %}<span class="tag">{{ m.clv_invalid_n }} invalid</span>{% endif %}</div></div>
    <div class="card"><div class="label">CLV ratio of means</div><div class="value">{{ "%+.1f"|format(m.clv_ratio_of_means * 100) }} pp</div></div>
    <div class="card"><div class="label">CLV median</div><div class="value">{{ "%+.1f"|format(m.clv_median * 100) }} pp</div></div>
    <div class="card"><div class="label">CLV CI95 (event-clustered)</div><div class="value">{% if m.clv_ci_low is not none %}[{{ "%+.1f"|format(m.clv_ci_low * 100) }}, {{ "%+.1f"|format(m.clv_ci_high * 100) }}] pp{% else %}-{% endif %} <span class="tag">{{ m.clv_events }} events</span></div></div>
    <div class="card"><div class="label">Net edge — mean of ratios (levered by cheap contracts)</div><div class="value {{ 'pos' if m.avg_net_edge >= 0 else 'neg' }}">{{ "%+.1f"|format(m.avg_net_edge * 100) }}% <span class="tag">{{ m.net_edge_n }}</span></div></div>
    <div class="card"><div class="label">Net edge ratio of means</div><div class="value {{ 'pos' if m.net_edge_ratio_of_means >= 0 else 'neg' }}">{{ "%+.1f"|format(m.net_edge_ratio_of_means * 100) }}%</div></div>
    <div class="card"><div class="label">Net edge median</div><div class="value {{ 'pos' if m.net_edge_median >= 0 else 'neg' }}">{{ "%+.1f"|format(m.net_edge_median * 100) }}%</div></div>
    <div class="card"><div class="label">Live net edge — mean of ratios (levered by cheap contracts)</div><div class="value {{ 'pos' if m.live_avg_net_edge >= 0 else 'neg' }}">{{ "%+.1f"|format(m.live_avg_net_edge * 100) }}% <span class="tag">{{ m.live_net_edge_n }}</span></div></div>
    <div class="card"><div class="label">Live net edge ratio of means</div><div class="value {{ 'pos' if m.live_net_edge_ratio_of_means >= 0 else 'neg' }}">{{ "%+.1f"|format(m.live_net_edge_ratio_of_means * 100) }}%</div></div>
    <div class="card"><div class="label">Live net edge median</div><div class="value {{ 'pos' if m.live_net_edge_median >= 0 else 'neg' }}">{{ "%+.1f"|format(m.live_net_edge_median * 100) }}%</div></div>
    <div class="card"><div class="label">Settled</div><div class="value">{{ m.settled }}</div></div>
    <div class="card"><div class="label">Open</div><div class="value">{{ m.open_bets }}</div></div>
    <div class="card"><div class="label">Win rate</div><div class="value">{{ "%.1f"|format(m.win_rate * 100) }}%</div></div>
    <div class="card"><div class="label">Open exposure</div><div class="value">{{ "%.2f"|format(m.open_exposure) }}</div></div>
  </div>

  {% if value_betting %}
  <h2>Value betting (Unibet) — live track</h2>
  <div class="cards">
    <div class="card"><div class="label">Value bets</div><div class="value">{{ value_betting.value }}</div></div>
    <div class="card"><div class="label">Settled</div><div class="value">{{ value_betting.realised.n or 0 }}</div></div>
    <div class="card"><div class="label">Yield</div><div class="value {{ 'pos' if (value_betting.realised.yield or 0) >= 0 else 'neg' }}">{{ "%+.1f"|format((value_betting.realised.yield or 0) * 100) }}%</div></div>
    <div class="card"><div class="label">CLV price, Unibet to Unibet</div><div class="value {{ 'pos' if (value_betting.clv_price.mean or 0) >= 0 else 'neg' }}">{{ "%+.2f"|format((value_betting.clv_price.mean or 0) * 100) }}%</div><div class="muted">n={{ value_betting.clv_price.n }}</div></div>
    <div class="card"><div class="label">CLV prob (fair-price move)</div><div class="value {{ 'pos' if (value_betting.clv_prob.mean or 0) >= 0 else 'neg' }}">{{ "%+.2f"|format((value_betting.clv_prob.mean or 0) * 100) }} pp</div><div class="muted">n={{ value_betting.clv_prob.n }}</div></div>
    <div class="card"><div class="label">Close coverage</div><div class="value {{ 'neg' if value_betting.coverage < 0.8 else '' }}">{{ "%.0f"|format(value_betting.coverage * 100) }}%</div><div class="muted">gate needs 80%</div></div>
    <div class="card"><div class="label">Credits left</div><div class="value">{{ value_betting.credits.remaining if value_betting.credits.remaining is not none else '-' }}</div><div class="muted">{{ value_betting.credits.spent_total }} spent / 30d</div></div>
  </div>
  <table>
    <thead><tr><th>Competition</th><th>Value bets</th><th>Mean edge</th><th>CLV prob (n)</th><th>CLV price (n)</th><th>vs sharp (not CLV)</th></tr></thead>
    <tbody>
    {% for name, row in value_betting.by_competition.items() %}
      <tr>
        <td>{{ name }}</td><td>{{ row.value }}</td>
        <td>{{ "%+.2f"|format((row.mean_edge or 0) * 100) }}%</td>
        <td class="{{ 'pos' if (row.clv_prob.mean or 0) >= 0 else 'neg' }}">{{ "%+.2f"|format((row.clv_prob.mean or 0) * 100) }} pp <span class="tag">{{ row.clv_prob.n }}</span></td>
        <td class="{{ 'pos' if (row.clv_price.mean or 0) >= 0 else 'neg' }}">{{ "%+.2f"|format((row.clv_price.mean or 0) * 100) }}% <span class="tag">{{ row.clv_price.n }}</span></td>
        <td>{{ "%+.2f"|format((row.edge_vs_sharp.mean or 0) * 100) }}% <span class="tag">{{ row.edge_vs_sharp.n }}</span></td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  <p class="muted">Entry is Unibet's own price. <strong>CLV price</strong> compares it with Unibet's closing price and is the gate's primary measure; <strong>CLV prob</strong> is whether the sharp fair price moved toward the selection and is the secondary. <strong>vs sharp</strong> compares Unibet with Pinnacle and is mostly the book's margin — it is shown for diagnosis and never satisfies the gate.</p>

  {% set cand = value_betting.candidate_clv %}
  {% if cand and cand.candidates %}
  <h3>Candidate-level CLV</h3>
  <div class="cards">
    <div class="card"><div class="label">Candidates</div><div class="value">{{ cand.candidates }}</div><div class="muted">{{ cand.n }} with a stored close</div></div>
    <div class="card"><div class="label">Candidate close coverage</div><div class="value {{ 'neg' if (cand.coverage or 0) < 0.8 else '' }}">{{ "%.0f"|format((cand.coverage or 0) * 100) }}%</div><div class="muted">gate needs 80%</div></div>
    <div class="card"><div class="label">Candidate CLV price, Unibet to Unibet</div><div class="value {% if cand.clv_price.mean is not none %}{{ 'pos' if cand.clv_price.mean >= 0 else 'neg' }}{% endif %}">{% if cand.clv_price.mean is not none %}{{ "%+.2f"|format(cand.clv_price.mean * 100) }}%{% else %}-{% endif %}</div><div class="muted">n={{ cand.clv_price.n }}</div></div>
    <div class="card"><div class="label">Candidate CLV price CI95 (event-clustered)</div><div class="value">{% if cand.clv_price.ci_low is not none and cand.clv_price.ci_high is not none %}[{{ "%+.2f"|format(cand.clv_price.ci_low * 100) }}, {{ "%+.2f"|format(cand.clv_price.ci_high * 100) }}]%{% else %}-{% endif %}</div></div>
    <div class="card"><div class="label">Candidate CLV prob (descriptive)</div><div class="value">{% if cand.clv_prob.mean is not none %}{{ "%+.2f"|format(cand.clv_prob.mean * 100) }} pp{% else %}-{% endif %}</div><div class="muted">n={{ cand.clv_prob.n }}</div></div>
  </div>
  <p class="muted">Measured on every candidate with a stored Unibet close, not only on the bets that settled. <strong>CLV prob</strong> is not informative in this comparison either way: the entry fair price comes from Pinnacle while the close is de-vigged from Unibet, so it is not positive by construction and it cannot confirm or deny the gate. Only <strong>CLV price</strong> decides the gate.</p>
  {% endif %}
  {% endif %}

  <h2>Bankroll</h2>
  {% if has_chart %}
  <canvas id="bankroll" height="90"></canvas>
  {% else %}
  <div class="placeholder">No settled bets yet — the chart appears after the first settlement.</div>
  {% endif %}

  <h2>Sleeves</h2>
  <table>
    <thead><tr><th>Sleeve</th><th>Sport / league</th><th>Rule</th><th>Bets</th><th>Staked</th><th>P&amp;L</th><th>ROI</th><th>CLV (valid n)</th><th>CLV median</th><th>Net edge, mean of ratios (levered by cheap contracts) (n)</th><th>Net edge ratio of means</th><th>Net edge median</th><th>Brier</th><th>Win rate</th><th>Open</th></tr></thead>
    <tbody>
    {% for row in by_sleeve if not row.retired %}
      <tr>
        <td><strong>{{ row.sleeve }}</strong>{% if row.retired %} <span class="tag">retired</span>{% endif %}</td>
        <td>{{ row.sport }}{% if row.league and row.league != row.sport %} / {{ row.league }}{% endif %}</td>
        <td>{{ row.rule }}</td>
        <td>{{ row.n }}</td><td>{{ "%.2f"|format(row.staked) }}</td>
        <td class="{{ 'pos' if row.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(row.profit) }}</td>
        <td>{{ "%+.1f"|format(row.roi * 100) }}%</td>
        <td>{{ "%+.1f"|format(row.avg_clv * 100) }} pp <span class="tag">{{ row.clv_valid_n }}</span>{% if row.clv_invalid_n %}<span class="tag">{{ row.clv_invalid_n }} invalid</span>{% endif %}</td>
        <td>{{ "%+.1f"|format(row.clv_median * 100) }} pp</td>
        <td class="{{ 'pos' if row.avg_net_edge >= 0 else 'neg' }}">{{ "%+.1f"|format(row.avg_net_edge * 100) }}% <span class="tag">{{ row.net_edge_n }}</span></td>
        <td class="{{ 'pos' if row.net_edge_ratio_of_means >= 0 else 'neg' }}">{{ "%+.1f"|format(row.net_edge_ratio_of_means * 100) }}%</td>
        <td class="{{ 'pos' if row.net_edge_median >= 0 else 'neg' }}">{{ "%+.1f"|format(row.net_edge_median * 100) }}%</td>
        <td>{{ "%.3f"|format(row.brier) if row.brier is not none else "-" }}</td>
        <td>{{ "%.1f"|format(row.win_rate * 100) }}%</td>
        <td>{{ row.open_bets }}</td>
      </tr>
    {% else %}
      <tr><td colspan="15" class="muted">No sleeves yet.</td></tr>
    {% endfor %}
    </tbody>
  </table>
  <p class="muted">CLV n counts valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded and shown as invalid. Net edge is CLV / entry price minus the entry fee. The mean of ratios is levered by cheap contracts, so the ratio of means and the median are the honest headline. Fees use Kalshi's un-rounded 0.07 x (1 - price) formula.</p>

  {% set archived = by_sleeve | selectattr('retired') | list %}
  {% if archived %}
  <details>
    <summary><strong>Archive</strong> — {{ archived|length }} retired sleeve{{ '' if archived|length == 1 else 's' }} (falsified by a pre-registered gate; history kept)</summary>
    <table>
      <thead><tr><th>Sleeve</th><th>Sport / league</th><th>Bets</th><th>Staked</th><th>P&amp;L</th><th>ROI</th><th>CLV (valid n)</th><th>Brier</th><th>Win rate</th></tr></thead>
      <tbody>
      {% for row in archived %}
        <tr>
          <td><strong>{{ row.sleeve }}</strong> <span class="tag">retired</span></td>
          <td>{{ row.sport }}{% if row.league and row.league != row.sport %} / {{ row.league }}{% endif %}</td>
          <td>{{ row.n }}</td><td>{{ "%.2f"|format(row.staked) }}</td>
          <td class="{{ 'pos' if row.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(row.profit) }}</td>
          <td>{{ "%+.1f"|format(row.roi * 100) }}%</td>
          <td>{{ "%+.1f"|format(row.avg_clv * 100) }} pp <span class="tag">{{ row.clv_valid_n }}</span></td>
          <td>{{ "%.3f"|format(row.brier) if row.brier is not none else "-" }}</td>
          <td>{{ "%.1f"|format(row.win_rate * 100) }}%</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
    <p class="muted">These sleeves are closed. They appear here so the record of what was tested is not lost, and so their P&amp;L is not mistaken for live activity. The reasoning and the gate that closed each one are in PREREGISTRATION.md.</p>
    {% if archived_bets %}
    <h3>Archived bets — {{ archived_bets|length }}</h3>
    <table>
      <thead><tr><th>Event</th><th>Sport</th><th>Title</th><th>Sleeve</th><th>Side</th><th>Entry</th><th>Status</th><th>Result</th><th>P&amp;L</th></tr></thead>
      <tbody>
      {% for bet in archived_bets %}
        <tr>
          <td>{{ bet.start_time or "-" }}</td>
          <td>{{ bet.sport or bet.tour }}</td>
          <td>{{ bet.title }}</td>
          <td>{{ bet.sleeve or bet.strategy }}</td>
          <td>{{ bet.side }}</td>
          <td>{{ "%.3f"|format(bet.entry_price) }}</td>
          <td>{{ bet.status }}</td>
          <td>{{ bet.result or "-" }}</td>
          <td class="{{ 'pos' if bet.profit and bet.profit >= 0 else 'neg' }}">{{ "%+.2f"|format(bet.profit or 0) }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
    {% endif %}
  </details>
  {% endif %}

  {% if gate_rows %}
  <h2>Decision gates</h2>
  <table>
    <thead><tr><th>Gate</th><th>n</th><th>Events</th><th>Mean (clustered)</th><th>Ratio of means</th><th>Median</th><th>CI95</th><th>Status</th></tr></thead>
    <tbody>
    {% for row in gate_rows %}
      <tr>
        <td>{{ row.name }}<br><span class="muted">{{ row.note }}</span></td>
        <td>{{ row.n }}</td>
        <td>{{ row.n_events }}</td>
        <td class="{{ 'pos' if row.mean >= 0 else 'neg' }}">{{ row.mean_display }}</td>
        <td>{{ row.ratio_display }}</td>
        <td>{{ row.median_display }}</td>
        <td>{{ row.ci_display }}</td>
        <td>{% if row.status in ('not fired', 'not established') %}<span class="muted">{{ row.status }}</span>{% else %}<span class="tag">{{ row.status }}</span>{% endif %}</td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  <p class="muted">Every CI95 is computed on per-event means, so bets sharing an event count once. Primary and control are net edge on valid closes only (clv_valid = 1); their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.</p>
  {% endif %}

  {% if execution %}
  <h2>Execution counterfactual (hypothesis, not a result)</h2>
  <table>
    <thead><tr><th>Leg</th><th>n</th><th>Staked</th><th>P&amp;L</th><th>ROI</th></tr></thead>
    <tbody>
      <tr>
        <td>Taker at ask (actual)</td><td>{{ execution.n }}</td><td>{{ "%.2f"|format(execution.staked) }}</td>
        <td class="{{ 'pos' if execution.taker_ask_profit >= 0 else 'neg' }}">{{ "%+.2f"|format(execution.taker_ask_profit) }}</td>
        <td>{{ "%+.1f"|format(execution.taker_ask_roi * 100) }}%</td>
      </tr>
      <tr>
        <td>Taker at bid</td><td>{{ execution.n }}</td><td>{{ "%.2f"|format(execution.staked) }}</td>
        <td class="{{ 'pos' if execution.taker_bid_profit >= 0 else 'neg' }}">{{ "%+.2f"|format(execution.taker_bid_profit) }}</td>
        <td>{{ "%+.1f"|format(execution.taker_bid_roi * 100) }}%</td>
      </tr>
      <tr>
        <td>Maker at bid</td><td>{{ execution.n }}</td><td>{{ "%.2f"|format(execution.staked) }}</td>
        <td class="{{ 'pos' if execution.maker_profit >= 0 else 'neg' }}">{{ "%+.2f"|format(execution.maker_profit) }}</td>
        <td>{{ "%+.1f"|format(execution.maker_roi * 100) }}%</td>
      </tr>
    </tbody>
  </table>
  <p class="muted">{{ execution.caveat }}. Maker fee {{ "%.4f"|format(execution.maker_fee_rate) }} x contracts x bid x (1 - bid), rounded up per order; adverse selection {{ "%.1f"|format(execution.adverse_selection_pp * 100) }}% of stake per fill. {{ execution.skipped_n }} settled rows skipped for a missing entry bid{% if execution.excluded_n %}; {{ execution.excluded_n }} unusable rows excluded{% endif %}{% if execution.derived_n %}. {{ execution.derived_n }} bids reconstructed as 2 x mid - ask because the quote was not captured{% endif %}.</p>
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
        <td>{{ "%+.1f"|format(bet.clv * 100) if bet.clv is not none and bet.clv_valid == 1 else "-" }}</td>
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


def _numeric(frame: pd.DataFrame, column: str) -> pd.Series:
    """Numeric view of a column; NaN for missing columns and bad values."""
    if column not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    return pd.to_numeric(frame[column], errors="coerce")


def _valid_clv_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep only rows whose close was captured before the event resolved.

    Legacy rows with a NULL ``clv_valid`` are excluded. An unknown capture
    time is not evidence of a pre-event line, and in-play closes inflate CLV
    because the market has already priced the outcome.
    """
    if frame.empty:
        return frame
    if "clv_valid" not in frame.columns:
        return frame.iloc[0:0]
    return frame[_numeric(frame, "clv_valid") == 1].copy()


def _fee_fraction(frame: pd.DataFrame) -> pd.Series:
    """Entry fee as a fraction of stake, zero where unknown."""
    stake = _numeric(frame, "stake").replace(0, np.nan)
    return (_numeric(frame, "entry_fee") / stake).fillna(0.0)


def _clv_price_frame(frame: pd.DataFrame) -> pd.DataFrame:
    usable = pd.DataFrame(
        {
            "clv": _numeric(frame, "clv"),
            "entry_price": _numeric(frame, "entry_price"),
            "fee_fraction": _fee_fraction(frame),
        }
    )
    usable = usable.dropna(subset=["clv", "entry_price"])
    return usable[usable["entry_price"] > 0]


def _ratio_of_means(frame: pd.DataFrame, include_fee: bool = False) -> float | None:
    """mean(CLV) / mean(entry price), optionally net of the mean fee fraction.

    Averaging per-bet ratios weights a 5c contract 20x as heavily as a 50c
    one, so a handful of cheap bets can carry the headline. The ratio of
    means is what an equally-weighted book actually earned.
    """
    usable = _clv_price_frame(frame)
    if usable.empty:
        return None
    value = float(usable["clv"].mean() / usable["entry_price"].mean())
    if include_fee:
        value -= float(usable["fee_fraction"].mean())
    return value


def _cluster_mean(values: pd.Series, events: pd.Series) -> dict[str, Any] | None:
    """Mean and t interval over per-event means.

    Bets on the same event are not independent, so collapse to one mean per
    event before computing the standard error.
    """
    if len(values) == 0:
        return None
    frame = pd.DataFrame(
        {
            "value": pd.to_numeric(values, errors="coerce"),
            "event": events.reindex(values.index).astype(str),
        }
    ).dropna(subset=["value"])
    frame = frame[frame["event"] != "nan"]
    if frame.empty:
        return None
    per_event = frame.groupby("event")["value"].mean()
    n = int(len(per_event))
    mean = float(per_event.mean())
    result: dict[str, Any] = {
        "n_events": n,
        "n": int(len(frame)),
        "mean": mean,
        "ci_low": None,
        "ci_high": None,
    }
    if n < 2:
        return result
    sem = float(stats.sem(per_event))
    if not np.isfinite(sem) or sem == 0.0:
        result["ci_low"] = result["ci_high"] = mean
    else:
        low, high = stats.t.interval(0.95, n - 1, loc=mean, scale=sem)
        result["ci_low"] = float(low)
        result["ci_high"] = float(high)
    return result


def _cluster_net_edge(frame: pd.DataFrame) -> dict[str, Any] | None:
    """Event-clustered net edge.

    ``model`` and ``underdog`` sleeves bet the same event often, so bet-level
    errors understate the variance. Collapse to one mean per event first.
    Callers are responsible for passing valid closes only.
    """
    if frame.empty or "event_ticker" not in frame.columns:
        return None
    edges = _net_edge_series(frame)
    if edges.empty:
        return None
    events = frame["event_ticker"].astype(str)
    result = _cluster_mean(edges, events)
    if result is None:
        return None
    result["median"] = float(edges.median())
    result["ratio_of_means"] = _ratio_of_means(frame, include_fee=True)
    return result


def _cluster_clv(frame: pd.DataFrame) -> dict[str, Any] | None:
    """CLV mean with an event-clustered CI."""
    if frame.empty or "event_ticker" not in frame.columns:
        return None
    clv = _numeric(frame, "clv").dropna()
    if clv.empty:
        return None
    events = frame.loc[clv.index, "event_ticker"].astype(str)
    return _cluster_mean(clv, events)


def _brier_cluster(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Paired Brier difference clustered by event. Positive = model worse."""
    block: dict[str, Any] = {
        "n": len(items),
        "n_events": 0,
        "mean": 0.0,
        "ci_low": None,
        "ci_high": None,
        "median": None,
    }
    if not items:
        return block
    values = pd.Series([item["diff"] for item in items], dtype=float)
    events = pd.Series([item["event"] for item in items])
    clustered = _cluster_mean(values, events)
    if clustered is not None:
        block.update(clustered)
    block["n"] = len(items)
    block["median"] = float(values.median())
    return block


def _skill_gate(
    rows: list[dict[str, Any]],
    model_version: str | None = None,
) -> dict[str, Any]:
    """Paired Brier: model vs market. mean > 0 means the model is worse.

    Clustered by event so one match is not counted once per model version.
    Per-sport blocks are split by ``model_version`` so ``elo-v1.0`` and
    ``tennis-v2.0`` are never pooled into one estimate, and a retired research
    arm cannot stand in for the deployed model.
    """
    items: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if model_version is not None and row.get("model_version") != model_version:
            continue
        if row.get("result") not in {"yes", "no"}:
            continue
        if row.get("model_prob") is None or row.get("fair_prob") is None:
            continue
        outcome = 1.0 if row["result"] == "yes" else 0.0
        items.append(
            {
                "sport": str(row.get("sport") or "unknown"),
                "event": str(
                    row.get("event_ticker")
                    or row.get("market_ticker")
                    or f"row-{index}"
                ),
                "model_version": row.get("model_version"),
                "created_at": str(row.get("created_at") or ""),
                "diff": (float(row["model_prob"]) - outcome) ** 2
                - (float(row["fair_prob"]) - outcome) ** 2,
            }
        )
    by_key: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        version = item["model_version"] or "unknown"
        by_key.setdefault(f"{item['sport']} ({version})", []).append(item)
    selected: list[dict[str, Any]] = []
    blocks: dict[str, dict[str, Any]] = {}
    for key, key_items in sorted(by_key.items()):
        block = _brier_cluster(key_items)
        block["model_version"] = key_items[0]["model_version"]
        blocks[key] = block
        selected.extend(key_items)
    pooled = _brier_cluster(selected)
    versions = {block["model_version"] for block in blocks.values()}
    pooled["model_version"] = versions.pop() if len(versions) == 1 else "mixed"
    pooled["by_sport"] = blocks
    return pooled


def _gate_rows(gates: dict[str, Any]) -> list[dict[str, Any]]:
    def fmt(value: float | None, unit: str) -> str:
        if value is None:
            return "-"
        if unit == "brier":
            return f"{value:+.4f}"
        return f"{value * 100:+.1f}%"

    def net_edge_row(name: str, entry: dict[str, Any], status: str, note: str) -> dict[str, Any]:
        return {
            "name": name,
            "n": entry.get("n_events", entry.get("n", 0)),
            "n_events": entry.get("n_events", entry.get("n", 0)),
            "n_bets": entry.get("n", 0),
            "mean": entry.get("mean", 0.0),
            "mean_display": fmt(entry.get("mean"), "pct"),
            "ratio_display": fmt(entry.get("ratio_of_means"), "pct"),
            "median_display": fmt(entry.get("median"), "pct"),
            "ci_display": (
                f"[{fmt(entry.get('ci_low'), 'pct')}, {fmt(entry.get('ci_high'), 'pct')}]"
            ),
            "status": status,
            "note": note,
        }

    def skill_row(name: str, entry: dict[str, Any]) -> dict[str, Any]:
        low = entry.get("ci_low")
        return {
            "name": name,
            "n": entry.get("n", 0),
            "n_events": entry.get("n_events", entry.get("n", 0)),
            "n_bets": entry.get("n", 0),
            "mean": entry.get("mean", 0.0),
            "mean_display": fmt(entry.get("mean"), "brier"),
            "ratio_display": "-",
            "median_display": fmt(entry.get("median"), "brier"),
            "ci_display": (
                f"[{fmt(low, 'brier')}, {fmt(entry.get('ci_high'), 'brier')}]"
            ),
            "status": "NO SKILL" if (low is not None and low > 0) else "not established",
            "note": "positive = model worse than market",
        }

    rows: list[dict[str, Any]] = []
    primary = gates.get("primary")
    if primary:
        low = primary.get("ci_low")
        high = primary.get("ci_high")
        if low is not None and low > 0:
            status = "FIRED"
        elif high is not None and high < 0:
            status = "FAILED"
        else:
            status = "not fired"
        rows.append(
            net_edge_row(
                "primary: underdog (live)",
                primary,
                status,
                "fires when CI95 lower bound > 0; "
                "FAILED when CI95 upper bound < 0",
            )
        )
    control = gates.get("control")
    if control:
        high = control.get("ci_high")
        rows.append(
            net_edge_row(
                "control: favorite (live)",
                control,
                "FIRED" if (high is not None and high < 0) else "not fired",
                "fires when CI95 upper bound < 0",
            )
        )
    skill = gates.get("skill")
    if skill:
        rows.append(skill_row("skill: model vs market (paired Brier)", skill))
        for key, block in sorted((skill.get("by_sport") or {}).items()):
            rows.append(skill_row(f"skill: {key}", block))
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
            "void_fees": 0.0,
            "payout": 0.0,
            "profit": 0.0,
            "roi": 0.0,
            "win_rate": 0.0,
            "avg_clv": 0.0,
            "clv_n": 0,
            "clv_valid_n": 0,
            "clv_invalid_n": 0,
            "clv_coverage": 0.0,
            "clv_positive_pct": 0.0,
            "clv_ratio_of_means": 0.0,
            "clv_median": 0.0,
            "clv_clustered_mean": 0.0,
            "clv_ci_low": None,
            "clv_ci_high": None,
            "clv_events": 0,
            "avg_net_edge": 0.0,
            "net_edge_n": 0,
            "net_edge_ratio_of_means": 0.0,
            "net_edge_median": 0.0,
            "brier": None,
            "log_loss": None,
            "max_drawdown": 0.0,
        }
    decided = frame[frame["result"].isin(["yes", "no"])].copy()
    voided = frame[frame["result"] == "void"]
    scalars = frame[frame["result"] == "scalar"]
    wins = int((decided["result"] == "yes").sum()) if not decided.empty else 0
    losses = int((decided["result"] == "no").sum()) if not decided.empty else 0
    void_mask = frame["result"] == "void"
    # Voids return the stake and are only charged the fee, so they must not
    # inflate the ROI denominator. Scalars still put the stake at risk.
    stakes = _numeric(frame, "stake")
    staked = float(stakes[~void_mask].fillna(0).sum())
    void_fees = float(_numeric(frame, "entry_fee")[void_mask].fillna(0).sum())
    payout = float(frame["payout"].fillna(0).sum())
    profit = float(frame["profit"].fillna(0).sum())
    valid = _valid_clv_frame(frame)
    clv = _numeric(valid, "clv").dropna()
    net_edge = _net_edge_series(valid)
    closing = _numeric(frame, "closing_price")
    flags = _numeric(frame, "clv_valid")
    clv_invalid_n = int((closing.notna() & (flags != 1)).sum())
    clv_ratio_of_means = _ratio_of_means(valid)
    net_edge_ratio_of_means = _ratio_of_means(valid, include_fee=True)
    clv_cluster = _cluster_clv(valid)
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
        "void_fees": round(void_fees, 2),
        "payout": round(payout, 2),
        "profit": round(profit, 2),
        "roi": profit / staked if staked else 0.0,
        "win_rate": wins / (wins + losses) if wins + losses else 0.0,
        "avg_clv": float(clv.mean()) if len(clv) else 0.0,
        "clv_n": int(len(clv)),
        "clv_valid_n": int(len(clv)),
        "clv_invalid_n": clv_invalid_n,
        "clv_coverage": float(len(clv) / len(frame)) if len(frame) else 0.0,
        "clv_positive_pct": float((clv > 0).mean()) if len(clv) else 0.0,
        "clv_ratio_of_means": clv_ratio_of_means if clv_ratio_of_means is not None else 0.0,
        "clv_median": float(clv.median()) if len(clv) else 0.0,
        "clv_clustered_mean": (
            clv_cluster["mean"] if clv_cluster is not None else 0.0
        ),
        "clv_ci_low": clv_cluster["ci_low"] if clv_cluster is not None else None,
        "clv_ci_high": clv_cluster["ci_high"] if clv_cluster is not None else None,
        "clv_events": clv_cluster["n_events"] if clv_cluster is not None else 0,
        "avg_net_edge": float(net_edge.mean()) if len(net_edge) else 0.0,
        "net_edge_n": int(len(net_edge)),
        "net_edge_ratio_of_means": (
            net_edge_ratio_of_means if net_edge_ratio_of_means is not None else 0.0
        ),
        "net_edge_median": float(net_edge.median()) if len(net_edge) else 0.0,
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


def _execution_counterfactual(frame: pd.DataFrame, ctx: AppContext) -> dict[str, Any]:
    """Taker-at-ask versus maker-at-bid on the same settled bets.

    The maker leg is a hypothesis: a paper fill at the quoted bid is
    unverifiable, because that bid may never have traded. Fees use Kalshi's
    per-order cent-rounded formula and the configured maker rate; every maker
    fill also pays the configured adverse-selection haircut.
    """
    execution = ctx.config.execution
    block: dict[str, Any] = {
        "n": 0,
        "skipped_n": 0,
        "excluded_n": 0,
        "derived_n": 0,
        "staked": 0.0,
        "taker_ask_profit": 0.0,
        "taker_ask_roi": 0.0,
        "taker_bid_profit": 0.0,
        "taker_bid_roi": 0.0,
        "maker_profit": 0.0,
        "maker_roi": 0.0,
        "maker_fee": 0.0,
        "maker_fee_rate": execution.maker_fee_rate,
        "taker_fee_rate": execution.taker_fee_rate,
        "adverse_selection_pp": execution.maker_adverse_selection_pp,
        "caveat": "paper maker fills are unverifiable; the quoted bid may never have traded",
    }
    required = {"entry_bid", "entry_price", "stake", "result", "profit"}
    if frame.empty or not required.issubset(frame.columns):
        return block
    results = frame["result"].astype(str)
    settled_leg = results.isin(["yes", "no", "scalar"])
    bids = _numeric(frame, "entry_bid")
    prices = _numeric(frame, "entry_price")
    stakes = _numeric(frame, "stake")
    # Legacy rows were placed before bids were captured. Reconstruct the bid
    # from the de-vigged mid and the ask (bid = 2*mid - ask) and label it.
    fairs = _numeric(frame, "fair_prob")
    derived_bids = 2.0 * fairs - prices
    derive = (
        bids.isna()
        & fairs.notna()
        & derived_bids.notna()
        & (derived_bids > 0)
        & (derived_bids < prices)
    )
    block["derived_n"] = int(derive.sum())
    bids = bids.where(~derive, derived_bids)
    usable = settled_leg & bids.notna() & (bids > 0) & (prices > 0) & (stakes > 0)
    usable &= ~((results == "scalar") & _numeric(frame, "settlement_value").isna())
    null_bid = settled_leg & bids.isna()
    block["skipped_n"] = int(null_bid.sum())
    block["excluded_n"] = int((settled_leg & ~usable & ~null_bid).sum())
    if not usable.any():
        return block

    rows = frame[usable].copy()
    rows["entry_bid"] = bids[usable]
    bids = _numeric(rows, "entry_bid")
    stakes = _numeric(rows, "stake")
    contracts = stakes / bids
    payout = pd.Series(0.0, index=rows.index)
    yes = rows["result"].astype(str) == "yes"
    scalar = rows["result"].astype(str) == "scalar"
    payout[yes] = contracts[yes]
    payout[scalar] = (contracts * _numeric(rows, "settlement_value"))[scalar]

    maker_fees = (
        np.ceil(execution.maker_fee_rate * contracts * bids * (1.0 - bids) * 100.0)
        / 100.0
    )
    taker_bid_fees = (
        np.ceil(execution.taker_fee_rate * contracts * bids * (1.0 - bids) * 100.0)
        / 100.0
    )
    adverse = execution.maker_adverse_selection_pp * stakes
    taker_ask_profit = float(_numeric(rows, "profit").fillna(0.0).sum())
    taker_bid_profit = float((payout - stakes - taker_bid_fees).sum())
    maker_profit = float((payout - stakes - maker_fees - adverse).sum())
    staked = float(stakes.sum())
    block.update(
        {
            "n": int(len(rows)),
            "staked": round(staked, 2),
            "taker_ask_profit": round(taker_ask_profit, 2),
            "taker_ask_roi": taker_ask_profit / staked if staked else 0.0,
            "taker_bid_profit": round(taker_bid_profit, 2),
            "taker_bid_roi": taker_bid_profit / staked if staked else 0.0,
            "maker_profit": round(maker_profit, 2),
            "maker_roi": maker_profit / staked if staked else 0.0,
            "maker_fee": round(float(maker_fees.sum()), 2),
        }
    )
    return block


def _value_betting(ctx: AppContext) -> dict[str, Any]:
    """Live Unibet value-betting track, or an empty dict when it has no data.

    Imported lazily and guarded: a missing or unreadable ``unibet_scan.db`` must
    never break the Kalshi dashboard.
    """
    try:
        from .valuebet import report as value_report

        payload = value_report(ctx)
    except Exception:  # noqa: BLE001 - the dashboard must always render
        return {}
    if not payload.get("candidates"):
        return {}
    try:
        from .valuebet import candidate_clv_summary

        payload["candidate_clv"] = candidate_clv_summary(ctx)
    except Exception:  # noqa: BLE001 - additive block, never fatal
        payload["candidate_clv"] = {}
    coverage = 0.0
    if payload.get("value"):
        coverage = float(
            (payload.get("clv_price") or {}).get("n", 0)
        ) / float(payload["value"])
    payload["coverage"] = coverage
    return payload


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
        primary_frame = _valid_clv_frame(live_settled[live_settled["rule"] == "underdog"])
        control_frame = _valid_clv_frame(live_settled[live_settled["rule"] == "favorite"])
    else:
        primary_frame = live_settled.iloc[0:0]
        control_frame = live_settled.iloc[0:0]
    gates = {
        "primary": _cluster_net_edge(primary_frame),
        "control": _cluster_net_edge(control_frame),
        "skill": _skill_gate(predictions or []),
    }
    gate_rows = _gate_rows(gates)
    if frame.empty:
        open_frame = frame
        open_bets: list[dict[str, Any]] = []
        archived_bets: list[dict[str, Any]] = []
    else:
        sleeve_series = (
            frame["sleeve"]
            if "sleeve" in frame.columns
            else pd.Series(index=frame.index, dtype=object)
        )
        if "strategy" in frame.columns:
            sleeve_series = sleeve_series.fillna(frame["strategy"])
        frame["_retired_sleeve"] = sleeve_series.isin(retired).fillna(False)
        open_frame = frame[
            (frame["status"] == "open") & (~frame["_retired_sleeve"])
        ].copy()
        open_bets = (
            _clean_records(open_frame.sort_values("start_time"))
            if not open_frame.empty
            else []
        )
        archived_bets = (
            _clean_records(
                frame[frame["_retired_sleeve"]].sort_values(
                    "start_time", ascending=False
                )
            )
            if bool(frame["_retired_sleeve"].any())
            else []
        )
    recent = (
        _clean_records(live_settled.sort_values("settled_at", ascending=False).head(20))
        if not live_settled.empty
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
    execution = _execution_counterfactual(settled, ctx)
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
        "live_clv_valid_n": live_metrics["clv_valid_n"],
        "live_clv_invalid_n": live_metrics["clv_invalid_n"],
        "live_clv_median": live_metrics["clv_median"],
        "live_clv_ratio_of_means": live_metrics["clv_ratio_of_means"],
        "live_avg_net_edge": live_metrics["avg_net_edge"],
        "live_net_edge_n": live_metrics["net_edge_n"],
        "live_net_edge_ratio_of_means": live_metrics["net_edge_ratio_of_means"],
        "live_net_edge_median": live_metrics["net_edge_median"],
        "execution": execution,
        "gate_rows": gate_rows,
        "skill_gate": gates["skill"],
    }
    context = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "model_version": model_version,
        "model_state_at": _model_state_at(ctx),
        "m": metrics,
        "by_sleeve": by_sleeve,
        "gate_rows": gate_rows,
        "execution": execution,
        "open_bets": open_bets,
        "recent": recent,
        "archived_bets": archived_bets,
        "calibration": _calibration(settled),
        "chart_labels": json.dumps(chart_labels),
        "chart_values": json.dumps(chart_values),
        "has_chart": bool(chart_labels),
        "health": health,
        "model_health": model_health(ctx),
        "value_betting": _value_betting(ctx),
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
        f"- Void fees: {metrics['void_fees']:+.2f} (void stakes excluded from the ROI denominator)",
        f"- CLV: {metrics['avg_clv'] * 100:+.1f} pp (valid n={metrics['clv_valid_n']}, invalid n={metrics['clv_invalid_n']})",
        f"- CLV ratio of means: {metrics['clv_ratio_of_means'] * 100:+.1f} pp",
        f"- CLV median: {metrics['clv_median'] * 100:+.1f} pp",
        (
            f"- CLV CI95 (event-clustered): "
            f"[{metrics['clv_ci_low'] * 100:+.1f}, {metrics['clv_ci_high'] * 100:+.1f}] pp "
            f"(events={metrics['clv_events']})"
            if metrics.get("clv_ci_low") is not None
            else "- CLV CI95 (event-clustered): n/a"
        ),
        f"- Net edge, mean of ratios (levered by cheap contracts): {metrics['avg_net_edge'] * 100:+.1f}% (n={metrics['net_edge_n']})",
        f"- Net edge ratio of means: {metrics['net_edge_ratio_of_means'] * 100:+.1f}%",
        f"- Net edge median: {metrics['net_edge_median'] * 100:+.1f}%",
        f"- Live CLV: {metrics['live_avg_clv'] * 100:+.1f} pp (valid n={metrics['live_clv_valid_n']}, invalid n={metrics['live_clv_invalid_n']})",
        f"- Live net edge, mean of ratios (levered by cheap contracts): {metrics['live_avg_net_edge'] * 100:+.1f}% (n={metrics['live_net_edge_n']})",
        f"- Live net edge ratio of means: {metrics['live_net_edge_ratio_of_means'] * 100:+.1f}%",
        f"- Live net edge median: {metrics['live_net_edge_median'] * 100:+.1f}%",
        f"- Settled: {metrics['settled']}",
        f"- Open: {metrics['open_bets']}",
        f"- Win rate: {metrics['win_rate'] * 100:.1f}%",
        f"- Brier: {metrics['brier']:.3f}" if metrics["brier"] is not None else "- Brier: n/a",
        "",
        "## Sleeves",
        "",
        "| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in by_sleeve:
        brier = f"{row['brier']:.3f}" if row["brier"] is not None else "n/a"
        label = f"{row['sleeve']} (retired)" if row.get("retired") else row["sleeve"]
        lines.append(
            f"| {label} | {row['sport']} | {row['league']} | {row['rule']} | "
            f"{row['n']} | {row['open_bets']} | {row['staked']:.2f} | {row['profit']:+.2f} | "
            f"{row['roi'] * 100:+.1f}% | {row['avg_clv'] * 100:+.1f} pp ({row['clv_valid_n']}) | "
            f"{row['clv_median'] * 100:+.1f} pp | "
            f"{row['avg_net_edge'] * 100:+.1f}% ({row['net_edge_n']}) | "
            f"{row['net_edge_ratio_of_means'] * 100:+.1f}% | "
            f"{row['net_edge_median'] * 100:+.1f}% | {brier} |"
        )
    lines.extend(
        [
            "",
            "Net edge is CLV / entry price minus the entry fee. The per-bet mean "
            "of ratios is levered by cheap contracts; the ratio of means and the "
            "median are the honest headline. CLV uses valid closes only "
            "(clv_valid = 1); in-play and legacy NULL rows are excluded.",
        ]
    )
    lines.extend(
        [
            "",
            "## Decision gates (event-clustered net edge)",
            "",
            "| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |",
            "|---|---:|---:|---:|---:|---:|---|---|",
        ]
    )
    for row in metrics.get("gate_rows", []):
        lines.append(
            f"| {row['name']} | {row['n']} | {row['n_events']} | {row['mean_display']} | "
            f"{row['ratio_display']} | {row['median_display']} | "
            f"{row['ci_display']} | {row['status']} |"
        )
    lines.extend(
        [
            "",
            "Primary and control are net edge on valid closes, clustered by event; "
            "their mean is the mean of per-bet ratios, which cheap contracts "
            "lever. The skill gate is the paired Brier score (model vs market) on "
            "settled predictions, clustered by event and split by sport and model "
            "version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive "
            "means the model is worse than the market.",
        ]
    )
    execution = metrics.get("execution") or {}
    lines.extend(
        [
            "",
            "## Execution counterfactual (hypothesis, not a result)",
            "",
            "| Leg | n | Staked | P&L | ROI |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    if execution.get("n"):
        for label, profit_key, roi_key in (
            ("Taker at ask (actual)", "taker_ask_profit", "taker_ask_roi"),
            ("Taker at bid", "taker_bid_profit", "taker_bid_roi"),
            ("Maker at bid", "maker_profit", "maker_roi"),
        ):
            lines.append(
                f"| {label} | {execution['n']} | {execution.get('staked', 0.0):.2f} | "
                f"{execution.get(profit_key, 0.0):+.2f} | "
                f"{execution.get(roi_key, 0.0) * 100:+.1f}% |"
            )
    else:
        lines.append("| No settled bets carry an entry bid | 0 | 0.00 | +0.00 | +0.0% |")
    lines.append("")
    lines.append(execution.get("caveat", "paper maker fills are unverifiable"))
    lines.append(
        f"Skipped: {execution.get('skipped_n', 0)} settled rows with no entry bid, "
        f"{execution.get('excluded_n', 0)} unusable rows."
    )
    if execution.get("derived_n"):
        lines.append(
            f"Reconstructed {execution['derived_n']} bids as 2 x mid - ask because "
            "the quote was not captured at placement."
        )
    lines.append("Paper trading only. No real money is placed.")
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
