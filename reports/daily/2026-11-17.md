# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1357.54
- Realized P&L: -35.12
- ROI: -4.2%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.2 pp (valid n=830, invalid n=0)
- CLV ratio of means: -0.6 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, -0.0] pp (events=499)
- Net edge, mean of ratios (levered by cheap contracts): -3.6% (n=830)
- Net edge ratio of means: -5.0%
- Net edge median: -5.6%
- Live CLV: -0.3 pp (valid n=641, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -5.0% (n=641)
- Live net edge ratio of means: -5.5%
- Live net edge median: -6.3%
- Settled: 830
- Open: 7
- Win rate: 39.9%
- Brier: 0.215

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 137 | 3 | 137.00 | -37.09 | -27.1% | +1.1 pp (137) | -0.5 pp | -0.1% (137) | -1.7% | -6.3% | 0.181 |
| soccer_favorite | soccer | multiple | favorite | 95 | 0 | 95.00 | -1.33 | -1.4% | -1.6 pp (95) | -0.5 pp | -6.1% (95) | -6.4% | -3.9% | 0.242 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 94 | 0 | 94.00 | +8.67 | +9.2% | -0.3 pp (94) | -0.5 pp | -6.6% (94) | -6.7% | -8.1% | 0.195 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 119 | 1 | 119.00 | +20.74 | +17.4% | -0.3 pp (119) | -0.5 pp | -4.7% (119) | -4.9% | -5.2% | 0.253 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 129 | 3 | 129.00 | +3.78 | +2.9% | -0.6 pp (129) | -0.5 pp | -7.0% (129) | -6.8% | -6.4% | 0.214 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 23 | 0 | 23.00 | -7.86 | -34.2% | -0.8 pp (23) | -0.5 pp | -7.7% (23) | -7.2% | -6.5% | 0.257 |
| ufc_underdog | ufc | ufc | underdog | 44 | 0 | 44.00 | -5.55 | -12.6% | -0.6 pp (44) | -0.5 pp | -7.3% (44) | -6.7% | -6.6% | 0.210 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 404 | 404 | -4.6% | -5.0% | -6.6% | [-6.6%, -2.6%] | not fired |
| control: favorite (live) | 95 | 95 | -6.1% | -6.4% | -3.9% | [-8.3%, -3.9%] | FIRED |
| skill: model vs market (paired Brier) | 1519 | 576 | +0.0132 | - | +0.0088 | [+0.0062, +0.0203] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 346 | 173 | +0.0166 | - | +0.0105 | [+0.0026, +0.0305] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 366 | 122 | +0.0055 | - | +0.0054 | [-0.0019, +0.0130] | not established |
| skill: tennis (elo-v1.0) | 518 | 259 | +0.0080 | - | +0.0074 | [-0.0031, +0.0192] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 36 | 18 | +0.0965 | - | +0.1059 | [+0.0223, +0.1706] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 807 | 807.00 | -34.79 | -4.3% |
| Taker at bid | 807 | 807.00 | -6.33 | -0.8% |
| Maker at bid | 807 | 807.00 | +19.03 | +2.4% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.