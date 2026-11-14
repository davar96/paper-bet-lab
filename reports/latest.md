# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1354.42
- Realized P&L: -25.59
- ROI: -3.3%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.2 pp (valid n=786, invalid n=0)
- CLV ratio of means: -0.6 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.8, -0.0] pp (events=466)
- Net edge, mean of ratios (levered by cheap contracts): -3.4% (n=786)
- Net edge ratio of means: -4.9%
- Net edge median: -5.4%
- Live CLV: -0.3 pp (valid n=597, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -4.8% (n=597)
- Live net edge ratio of means: -5.4%
- Live net edge median: -6.3%
- Settled: 786
- Open: 19
- Win rate: 40.9%
- Brier: 0.215

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 122 | 3 | 122.00 | -37.96 | -31.1% | +1.1 pp (122) | -0.5 pp | +0.4% (122) | -1.7% | -6.3% | 0.177 |
| soccer_favorite | soccer | multiple | favorite | 95 | 0 | 95.00 | -1.33 | -1.4% | -1.6 pp (95) | -0.5 pp | -6.1% (95) | -6.4% | -3.9% | 0.242 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 94 | 0 | 94.00 | +8.67 | +9.2% | -0.3 pp (94) | -0.5 pp | -6.6% (94) | -6.7% | -8.1% | 0.195 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 114 | 1 | 114.00 | +24.03 | +21.1% | -0.3 pp (114) | -0.5 pp | -4.5% (114) | -4.7% | -5.1% | 0.256 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 122 | 3 | 122.00 | +9.19 | +7.5% | -0.6 pp (122) | -0.5 pp | -6.8% (122) | -6.6% | -6.4% | 0.220 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 17 | 6 | 17.00 | -5.48 | -32.2% | -1.0 pp (17) | -0.5 pp | -8.1% (17) | -7.4% | -6.5% | 0.230 |
| ufc_underdog | ufc | ufc | underdog | 33 | 6 | 33.00 | -6.24 | -18.9% | -0.5 pp (33) | -0.5 pp | -7.1% (33) | -6.4% | -6.6% | 0.205 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 371 | 371 | -4.4% | -4.9% | -6.5% | [-6.6%, -2.2%] | not fired |
| control: favorite (live) | 95 | 95 | -6.1% | -6.4% | -3.9% | [-8.3%, -3.9%] | FIRED |
| skill: model vs market (paired Brier) | 1445 | 539 | +0.0120 | - | +0.0088 | [+0.0047, +0.0192] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 302 | 151 | +0.0184 | - | +0.0132 | [+0.0028, +0.0340] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 366 | 122 | +0.0055 | - | +0.0054 | [-0.0019, +0.0130] | not established |
| skill: tennis (elo-v1.0) | 504 | 252 | +0.0071 | - | +0.0074 | [-0.0042, +0.0184] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 20 | 10 | +0.0934 | - | +0.1112 | [-0.0078, +0.1946] | not established |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 763 | 763.00 | -25.26 | -3.3% |
| Taker at bid | 763 | 763.00 | +0.99 | +0.1% |
| Maker at bid | 763 | 763.00 | +24.85 | +3.3% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.