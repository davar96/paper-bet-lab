# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1354.19
- Realized P&L: -34.25
- ROI: -4.1%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.3 pp (valid n=837, invalid n=0)
- CLV ratio of means: -0.6 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, -0.1] pp (events=505)
- Net edge, mean of ratios (levered by cheap contracts): -3.7% (n=837)
- Net edge ratio of means: -5.0%
- Net edge median: -5.6%
- Live CLV: -0.3 pp (valid n=648, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -5.0% (n=648)
- Live net edge ratio of means: -5.6%
- Live net edge median: -6.3%
- Settled: 837
- Open: 11
- Win rate: 40.0%
- Brier: 0.215

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 141 | 4 | 141.00 | -34.36 | -24.4% | +1.0 pp (141) | -0.5 pp | -0.5% (141) | -2.1% | -6.5% | 0.185 |
| soccer_favorite | soccer | multiple | favorite | 95 | 3 | 95.00 | -1.33 | -1.4% | -1.6 pp (95) | -0.5 pp | -6.1% (95) | -6.4% | -3.9% | 0.242 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 94 | 3 | 94.00 | +8.67 | +9.2% | -0.3 pp (94) | -0.5 pp | -6.6% (94) | -6.7% | -8.1% | 0.195 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 120 | 0 | 120.00 | +20.97 | +17.5% | -0.4 pp (120) | -0.5 pp | -4.7% (120) | -4.9% | -5.1% | 0.251 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 131 | 1 | 131.00 | +1.68 | +1.3% | -0.6 pp (131) | -0.5 pp | -7.1% (131) | -6.8% | -6.4% | 0.213 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 23 | 0 | 23.00 | -7.86 | -34.2% | -0.8 pp (23) | -0.5 pp | -7.7% (23) | -7.2% | -6.5% | 0.257 |
| ufc_underdog | ufc | ufc | underdog | 44 | 0 | 44.00 | -5.55 | -12.6% | -0.6 pp (44) | -0.5 pp | -7.3% (44) | -6.7% | -6.6% | 0.210 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 410 | 410 | -4.7% | -5.1% | -6.6% | [-6.7%, -2.7%] | not fired |
| control: favorite (live) | 95 | 95 | -6.1% | -6.4% | -3.9% | [-8.3%, -3.9%] | FIRED |
| skill: model vs market (paired Brier) | 1533 | 583 | +0.0135 | - | +0.0088 | [+0.0064, +0.0205] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 356 | 178 | +0.0174 | - | +0.0103 | [+0.0036, +0.0311] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 366 | 122 | +0.0055 | - | +0.0054 | [-0.0019, +0.0130] | not established |
| skill: tennis (elo-v1.0) | 522 | 261 | +0.0080 | - | +0.0074 | [-0.0031, +0.0191] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 36 | 18 | +0.0965 | - | +0.1059 | [+0.0223, +0.1706] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 814 | 814.00 | -33.92 | -4.2% |
| Taker at bid | 814 | 814.00 | -5.12 | -0.6% |
| Maker at bid | 814 | 814.00 | +20.46 | +2.5% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.