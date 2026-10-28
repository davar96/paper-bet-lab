# Paper Bet Lab

- Paper capital: 1400.00
- Paper bankroll: 1333.92
- Realized P&L: -11.79
- ROI: -3.5%
- CLV: +0.1 pp (n=339)
- Net edge: +0.9% (n=339)
- Live CLV: +1.7 pp (n=236)
- Live net edge: +5.3% (n=236)
- Settled: 339
- Open: 52
- Win rate: 42.7%
- Brier: 0.219

## Sleeves

| Sleeve | Sport | League | Rule | Settled | Open | Staked | P&L | ROI | CLV (n) | Net edge (n) | Brier |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nba_favorite (retired) | nba | nba | favorite | 35 | 0 | 35.00 | -1.91 | -5.5% | -4.5 pp (35) | -10.6% (35) | 0.202 |
| nba_model | nba | nba | model | 33 | 7 | 33.00 | -2.21 | -6.7% | +7.9 pp (33) | +13.9% (33) | 0.223 |
| nba_underdog | nba | nba | underdog | 35 | 5 | 35.00 | -3.49 | -10.0% | +3.1 pp (35) | -1.9% (35) | 0.202 |
| soccer_favorite | soccer | multiple | favorite | 30 | 8 | 30.00 | -7.21 | -24.0% | -7.2 pp (30) | -14.0% (30) | 0.266 |
| soccer_model | soccer | multiple | model | 25 | 4 | 25.00 | -0.44 | -1.8% | +1.1 pp (25) | +8.6% (25) | 0.170 |
| soccer_underdog | soccer | multiple | underdog | 29 | 9 | 29.00 | +6.60 | +22.8% | +6.1 pp (29) | +29.8% (29) | 0.209 |
| soccer_v2_model (retired) | soccer | multiple | model | 9 | 6 | 9.00 | -9.49 | -105.4% | -5.7 pp (9) | -26.2% (9) | 0.099 |
| tennis_elo | tennis | multiple | model | 34 | 6 | 34.00 | +12.40 | +36.5% | +0.3 pp (34) | -1.5% (34) | 0.259 |
| tennis_favorite (retired) | tennis | multiple | favorite | 35 | 0 | 35.00 | -3.55 | -10.2% | -3.2 pp (35) | -6.0% (35) | 0.235 |
| tennis_underdog | tennis | multiple | underdog | 34 | 6 | 34.00 | +1.25 | +3.7% | +1.4 pp (34) | +10.8% (34) | 0.211 |
| tennis_v2_model (retired) | tennis | multiple | model | 14 | 1 | 14.00 | -4.01 | -28.6% | -1.9 pp (14) | -6.7% (14) | 0.271 |
| ufc_favorite (retired) | ufc | ufc | favorite | 10 | 0 | 10.00 | +4.78 | +47.8% | -1.1 pp (10) | -4.7% (10) | 0.217 |
| ufc_model | ufc | ufc | model | 6 | 0 | 6.00 | +0.37 | +6.2% | -1.2 pp (6) | -7.9% (6) | 0.199 |
| ufc_underdog | ufc | ufc | underdog | 10 | 0 | 10.00 | -4.88 | -48.8% | -0.3 pp (10) | -6.2% (10) | 0.217 |

## Decision gates (event-clustered net edge)

| Gate | Events | Mean net edge | CI95 | Status |
|---|---:|---:|---|---|
| primary: model + underdog (live) | 145 | +11.4% | [-3.2%, +26.0%] | not fired |
| control: favorite (live) | 30 | -14.0% | [-29.7%, +1.6%] | not fired |

Event-clustered: model and underdog sleeves often bet the same event, so bet-level errors understate the variance.

Paper trading only. No real money is placed.