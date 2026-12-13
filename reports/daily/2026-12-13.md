# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1342.84
- Realized P&L: -54.01
- ROI: -4.2%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.3 pp (valid n=1278, invalid n=0)
- CLV ratio of means: -0.8 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, -0.2] pp (events=807)
- Net edge, mean of ratios (levered by cheap contracts): -4.6% (n=1278)
- Net edge ratio of means: -5.4%
- Net edge median: -6.2%
- Live CLV: -0.4 pp (valid n=1089, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -5.6% (n=1089)
- Live net edge ratio of means: -5.8%
- Live net edge median: -6.4%
- Settled: 1280
- Open: 3
- Win rate: 38.8%
- Brier: 0.214

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 252 | 3 | 252.00 | -25.85 | -10.3% | +0.4 pp (252) | -0.5 pp | -3.0% (252) | -3.9% | -6.5% | 0.205 |
| soccer_favorite | soccer | multiple | favorite | 220 | 0 | 220.00 | -13.31 | -6.1% | -1.1 pp (219) | -0.5 pp | -5.6% (219) | -5.6% | -4.9% | 0.237 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 221 | 0 | 221.00 | -9.49 | -4.3% | -0.3 pp (220) | -0.5 pp | -7.2% (220) | -7.1% | -8.0% | 0.177 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 129 | 0 | 129.00 | +23.39 | +18.1% | -0.3 pp (129) | -0.5 pp | -4.6% (129) | -4.8% | -5.1% | 0.247 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 153 | 0 | 153.00 | -1.15 | -0.8% | -0.6 pp (153) | -0.5 pp | -7.1% (153) | -6.8% | -6.5% | 0.208 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 36 | 0 | 36.00 | -5.47 | -15.2% | -0.7 pp (36) | -0.5 pp | -7.3% (36) | -6.8% | -6.4% | 0.259 |
| ufc_underdog | ufc | ufc | underdog | 80 | 0 | 80.00 | -5.65 | -7.1% | -0.6 pp (80) | -0.5 pp | -7.2% (80) | -6.8% | -6.5% | 0.225 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 705 | 705 | -5.7% | -5.8% | -6.7% | [-6.9%, -4.5%] | not fired |
| control: favorite (live) | 219 | 219 | -5.6% | -5.6% | -4.9% | [-6.7%, -4.6%] | FIRED |
| skill: model vs market (paired Brier) | 2496 | 967 | +0.0126 | - | +0.0073 | [+0.0075, +0.0177] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 666 | 333 | +0.0174 | - | +0.0107 | [+0.0082, +0.0267] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 954 | 318 | +0.0066 | - | +0.0047 | [+0.0017, +0.0115] | NO SKILL |
| skill: tennis (elo-v1.0) | 555 | 278 | +0.0084 | - | +0.0072 | [-0.0024, +0.0193] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 68 | 34 | +0.0502 | - | +0.0480 | [-0.0056, +0.1060] | not established |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 1257 | 1257.00 | -53.68 | -4.3% |
| Taker at bid | 1257 | 1257.00 | -6.89 | -0.5% |
| Maker at bid | 1257 | 1257.00 | +33.24 | +2.6% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.