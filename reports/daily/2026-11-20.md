# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1331.14
- Realized P&L: -35.29
- ROI: -4.1%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.3 pp (valid n=857, invalid n=0)
- CLV ratio of means: -0.6 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, -0.1] pp (events=521)
- Net edge, mean of ratios (levered by cheap contracts): -3.7% (n=857)
- Net edge ratio of means: -5.0%
- Net edge median: -5.6%
- Live CLV: -0.3 pp (valid n=668, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -5.0% (n=668)
- Live net edge ratio of means: -5.6%
- Live net edge median: -6.3%
- Settled: 857
- Open: 32
- Win rate: 39.7%
- Brier: 0.215

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 151 | 4 | 151.00 | -37.41 | -24.8% | +0.9 pp (151) | -0.5 pp | -0.7% (151) | -2.3% | -6.4% | 0.184 |
| soccer_favorite | soccer | multiple | favorite | 99 | 6 | 99.00 | -3.27 | -3.3% | -1.6 pp (99) | -0.5 pp | -6.1% (99) | -6.4% | -4.0% | 0.243 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 98 | 7 | 98.00 | +14.76 | +15.1% | -0.3 pp (98) | -0.5 pp | -6.6% (98) | -6.6% | -7.9% | 0.200 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 120 | 1 | 120.00 | +20.97 | +17.5% | -0.4 pp (120) | -0.5 pp | -4.7% (120) | -4.9% | -5.1% | 0.251 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 133 | 1 | 133.00 | -0.46 | -0.3% | -0.6 pp (133) | -0.5 pp | -7.1% (133) | -6.9% | -6.4% | 0.209 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 23 | 5 | 23.00 | -7.86 | -34.2% | -0.8 pp (23) | -0.5 pp | -7.7% (23) | -7.2% | -6.5% | 0.257 |
| ufc_underdog | ufc | ufc | underdog | 44 | 8 | 44.00 | -5.55 | -12.6% | -0.6 pp (44) | -0.5 pp | -7.3% (44) | -6.7% | -6.6% | 0.210 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 426 | 426 | -4.7% | -5.1% | -6.6% | [-6.7%, -2.8%] | not fired |
| control: favorite (live) | 99 | 99 | -6.1% | -6.4% | -4.0% | [-8.2%, -4.0%] | FIRED |
| skill: model vs market (paired Brier) | 1573 | 603 | +0.0141 | - | +0.0090 | [+0.0072, +0.0210] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 388 | 194 | +0.0195 | - | +0.0132 | [+0.0065, +0.0326] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 369 | 123 | +0.0054 | - | +0.0050 | [-0.0021, +0.0128] | not established |
| skill: tennis (elo-v1.0) | 527 | 264 | +0.0077 | - | +0.0074 | [-0.0032, +0.0187] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 36 | 18 | +0.0965 | - | +0.1059 | [+0.0223, +0.1706] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 834 | 834.00 | -34.96 | -4.2% |
| Taker at bid | 834 | 834.00 | -5.17 | -0.6% |
| Maker at bid | 834 | 834.00 | +21.15 | +2.5% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.