# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1380.78
- Realized P&L: +1.82
- ROI: +0.4%
- Void fees: +0.00 (void stakes excluded from the ROI denominator)
- CLV: +0.1 pp (valid n=443, invalid n=0)
- CLV ratio of means: +0.2 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.8, +0.6] pp (events=215)
- Net edge, mean of ratios (levered by cheap contracts): -0.7% (n=443)
- Net edge ratio of means: -3.8%
- Net edge median: -5.0%
- Live CLV: +0.1 pp (valid n=257, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -2.0% (n=257)
- Live net edge ratio of means: -4.1%
- Live net edge median: -5.6%
- Settled: 444
- Open: 20
- Win rate: 42.6%
- Brier: 0.223

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 44 | 1 | 44.00 | -7.76 | -17.6% | +3.6 pp (44) | +0.5 pp | +12.3% (44) | +4.3% | -2.7% | 0.235 |
| nba_underdog | nba | nba | underdog | 46 | 4 | 46.00 | -4.85 | -10.5% | +4.0 pp (46) | -0.5 pp | +13.7% (46) | +7.0% | -4.7% | 0.199 |
| soccer_favorite | soccer | multiple | favorite | 49 | 1 | 49.00 | -8.61 | -17.6% | -3.0 pp (49) | -0.5 pp | -8.0% (49) | -8.3% | -4.0% | 0.266 |
| soccer_model (retired) | soccer | multiple | model | 32 | 2 | 32.00 | +1.21 | +3.8% | +1.7 pp (32) | -0.5 pp | +9.6% (32) | +0.4% | -3.6% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 47 | 2 | 47.00 | +12.77 | +27.2% | +0.5 pp (47) | -0.5 pp | -3.5% (47) | -3.2% | -7.4% | 0.210 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 49 | 1 | 49.00 | +16.79 | +34.3% | -0.1 pp (49) | -0.5 pp | -3.4% (49) | -4.3% | -5.5% | 0.264 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 50 | 0 | 50.00 | +6.78 | +13.6% | -0.4 pp (50) | -0.5 pp | -6.0% (50) | -6.0% | -6.2% | 0.226 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 7 | 4 | 7.00 | +0.16 | +2.3% | -0.7 pp (6) | -0.5 pp | -6.8% (6) | -6.1% | -5.7% | 0.199 |
| ufc_underdog | ufc | ufc | underdog | 10 | 5 | 10.00 | -4.88 | -48.8% | -0.5 pp (10) | -0.5 pp | -6.8% (10) | -5.8% | -5.3% | 0.217 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 153 | 153 | +0.6% | -1.0% | -6.3% | [-4.4%, +5.6%] | not fired |
| control: favorite (live) | 49 | 49 | -8.0% | -8.3% | -4.0% | [-12.1%, -3.9%] | FIRED |
| skill: model vs market (paired Brier) | 636 | 179 | +0.0124 | - | +0.0105 | [+0.0009, +0.0239] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 80 | 40 | +0.0272 | - | +0.0230 | [-0.0036, +0.0580] | not established |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 99 | 33 | +0.0080 | - | +0.0034 | [-0.0061, +0.0221] | not established |
| skill: tennis (elo-v1.0) | 204 | 102 | +0.0060 | - | +0.0073 | [-0.0105, +0.0224] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 424 | 424.00 | +2.03 | +0.5% |
| Taker at bid | 424 | 424.00 | +17.17 | +4.1% |
| Maker at bid | 424 | 424.00 | +30.12 | +7.1% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 406 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.