# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1384.28
- Realized P&L: -4.18
- ROI: -0.9%
- Void fees: +0.11 (void stakes excluded from the ROI denominator)
- CLV: +0.0 pp (valid n=484, invalid n=0)
- CLV ratio of means: +0.0 pp
- CLV median: -0.5 pp
- CLV CI95 (event-clustered): [-0.8, +0.4] pp (events=244)
- Net edge, mean of ratios (levered by cheap contracts): -1.3% (n=484)
- Net edge ratio of means: -4.0%
- Net edge median: -5.1%
- Live CLV: -0.0 pp (valid n=295, invalid n=0)
- Live net edge, mean of ratios (levered by cheap contracts): -2.8% (n=295)
- Live net edge ratio of means: -4.5%
- Live net edge median: -5.9%
- Settled: 485
- Open: 11
- Win rate: 42.1%
- Brier: 0.221

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV valid (n) | CLV median | Net edge, mean of ratios (levered by cheap contracts) (n) | Net edge ratio of means | Net edge median | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.7 pp (35) | -1.5 pp | -8.6% (35) | -9.3% | -4.9% | 0.202 |
| nba_model (retired) | nba | nba | model | 45 | 0 | 44.00 | -7.80 | -17.7% | +3.5 pp (45) | +0.5 pp | +12.0% (45) | +4.1% | -2.9% | 0.235 |
| nba_underdog | nba | nba | underdog | 53 | 2 | 53.00 | -7.10 | -13.4% | +3.3 pp (53) | -0.5 pp | +10.6% (53) | +5.0% | -5.2% | 0.198 |
| soccer_favorite | soccer | multiple | favorite | 55 | 0 | 55.00 | -7.41 | -13.5% | -2.8 pp (55) | -0.5 pp | -7.9% (55) | -8.1% | -4.0% | 0.262 |
| soccer_model (retired) | soccer | multiple | model | 34 | 0 | 32.00 | +1.13 | +3.5% | +1.7 pp (34) | -0.5 pp | +9.0% (34) | +0.2% | -3.2% | 0.171 |
| soccer_underdog | soccer | multiple | underdog | 54 | 0 | 54.00 | +12.32 | +22.8% | +0.5 pp (54) | -0.5 pp | -3.8% (54) | -3.4% | -7.3% | 0.207 |
| soccer_v2_model (retired) | soccer | multiple | model | 15 | 0 | 15.00 | -4.05 | -27.0% | -0.1 pp (15) | -0.5 pp | -7.0% (15) | -5.9% | -7.1% | 0.157 |
| tennis_elo | tennis | multiple | model | 55 | 0 | 55.00 | +20.35 | +37.0% | -0.2 pp (55) | -0.5 pp | -3.7% (55) | -4.5% | -5.6% | 0.261 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -0.7 pp (35) | -0.5 pp | -3.2% (35) | -3.2% | -3.6% | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 55 | 0 | 55.00 | +3.74 | +6.8% | -0.4 pp (55) | -0.5 pp | -6.3% (55) | -6.1% | -6.3% | 0.215 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -0.8 pp (15) | -0.5 pp | -5.9% (15) | -5.5% | -5.0% | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -0.5 pp (10) | -0.5 pp | -3.6% (10) | -3.3% | -3.7% | 0.217 |
| ufc_model | ufc | ufc | model | 9 | 4 | 9.00 | -1.95 | -21.6% | -1.1 pp (8) | -1.0 pp | -8.9% (8) | -7.9% | -7.4% | 0.224 |
| ufc_underdog | ufc | ufc | underdog | 15 | 5 | 15.00 | -7.66 | -51.1% | -0.6 pp (15) | -0.5 pp | -7.6% (15) | -6.5% | -7.3% | 0.185 |

Net edge is CLV / entry price minus the entry fee. The per-bet mean of ratios is levered by cheap contracts; the ratio of means and the median are the honest headline. CLV uses valid closes only (clv_valid = 1); in-play and legacy NULL rows are excluded.

## Decision gates (event-clustered net edge)

| Gate | n | Events | Mean (clustered) | Ratio of means | Median | CI95 | Status |
|---|---:|---:|---:|---:|---:|---|---|
| primary: underdog (live) | 177 | 177 | -0.6% | -1.8% | -6.4% | [-5.0%, +3.8%] | not fired |
| control: favorite (live) | 55 | 55 | -7.9% | -8.1% | -4.0% | [-11.6%, -4.3%] | FIRED |
| skill: model vs market (paired Brier) | 750 | 228 | +0.0135 | - | +0.0074 | [+0.0027, +0.0243] | NO SKILL |
| skill: nba (nba-elo-v1.0) | 102 | 51 | +0.0282 | - | +0.0173 | [+0.0011, +0.0553] | NO SKILL |
| skill: soccer (soccer-dc-v2.0) | 87 | 29 | +0.0283 | - | +0.0294 | [+0.0073, +0.0493] | NO SKILL |
| skill: soccer (soccer-elo-v1.0) | 153 | 51 | +0.0049 | - | +0.0034 | [-0.0071, +0.0169] | not established |
| skill: tennis (elo-v1.0) | 240 | 120 | +0.0056 | - | +0.0063 | [-0.0105, +0.0217] | not established |
| skill: tennis (tennis-v2.0) | 166 | 83 | +0.0046 | - | -0.0076 | [-0.0136, +0.0228] | not established |
| skill: ufc (ufc-elo-v1.0) | 2 | 2 | +0.2258 | - | +0.2258 | [+0.1394, +0.3122] | NO SKILL |

Primary and control are net edge on valid closes, clustered by event; their mean is the mean of per-bet ratios, which cheap contracts lever. The skill gate is the paired Brier score (model vs market) on settled predictions, clustered by event and split by sport and model version, so elo-v1.0 and tennis-v2.0 are never pooled. Positive means the model is worse than the market.

## Execution counterfactual (hypothesis, not a result)

| Leg | n | Staked | P&L | ROI |
|---|---:|---:|---:|---:|
| Taker at ask (actual) | 462 | 462.00 | -3.85 | -0.8% |
| Taker at bid | 462 | 462.00 | +12.16 | +2.6% |
| Maker at bid | 462 | 462.00 | +26.42 | +5.7% |

paper maker fills are unverifiable; the quoted bid may never have traded
Skipped: 20 settled rows with no entry bid, 0 unusable rows.
Reconstructed 408 bids as 2 x mid - ask because the quote was not captured at placement.
Paper trading only. No real money is placed.