# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1384.72
- Realized P&L: -5.90
- ROI: -1.4%
- CLV: -0.6 pp (n=417)
- Net edge: -0.4% (n=417)
- Live CLV: +0.3 pp (n=237)
- Live net edge: +2.1% (n=237)
- Settled: 420
- Open: 9
- Win rate: 42.3%
- Brier: 0.220

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV (n) | Net edge (n) | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.5 pp (35) | -10.6% (35) | 0.202 |
| nba_model (retired) | nba | nba | model | 44 | 1 | 44.00 | -7.76 | -17.6% | -0.1 pp (44) | -0.9% (44) | 0.235 |
| nba_underdog | nba | nba | underdog | 45 | 0 | 45.00 | -7.36 | -16.3% | +4.3 pp (45) | +3.6% (45) | 0.192 |
| soccer_favorite | soccer | multiple | favorite | 45 | 0 | 45.00 | -8.37 | -18.6% | -7.8 pp (45) | -15.1% (45) | 0.265 |
| soccer_model (retired) | soccer | multiple | model | 28 | 6 | 28.00 | -0.38 | -1.4% | +0.8 pp (28) | +7.2% (28) | 0.165 |
| soccer_underdog | soccer | multiple | underdog | 44 | 0 | 44.00 | +5.57 | +12.7% | +4.4 pp (44) | +20.8% (44) | 0.194 |
| soccer_v2_model (retired) | soccer | multiple | model | 14 | 1 | 14.00 | -3.01 | -21.5% | -2.6 pp (13) | -8.5% (13) | 0.158 |
| tennis_elo | tennis | multiple | model | 44 | 1 | 44.00 | +18.39 | +41.8% | +0.0 pp (43) | -3.1% (43) | 0.257 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -3.2 pp (35) | -6.0% (35) | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 45 | 0 | 45.00 | +7.27 | +16.2% | +1.3 pp (44) | +7.7% (44) | 0.226 |
| tennis_v2_model (retired) | tennis | multiple | model | 15 | 0 | 15.00 | -5.07 | -33.8% | -1.7 pp (15) | -6.1% (15) | 0.254 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -1.1 pp (10) | -4.7% (10) | 0.217 |
| ufc_model | ufc | ufc | model | 6 | 0 | 6.00 | +0.37 | +6.2% | -1.2 pp (6) | -7.9% (6) | 0.199 |
| ufc_underdog | ufc | ufc | underdog | 10 | 0 | 10.00 | -4.88 | -48.8% | -0.3 pp (10) | -6.2% (10) | 0.217 |

## Decision gates (event-clustered net edge)

| Gate | n | Mean | CI95 | Status |
|---|---:|---:|---|---|
| primary: underdog (live) | 143 | +9.4% | [-5.5%, +24.4%] | not fired |
| control: favorite (live) | 45 | -15.1% | [-26.8%, -3.4%] | FIRED |
| skill: model vs market (paired Brier) | 574 | +0.0105 | [+0.0039, +0.0172] | NO SKILL |

Primary and control are event-clustered net edge. The skill gate is the paired Brier score (model vs market) on settled predictions; positive means the model is worse than the market.

Paper trading only. No real money is placed.