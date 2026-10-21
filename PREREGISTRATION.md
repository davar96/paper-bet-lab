# Pre-registration

Frozen before the first paper bet. Do not tune the model or rules during the
experiment.

Status: model built 2026-10-21 from results through 2026-10-18. First paper
bets placed 2026-10-21.

Execution note (2026-10-21): the GitHub Actions schedule missed the first
closing/settlement window. The first 9 paper bets were archived and the ledger
was reset to start clean under local cron. The model, strategy, thresholds,
stake, and universe are unchanged. This is an execution fix, not a strategy
change.

## Hypothesis

A public-data Elo model cannot beat Kalshi ATP/WTA closing prices after fees
and spread. The expected result is no positive CLV. The experiment exists to
measure that honestly.

## Universe

- ATP and WTA singles.
- Kalshi series `KXATPMATCH` and `KXWTAMATCH`.
- Full-match winner markets only.
- Matches starting within the next 48 hours.
- Two-sided market required.
- Volume ≥ $500, open interest ≥ 100, spread ≤ 5¢, price 0.10–0.90.

## Model

- Version: `elo-v1.0`.
- Overall Elo, K=32, initial 1500.
- Data: Sackmann archive 2010–2025 plus tennis-data.co.uk 2026 results.
- Exclude retirements, walkovers, and surfaces other than hard/clay/grass from
  rating updates.
- Logistic calibration on Elo difference, trained 2015–2023.
- Calibration test window: 2024–2026.
- Preliminary 2026 market check: model Brier 0.2156 vs Pinnacle-implied 0.2001
  on 3,956 matches. This is a warning sign, not a reason to tune the model.
- Model and calibration frozen for the experiment.

## Bet rule

- Fair probability = average of the two fighters' mid-implied probabilities,
  adjusted so the two sides sum to 1.
- Entry price = Kalshi yes ask.
- Require `model probability − fair probability ≥ 5%`.
- Require expected value after fees ≥ 3%.
- Stake: €1 flat.
- Max 5 new bets per day.
- Do not place a bet less than 10 minutes before the scheduled start.
- Max open exposure: 10% of current bankroll.
- Stop placing new bets if bankroll < €50.
- No parlays, no live betting, no chasing.

## Fees

Kalshi taker fee per contract:

`0.07 × contracts × price × (1 − price)`

For a €1 stake at price `P`, the fee is approximately `0.07 × (1 − P)` euros.
The bid/ask spread is paid through the ask entry price.

## Closing line

Capture the market mid approximately 45 minutes before the scheduled start.
CLV is `closing mid − entry ask` for the backed side.

## Metrics

Primary:

- Mean CLV and percentage of bets with positive CLV.
- 95% bootstrap confidence interval for mean CLV.
- Verdict requires 300+ settled bets.

Secondary:

- ROI on turnover.
- Brier score and log loss.
- Calibration by model-probability bucket.
- Maximum drawdown.
- Win rate.
- Control sleeve: €1 on the market favorite for the same events.

## Stopping rules

- Stop placing new bets if bankroll < €50.
- Stop the experiment after 6 months or 300+ settled bets.
- Stop if the data pipeline is broken for more than 7 consecutive days.
- Do not change the model, thresholds, stake, or universe in response to
  results.

## Expected outcome

No positive CLV. If CLV is positive with a confidence interval excluding zero,
continue paper trading for another 6 months with better data. Do not move to
real money on the basis of this experiment alone.
