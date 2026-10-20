# Paper Bet Lab

An unattended, paper-only tennis trading experiment.

The lab watches Kalshi ATP/WTA match-winner markets, compares a frozen Elo
model against the market, records hypothetical €1 bets, captures closing
prices, settles from Kalshi results, and publishes CLV/ROI reports.

**No real money. No betting account. No deposits.** The entire bankroll is
simulated.

## Why

Public-data tennis models have a poor record against sharp closing lines. This
project measures that honestly instead of assuming an edge. The primary metric
is closing-line value (CLV), not short-term profit.

## Quick start

```bash
cd ~/Dev/paper-bet-lab
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e '.[dev]'
paperlab build-model
paperlab backtest
paperlab scan --dry-run
paperlab report
```

Start the paper ledger:

```bash
paperlab scan
paperlab report
```

To capture closing prices and settle later:

```bash
paperlab close
paperlab settle
paperlab report
```

## Configuration

Edit `config.yaml`:

- `bankroll.starting`: paper bankroll, default €100.
- `bankroll.stake`: flat stake, default €1.
- `bankroll.stop_below`: stop placing bets below this bankroll, default €50.
- `strategy.min_edge`: minimum model edge over the fair market probability.
- `strategy.min_ev`: minimum expected value after Kalshi fees.
- `strategy.min_volume`, `min_open_interest`, `max_spread`: liquidity filters.
- `tennis.tours`: `atp`, `wta`, or both.

## Model

`elo-v1.0` is deliberately simple:

- Overall Elo rating, K=32, initial rating 1500.
- Match data from the Sackmann ATP/WTA archive (2010–2025) plus
  tennis-data.co.uk 2026 results through the latest refresh.
- Retirements, walkovers, and non-hard/clay/grass surfaces are excluded from
  rating updates.
- A logistic calibration maps Elo difference to win probability. It is trained
  on 2015–2023 and evaluated on 2024–2026.
- Preliminary 2026 market check: model Brier 0.2156 vs Pinnacle-implied
  0.2001 on 3,956 matches. The model is worse than the market, as expected.
- The model and calibration are frozen before paper trading. Do not tune them
  during the experiment.

Surface-specific Elo ratings are stored in the state file for a future version,
but v1.0 predictions use the overall rating. This is intentional: it keeps the
first experiment simple and reproducible.

## Strategy

For each upcoming Kalshi ATP/WTA match:

1. Require a two-sided market with volume ≥ $500, open interest ≥ 100,
   spread ≤ 5¢, and price between 0.10 and 0.90.
2. Compute a fair probability from the two fighters' mid prices.
3. Require `model probability − fair probability ≥ 5%`.
4. Require positive expected value after the Kalshi taker fee:
   `0.07 × contracts × P × (1−P)`.
5. Place a €1 paper bet at the ask.
6. Capture the closing mid price 45 minutes before the start.
7. Settle from Kalshi's market result.

A control sleeve mirrors every model pick with a €1 bet on the market favorite
for the same event, using the same fees.

## Reports

`paperlab report` writes:

- `reports/latest.html` — bankroll, CLV, ROI, calibration, open bets.
- `reports/latest.md` — concise summary.
- `reports/daily/YYYY-MM-DD.md`
- `reports/weekly/YYYY-Www.md`

The primary verdict metric is **CLV > 0 with a 95% confidence interval
excluding zero after 300+ settled bets**. ROI is secondary.

## GitHub Actions

1. Create a GitHub repository and push this project.
2. Commit `data/model/` and `data/paper.db` so the workflow starts with the
   frozen model and an existing ledger.
3. Enable Actions. The workflow runs every 30 minutes and commits updated
   ledger/report files.
4. The weekly model workflow rebuilds Elo ratings from the latest Sackmann
   data. Calibration coefficients stay frozen.

Scheduled workflows can be disabled after 60 days of repository inactivity.
The daily ledger commits normally count as activity; if the workflow is paused,
re-enable it from the Actions tab.

## Data sources and licenses

- **Kalshi** public market data: read-only, no API key. Subject to Kalshi's
  terms. This project does not place orders.
- **ESPN** public endpoints: unofficial, subject to ESPN's terms. Used only as
  a result fallback; Kalshi settlement is authoritative.
- **Sackmann tennis archive** (mirror): CC BY-NC-SA 4.0. Personal,
  non-commercial use only. Attribution required. Raw data is not redistributed
  in this repository.
- **tennis-data.co.uk**: planned for historical odds comparison; not required
  for the live paper ledger.

## Disclaimer

This is a research experiment. It is not betting advice, not a promise of
profit, and not connected to any betting account. If you use anything here with
real money, you are responsible for your own decisions and losses.
