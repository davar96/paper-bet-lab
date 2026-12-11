# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1324.56
- Realized P&L: -51.32
- ROI: -4.2%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: -0.3 pp (valid n=1215, invalid n=0)
- CLV ratio of means: -0.8 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.7, -0.2] pp (events=766)
- Net edge, mean of ratios (levered by cheap contracts): -4.5% (n=1215)
- Net edge ratio of means: -5.4%
- Net edge median: -6.2%
- Live CLV: -0.4 pp (valid n=1026, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -5.6% (n=1026)
- Live net edge ratio of means: -5.8%
- Live net edge median: -6.4%
- Settled: 1217
- Open: 23
- Win rate: 38.8%
- Brier: 0.214

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 243 | 5 | 243.00 | -25.16 | -10.4% | +0.4 pp (243) | -0.5 pp | -3.0% (243) | -3.8% | -6.5% | 0.205 |
| soccer_favorite | soccer | multiple | favorite | 204 | 4 | 204.00 | -11.96 | -5.9% | -1.2 pp (203) | -0.5 pp | -5.7% (203) | -5.7% | -4.9% | 0.237 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 205 | 4 | 205.00 | -2.96 | -1.4% | -0.4 pp (204) | -0.5 pp | -7.3% (204) | -7.1% | -8.1% | 0.179 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 127 | 0 | 127.00 | +25.50 | +20.1% | -0.3 pp (127) | -0.5 pp | -4.6% (127) | -4.7% | -5.1% | 0.248 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 150 | 0 | 150.00 | -1.68 | -1.1% | -0.6 pp (150) | -0.5 pp | -7.0% (150) | -6.8% | -6.4% | 0.208 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 31 | 5 | 31.00 | -8.43 | -27.2% | -0.8 pp (31) | -0.5 pp | -7.4% (31) | -6.9% | -6.5% | 0.260 |
| ufc_underdog | ufc | ufc | underdog | 68 | 5 | 68.00 | -10.15 | -14.9% | -0.7 pp (68) | -0.5 pp | -7.2% (68) | -6.8% | -6.5% | 0.220 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 665 | 665 | -5.7% | -5.7% | -6.7% | [-7.0%, -4.4%] | not fired |
| control: favorite (live) | 203 | 203 | -5.7% | -5.7% | -4.9% | [-6.8%, -4.6%] | FIRED |
| skill: model vs market (paired Brier) | 2355 | 914 | +0.0135 | - | +0.0074 | [+0.0082, +0.0187] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 644 | 322 | +0.0186 | - | +0.0126 | [+0.0091, +0.0281] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 849 | 283 | +0.0065 | - | +0.0049 | [+0.0014, +0.0117] | NO SKILL |
| skill: tennis (elo-v1.0) | 551 | 276 | +0.0076 | - | +0.0070 | [-0.0033, +0.0185] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 58 | 29 | +0.0724 | - | +0.0855 | [+0.0147, +0.1300] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 1194 | 1194.00 | -50.99 | -4.3% |
| Taker at bid | 1194 | 1194.00 | -6.34 | -0.5% |
| Maker at bid | 1194 | 1194.00 | +31.73 | +2.7% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.