# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1368.83
- Realized P&L: -28.03
- ROI: -3.8%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.2 pp (valid n=750, invalid n=0)
- CLV ratio of means: -0.4 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, +0.0] pp (events=439)
- Net edge, mean of ratios (levered by cheap contracts): -3.1% (n=750)
- Net edge ratio of means: -4.8%
- Net edge median: -5.3%
- Live CLV: -0.3 pp (valid n=561, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -4.6% (n=561)
- Live net edge ratio of means: -5.3%
- Live net edge median: -6.2%
- Settled: 750
- Open: 3
- Win rate: 40.9%
- Brier: 0.214

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 110 | 0 | 110.00 | -34.21 | -31.1% | +1.3 pp (110) | -0.5 pp | +1.3% (110) | -1.0% | -6.1% | 0.176 |
| soccer_favorite | soccer | multiple | favorite | 95 | 0 | 95.00 | -1.33 | -1.4% | -1.6 pp (95) | -0.5 pp | -6.1% (95) | -6.4% | -3.9% | 0.242 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 94 | 0 | 94.00 | +8.67 | +9.2% | -0.3 pp (94) | -0.5 pp | -6.6% (94) | -6.7% | -8.1% | 0.195 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 105 | 2 | 105.00 | +23.98 | +22.8% | -0.3 pp (105) | -0.5 pp | -4.2% (105) | -4.6% | -5.1% | 0.252 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 109 | 1 | 109.00 | +3.04 | +2.8% | -0.5 pp (109) | -0.5 pp | -6.5% (109) | -6.3% | -6.4% | 0.215 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 17 | 0 | 17.00 | -5.48 | -32.2% | -1.0 pp (17) | -0.5 pp | -8.1% (17) | -7.4% | -6.5% | 0.230 |
| ufc_underdog | ufc | ufc | underdog | 31 | 0 | 31.00 | -6.22 | -20.1% | -0.4 pp (31) | -0.5 pp | -6.7% (31) | -6.0% | -6.5% | 0.208 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 344 | 344 | -4.1% | -4.6% | -6.5% | [-6.4%, -1.7%] | not fired |
| control: favorite (live) | 95 | 95 | -6.1% | -6.4% | -3.9% | [-8.3%, -3.9%] | FIRED |
| skill: model vs market (paired Brier) | 1377 | 505 | +0.0118 | - | +0.0088 | [+0.0042, +0.0193] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 258 | 129 | +0.0190 | - | +0.0155 | [+0.0010, +0.0370] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 366 | 122 | +0.0055 | - | +0.0054 | [-0.0019, +0.0130] | not established |
| skill: tennis (elo-v1.0) | 480 | 240 | +0.0067 | - | +0.0081 | [-0.0048, +0.0182] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 20 | 10 | +0.0934 | - | +0.1112 | [-0.0078, +0.1946] | not established |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 727 | 727.00 | -27.70 | -3.8% |
| Taker at bid | 727 | 727.00 | -2.91 | -0.4% |
| Maker at bid | 727 | 727.00 | +19.76 | +2.7% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.