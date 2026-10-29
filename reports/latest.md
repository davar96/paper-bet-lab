# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1384.72
- Realized P&L: -8.00
- ROI: -1.9%
- Void fees: +0.00 (void stakes excluded from the ROI denominator)
- CLV: +0.1 pp (valid n=422, invalid n=0)
- CLV ratio of means: +0.2 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.9, +0.6] pp (events=201)
- Net edge, mean of ratios (levered by cheap contracts): -0.4% (n=422)
- Net edge ratio of means: -3.7%
- Net edge median: -4.9%
- Live CLV: +0.1 pp (valid n=239, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -1.7% (n=239)
- Live net edge ratio of means: -4.0%
- Live net edge median: -5.6%
- Settled: 422
- Open: 7
- Win rate: 42.1%
- Brier: 0.219

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 44 | 1 | 44.00 | -7.76 | -17.6% | +3.6 pp (44) | +0.5 pp | +12.3% (44) | +4.3% | -2.7% | 0.235 |
| nba_underdog | nba | nba | underdog | 45 | 0 | 45.00 | -7.36 | -16.3% | +4.1 pp (45) | -0.5 pp | +14.2% (45) | +7.3% | -4.7% | 0.192 |
| soccer_favorite | soccer | multiple | favorite | 45 | 0 | 45.00 | -8.37 | -18.6% | -3.2 pp (45) | -0.5 pp | -8.3% (45) | -8.6% | -4.0% | 0.265 |
| soccer_model (retired) | soccer | multiple | model | 29 | 5 | 29.00 | -1.43 | -4.9% | +2.0 pp (29) | -0.5 pp | +11.0% (29) | +1.0% | -3.2% | 0.165 |
| soccer_underdog | soccer | multiple | underdog | 44 | 0 | 44.00 | +5.57 | +12.7% | +0.6 pp (44) | -0.5 pp | -2.9% (44) | -2.6% | -7.3% | 0.194 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 44 | 1 | 44.00 | +18.39 | +41.8% | -0.1 pp (44) | -0.5 pp | -3.6% (44) | -4.5% | -5.6% | 0.257 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 45 | 0 | 45.00 | +7.27 | +16.2% | -0.4 pp (45) | -0.5 pp | -6.1% (45) | -6.0% | -6.2% | 0.226 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 6 | 0 | 6.00 | +0.37 | +6.2% | -0.7 pp (6) | -0.5 pp | -6.8% (6) | -6.1% | -5.7% | 0.199 |
| ufc_underdog | ufc | ufc | underdog | 10 | 0 | 10.00 | -4.88 | -48.8% | -0.5 pp (10) | -0.5 pp | -6.8% (10) | -5.8% | -5.3% | 0.217 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 144 | 144 | +1.2% | -0.6% | -6.2% | [-4.2%, +6.5%] | not fired |
| control: favorite (live) | 45 | 45 | -8.3% | -8.6% | -4.0% | [-12.7%, -3.8%] | FIRED |
| skill: model vs market (paired Brier) | 594 | 160 | +0.0129 | - | +0.0110 | [+0.0005, +0.0253] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 74 | 37 | +0.0273 | - | +0.0225 | [-0.0053, +0.0600] | not established |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 87 | 29 | +0.0125 | - | +0.0034 | [-0.0012, +0.0263] | not established |
| skill: tennis (elo-v1.0) | 180 | 90 | +0.0047 | - | +0.0073 | [-0.0133, +0.0227] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 402 | 402.00 | -7.78 | -1.9% |
| Taker at bid | 402 | 402.00 | +6.03 | +1.5% |
| Maker at bid | 402 | 402.00 | +18.33 | +4.6% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 402 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.