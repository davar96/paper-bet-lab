# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1403.61
- Realized P&L: +10.95
- ROI: +1.9%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.1 pp (valid n=591, invalid n=0)
- CLV ratio of means: -0.3 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.8, +0.2] pp (events=319)
- Net edge, mean of ratios (levered by cheap contracts): -2.2% (n=591)
- Net edge ratio of means: -4.4%
- Net edge median: -5.1%
- Live CLV: -0.2 pp (valid n=402, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -3.8% (n=402)
- Live net edge ratio of means: -5.0%
- Live net edge median: -6.1%
- Settled: 591
- Open: 7
- Win rate: 42.5%
- Brier: 0.223

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 68 | 7 | 68.00 | -10.40 | -15.3% | +2.2 pp (68) | -0.5 pp | +6.2% (68) | +1.7% | -5.4% | 0.197 |
| soccer_favorite | soccer | multiple | favorite | 75 | 0 | 75.00 | -2.51 | -3.3% | -2.1 pp (75) | -0.5 pp | -6.8% (75) | -7.0% | -3.9% | 0.253 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 74 | 0 | 74.00 | +21.29 | +28.8% | +0.0 pp (74) | -0.5 pp | -5.4% (74) | -5.4% | -7.7% | 0.215 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 75 | 0 | 75.00 | +25.84 | +34.5% | -0.1 pp (75) | -0.5 pp | -3.8% (75) | -4.3% | -5.3% | 0.271 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 75 | 0 | 75.00 | +7.44 | +9.9% | -0.5 pp (75) | -0.5 pp | -6.5% (75) | -6.3% | -6.4% | 0.216 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 13 | 0 | 13.00 | -4.21 | -32.4% | -1.0 pp (13) | -0.5 pp | -8.2% (13) | -7.4% | -6.7% | 0.226 |
| ufc_underdog | ufc | ufc | underdog | 22 | 0 | 22.00 | -10.03 | -45.6% | -0.6 pp (22) | -0.5 pp | -7.2% (22) | -6.5% | -6.5% | 0.186 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 239 | 239 | -2.6% | -3.6% | -6.5% | [-5.9%, +0.7%] | not fired |
| control: favorite (live) | 75 | 75 | -6.8% | -7.0% | -3.9% | [-9.5%, -4.0%] | FIRED |
| skill: model vs market (paired Brier) | 1027 | 351 | +0.0145 | - | +0.0097 | [+0.0055, +0.0235] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 152 | 76 | +0.0287 | - | +0.0275 | [+0.0050, +0.0525] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 240 | 80 | +0.0070 | - | +0.0055 | [-0.0024, +0.0164] | not established |
| skill: tennis (elo-v1.0) | 370 | 185 | +0.0075 | - | +0.0074 | [-0.0057, +0.0207] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 12 | 6 | +0.1166 | - | +0.1112 | [+0.0043, +0.2289] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 568 | 568.00 | +11.28 | +2.0% |
| Taker at bid | 568 | 568.00 | +32.19 | +5.7% |
| Maker at bid | 568 | 568.00 | +49.78 | +8.8% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.