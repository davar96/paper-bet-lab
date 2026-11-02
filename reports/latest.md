# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1383.43
- Realized P&L: -6.09
- ROI: -1.1%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.0 pp (valid n=538, invalid n=0)
- CLV ratio of means: -0.1 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, +0.3] pp (events=281)
- Net edge, mean of ratios (levered by cheap contracts): -1.7% (n=538)
- Net edge ratio of means: -4.2%
- Net edge median: -5.1%
- Live CLV: -0.1 pp (valid n=349, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -3.2% (n=349)
- Live net edge ratio of means: -4.7%
- Live net edge median: -6.1%
- Settled: 538
- Open: 10
- Win rate: 41.9%
- Brier: 0.220

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 60 | 5 | 60.00 | -9.49 | -15.8% | +3.0 pp (60) | -0.5 pp | +9.1% (60) | +3.8% | -5.4% | 0.200 |
| soccer_favorite | soccer | multiple | favorite | 65 | 0 | 65.00 | -8.62 | -13.3% | -2.5 pp (65) | -0.5 pp | -7.4% (65) | -7.6% | -4.0% | 0.257 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 64 | 0 | 64.00 | +22.49 | +35.1% | +0.3 pp (64) | -0.5 pp | -4.6% (64) | -4.4% | -7.3% | 0.222 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 62 | 3 | 62.00 | +20.74 | +33.4% | -0.1 pp (62) | -0.5 pp | -3.6% (62) | -4.3% | -5.5% | 0.253 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 63 | 2 | 63.00 | -0.50 | -0.8% | -0.4 pp (63) | -0.5 pp | -6.3% (63) | -6.1% | -6.3% | 0.204 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 13 | 0 | 13.00 | -4.21 | -32.4% | -1.0 pp (13) | -0.5 pp | -8.2% (13) | -7.4% | -6.7% | 0.226 |
| ufc_underdog | ufc | ufc | underdog | 22 | 0 | 22.00 | -10.03 | -45.6% | -0.6 pp (22) | -0.5 pp | -7.2% (22) | -6.5% | -6.5% | 0.186 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 209 | 209 | -1.5% | -2.6% | -6.4% | [-5.2%, +2.3%] | not fired |
| control: favorite (live) | 65 | 65 | -7.4% | -7.6% | -4.0% | [-10.5%, -4.2%] | FIRED |
| skill: model vs market (paired Brier) | 884 | 285 | +0.0153 | - | +0.0087 | [+0.0058, +0.0248] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 122 | 61 | +0.0346 | - | +0.0335 | [+0.0111, +0.0582] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 207 | 69 | +0.0066 | - | +0.0042 | [-0.0032, +0.0164] | not established |
| skill: tennis (elo-v1.0) | 290 | 145 | +0.0057 | - | +0.0007 | [-0.0089, +0.0204] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 12 | 6 | +0.1166 | - | +0.1112 | [+0.0043, +0.2289] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 515 | 515.00 | -5.76 | -1.1% |
| Taker at bid | 515 | 515.00 | +12.18 | +2.4% |
| Maker at bid | 515 | 515.00 | +28.12 | +5.5% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.