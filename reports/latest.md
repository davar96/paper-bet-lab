# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1373.76
- Realized P&L: -25.20
- ROI: -3.4%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.2 pp (valid n=737, invalid n=0)
- CLV ratio of means: -0.4 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, +0.0] pp (events=429)
- Net edge, mean of ratios (levered by cheap contracts): -3.1% (n=737)
- Net edge ratio of means: -4.7%
- Net edge median: -5.3%
- Live CLV: -0.3 pp (valid n=548, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -4.5% (n=548)
- Live net edge ratio of means: -5.3%
- Live net edge median: -6.2%
- Settled: 737
- Open: 1
- Win rate: 40.9%
- Brier: 0.215

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 105 | 0 | 105.00 | -28.94 | -27.6% | +1.4 pp (105) | -0.5 pp | +1.8% (105) | -0.7% | -5.9% | 0.179 |
| soccer_favorite | soccer | multiple | favorite | 95 | 0 | 95.00 | -1.33 | -1.4% | -1.6 pp (95) | -0.5 pp | -6.1% (95) | -6.4% | -3.9% | 0.242 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 94 | 0 | 94.00 | +8.67 | +9.2% | -0.3 pp (94) | -0.5 pp | -6.6% (94) | -6.7% | -8.1% | 0.195 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 101 | 1 | 101.00 | +22.04 | +21.8% | -0.3 pp (101) | -0.5 pp | -4.2% (101) | -4.6% | -5.1% | 0.256 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 105 | 0 | 105.00 | +2.54 | +2.4% | -0.5 pp (105) | -0.5 pp | -6.6% (105) | -6.4% | -6.4% | 0.215 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 17 | 0 | 17.00 | -5.48 | -32.2% | -1.0 pp (17) | -0.5 pp | -8.1% (17) | -7.4% | -6.5% | 0.230 |
| ufc_underdog | ufc | ufc | underdog | 31 | 0 | 31.00 | -6.22 | -20.1% | -0.4 pp (31) | -0.5 pp | -6.7% (31) | -6.0% | -6.5% | 0.208 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 335 | 335 | -4.0% | -4.5% | -6.5% | [-6.4%, -1.6%] | not fired |
| control: favorite (live) | 95 | 95 | -6.1% | -6.4% | -3.9% | [-8.3%, -3.9%] | FIRED |
| skill: model vs market (paired Brier) | 1351 | 492 | +0.0119 | - | +0.0085 | [+0.0042, +0.0196] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 246 | 123 | +0.0183 | - | +0.0119 | [-0.0004, +0.0371] | not established |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 366 | 122 | +0.0055 | - | +0.0054 | [-0.0019, +0.0130] | not established |
| skill: tennis (elo-v1.0) | 466 | 233 | +0.0074 | - | +0.0088 | [-0.0044, +0.0191] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 20 | 10 | +0.0934 | - | +0.1112 | [-0.0078, +0.1946] | not established |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 714 | 714.00 | -24.87 | -3.5% |
| Taker at bid | 714 | 714.00 | -0.42 | -0.1% |
| Maker at bid | 714 | 714.00 | +21.82 | +3.1% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.