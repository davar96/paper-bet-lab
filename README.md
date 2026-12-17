# Paper Bet Lab

An unattended, paper-only sports trading experiment.

The lab watches Kalshi match-winner markets, compares frozen public-data
models against market prices, records hypothetical €1 bets, captures closing
prices, settles from Kalshi results, and publishes CLV/ROI reports.

**No real money. No betting account. No deposits.** The entire bankroll is
simulated.

## Status and results

**Closed 2026-12-17. Paper-only research project; no durable edge found.**
Automation is unloaded and the lab is no longer running. The full decision
record is in [`PREREGISTRATION.md`](PREREGISTRATION.md).

### What was run

| track | scope | outcome |
|---|---|---|
| Kalshi prediction-market lab | 4 sports (tennis, NBA, soccer, UFC), 1,300 settled paper bets, 2026-10-21 to 2026-12-16 | **No edge. Frozen.** CLV -0.3 pp (CI95 [-0.6, -0.2]); net edge -5.4%; ROI -3.5%; P&L -€45.81 on €1,400. Underdog primary gate **FAILED** (-5.7%); favorite control -5.6%; model skill **NO SKILL**. |
| Predictive models (football, tennis) | 7 routes, ~60k matches each, walk-forward | **All falsified.** The closing price already contains the information; the book charges 2.2-4.1% per side. |
| Value betting (Unibet vs Pinnacle) | 62,870-match historical replay; 1,209 live candidate closes | **Closed undecided.** Historical replay ~zero with negative CLV in every book. Live candidate CLV +0.667% (CI95 [+0.174%, +1.159%]), straddling the +1% bar; value-selected +6.90% on n=30. |

### Conclusion

Every route tested ran into the same wall: the closing price is the best
available probability estimate, and the fee plus spread (or the bookmaker's
margin) is the toll. On Kalshi, both favorites and underdogs lost the same
~5.6% — the picks were not the problem. The one promising live signal (value
betting) rests on a 30-bet sample against a negative historical prior and is
not actionable for a retail participant without time, capital, and accounts
that soft books close once they win.

### How it is left

- `data/PAUSE_BETTING` is set; the Kalshi scan is stopped.
- The launchd agents (`com.paperbetlab.cycle`, `.model`, `.dashboard`, `.alert`)
  are unloaded and their plists removed.
- The repository is kept as a finished negative-result study: the ledger, the
  pre-registration and every amendment, the value-bet dataset, tests, and the
  final report in `reports/latest.md`. No further bets or API spend.
- To re-open, see `scripts/install_launchd_automation.sh` and remove
  `data/PAUSE_BETTING`. A fresh attempt should start with a fresh
  pre-registration and holdout, expecting the closing price to be the
  benchmark.

## Sports and models

| Sport / league | Model | Historical data | Live home/away |
|---|---|---|---|
| Tennis ATP/WTA | `elo-v1.0` | Sackmann + tennis-data.co.uk | n/a |
| NBA | `nba-elo-v1.0` | `nba_api` | ESPN schedule |
| Soccer EPL, La Liga, Bundesliga, Serie A, Ligue 1 | `soccer-elo-v1.0` | football-data.co.uk | ESPN schedule |
| Soccer UCL | `soccer-elo-v1.0` | openfootball Champions League | ESPN schedule |
| UFC/MMA | `ufc-elo-v1.0` | UFCStats / Greco1899 | n/a |
| MLS | baseline only | — | ESPN schedule |
| WNBA, NFL, MLB, NHL, NCAAF/CBB, boxing, cricket | not enabled yet | — | — |

The soccer model is a three-way Elo calibration: home win, draw, away win.
NBA and UFC use two-way Elo calibration. Tennis uses the existing overall Elo
model.

### Model expectations

These are deliberately simple v1 models. Preliminary frozen test windows:

- Tennis: Brier 0.2168, accuracy 0.644; 2026 model Brier 0.2156 vs
  Pinnacle-implied 0.2001.
- NBA: Brier 0.2119, accuracy 0.663.
- Soccer: log loss 0.95–1.00 across leagues, accuracy 0.51–0.55.
- UFC: Brier 0.2451, accuracy 0.557.

They will probably trail sharp closing prices. The experiment measures that
honestly; it does not create an edge.

### Sport-breadth guardrail (2026-10-30)

The decision metric is not log loss but the conditional coefficient in
`outcome ~ logit(sharp close) + logit(model)`, with a clustered CI, compared
against the margin the book actually charges.

- **Football, all 17 divisions** (`football-model --by-division`): 57,166
  out-of-sample matches. No division has a positive coefficient whose CI
  excludes zero. Pooled −0.036 [−0.070, −0.002]. Belgium +0.038 [−0.121, +0.197].
- **Tennis, 2013–2025** (`tennis-eval`): 52,863 matches with a Pinnacle close.
  Model log loss 0.6471 vs close 0.5792. Pooled coefficient +0.016
  [−0.025, +0.058]. The WTA split (+0.105) is post-hoc, inverts sign after 2021,
  and is not promotable.

Per-selection margins measured from live Unibet captures: football 1X2 3.88%
overall, 2.42% England, 2.20% Germany, 1.11% Belgium; tennis 3.95% overall,
2.60% ATP/WTA, 3.23% Challenger, 4.10% ITF. Margin is flat across price bands and
*lowest* in the sharpest competitions, so there is no cheap soft league to move
to. See `PREREGISTRATION.md` for the full table and the kill rules.


## Capital model

Each sport+rule sleeve starts with **€100 of virtual capital**.

**Live sleeves:**

- `tennis_elo` (model), `tennis_underdog`
- `nba_underdog`
- `soccer_favorite` (control), `soccer_underdog`
- `ufc_model`, `ufc_underdog`

**Retired (frozen, history kept):** `nba_model`, `soccer_model`,
`nba_favorite`, `tennis_favorite`, `ufc_favorite`, `soccer_v2_model`,
`tennis_v2_model`.

`model` bets require a model edge and positive EV after fees. `favorite` and
`underdog` are market controls at the ask. Soccer favorite/underdog use the two
teams, not the draw; the model sleeve may pick a draw.

Retirement is decided by pre-registered gates, never by P&L. See
`PREREGISTRATION.md`. The 2026-10-29 amendment withdraws the earlier
CLV-based verdicts: closing prices were being captured in-play, so those
measurements were invalid. On repaired closes the favourite-longshot control
fires cleanly, the pooled model shows no skill, and the underdog rule recovers
part of the favourite bias but not enough to cover the fee.
Model *predictions* keep being logged for every sport so the skill gate keeps
gaining power even where the betting is retired.

The current 8 tennis bets were migrated into `tennis_elo` and
`tennis_favorite`; no ledger reset was performed.

## Quick start

```bash
cd ~/Dev/paper-bet-lab
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e '.[dev]'
paperlab build-models
paperlab scan --dry-run
paperlab scan
paperlab report
```

Refresh model states with frozen calibration:

```bash
paperlab refresh-models
```

Download settled Kalshi history and candlesticks for backtesting:

```bash
paperlab history --series KXNBAGAME --limit 25
paperlab history --series KXUFCFIGHT --limit 25
```

Backfill closing prices for events whose live close window was missed:

```bash
paperlab backfill-closing --days 10
```

Audit closing captures and validate the CLV framework:

```bash
paperlab audit-closes          # flag closes captured within 30 min of the start
paperlab audit-closes --fix    # clear and re-fetch them from Kalshi candles
paperlab validate-clv          # entry vs closing calibration, valid closes only
paperlab coverage              # per-sport prediction coverage and last gaps
```

`validate-clv` excludes `clv_valid != 1` rows and reports how many it excluded.
A close without a two-sided quote is never stored, and the last-trade fallback
is removed.

Capture closing prices and settle later:

```bash
paperlab close
paperlab settle
paperlab report
```

## Configuration

Edit `config.yaml`:

- `bankroll.stake`: flat stake, default €1.
- `sleeves.starting`: virtual starting capital per sleeve, default €100.
- `sleeves.rules`: default enabled rules, currently `underdog` (per-sport
  overrides in `sports.<sport>.rules` re-enable `model` for tennis and UFC and
  `favorite` for soccer's control).
- `sleeves.stop_below`: stop a sleeve below this balance, default €50.
- `strategy.min_edge`: minimum model edge over the fair market probability.
- `strategy.min_ev`: minimum expected value after Kalshi fees.
- `strategy.max_bets_per_day`: per-sleeve daily cap.
- `strategy.max_open_exposure_pct`: per-sleeve exposure cap.
- `event_time.durations_hours`: per-sport event length used to resolve the real
  start. Bias these high — a start estimated too early is safe, too late is not.
- `event_time.closing_horizons_minutes`: where closing prices are captured
  (default 24h, 6h, 1h45m). `primary_horizon_minutes` selects the CLV point.
- `execution.mode`: `taker` (default) or `maker`. In `maker` mode the entry
  rests at the bid and pays the maker fee; that fill is always assumed and never
  observed, so treat it as a hypothesis arm.
- `execution.maker_fee_rate`: maker fee used by the execution counterfactual.
  Confirm against Kalshi's live schedule for these series.
- `sports`: enabled sports, Kalshi series, ESPN paths, and optional per-sport
  liquidity overrides.

Secrets live in `.env` at the repository root (gitignored). `paperlab` loads it
at startup, so the CLI and the launchd agents read the same file:

```bash
cp .env.example .env
# then edit .env
THE_ODDS_API_KEY=...
```

A variable already exported in the shell wins over the file.

Global market filters: two-sided quotes, spread ≤ 5¢, price 0.10–0.90. NBA
uses a 10¢ spread cap; every market still needs volume and open interest per
the configured thresholds. Low-volume markets are flagged `low_liquidity`.

## Model details

### Tennis `elo-v1.0`

- Overall Elo, K=32, initial rating 1500.
- Sackmann ATP/WTA archive 2010–2025 plus tennis-data.co.uk 2026 results.
- Retirements, walkovers, and non-hard/clay/grass surfaces excluded.
- Logistic calibration on Elo difference, trained 2015–2023 and tested
  2024–2026.
- Calibration frozen; Elo state refreshed daily.

### NBA `nba-elo-v1.0`

- Elo with a +100 home advantage, K=20, 25% season regression.
- `nba_api` regular-season games from 2015–16 to the current season.
- Margin-of-victory multiplier capped at 1.6.
- Logistic calibration on home-perspective Elo difference.
- Home/away resolved from ESPN schedules; unmatched games skip the model.

### Soccer `soccer-elo-v1.0`

- Per-league Elo with +65 home advantage, K=20, 20% season regression.
- Three-way multinomial calibration on home-perspective Elo difference.
- Data: football-data.co.uk for the top five leagues; openfootball for UCL.
- Home/away resolved from ESPN schedules; unmatched games skip the model.
- MLS is enabled for favorite/underdog controls but has no model yet.

### V2 research models

- **Soccer v2 `soccer-dc-v2.0`** — Poisson attack/defense with time decay,
  home advantage, rest, and xG blend where available. Backtested against
  closing 1X2 odds; it did not beat the market and is not validated.
- **Tennis v2 `tennis-v2.0`** — logistic model with surface Elo, rank, recent
  form, rest, serve/return stats, age, and height. It improved on v1's Brier
  score but did not beat the closing market and is not validated.

V2 sleeves are paper-only research; they may be retired after 100 valid CLV
observations if negative.

### UFC `ufc-elo-v1.0`

- Fighter Elo, K=32, no home advantage.
- UFCStats historical results; logistic calibration on Elo difference.
- Fighters with fewer than 3 rated fights are skipped.

## Strategy

For each upcoming event:

1. Resolve home/away when the sport requires it.
2. Build fair probabilities from Kalshi mids; three-way markets are normalized.
3. For the model sleeve, require `model − fair ≥ 5%` and positive EV after the
   taker fee.
4. If the model sleeve qualifies, place a €1 paper bet at the ask.
5. Favorite and underdog sleeves place one control bet at the ask.
6. Capture the closing mid at T−24h, T−6h and T−1h45m before the event.
   T−6h is the primary CLV measurement: it is insensitive to a ±30 min error
   in the start-time estimate.
7. Settle from Kalshi's market result.

No parlays, no live betting, no chasing.

### Event start times

Kalshi's `occurrence_datetime` is a **post-event** timestamp, not kickoff, and
for an open market `close_time` is a settlement deadline days away. The lab
therefore resolves the real start as `min(occurrence, close_time)` minus a
per-sport duration (tennis 2.5h, NBA 2.75h, soccer 2.4h, UFC 0.8h), overridden
by the ESPN schedule for NBA and soccer. The duration is deliberately generous:
estimating the start too early is safe, estimating it too late risks treating an
in-play price as a closing line.

A closing price is stored only if it has a two-sided quote. Every close carries
`clv_valid` (1 = captured before the resolved start, 0 = in-play, NULL =
legacy) and only `clv_valid = 1` rows enter CLV and net-edge statistics.

## Football edge research

The Kalshi lab measures *whether* prices drift. The football harness asks the
other question: with 20 seasons of real bookmaker prices, is there a selection
rule that beats the price you can actually get?

```bash
paperlab football-backtest          # run the control and candidate suite
paperlab football-backtest --fetch  # refresh football-data.co.uk first
paperlab football-backtest --json   # machine-readable
```

Data is football-data.co.uk, cached under `data/raw/football/`. The canonical
unit is a **quote**: one book's 1X2 prices for one match at one phase (`pre` or
`close`), kept long so line shopping, book comparison and later live snapshots
share one code path. De-vigging offers `proportional`, `power` (default) and
`shin`.

Two benchmarks are printed for every strategy, and the difference between them
is the whole point:

- `expROI` — the ROI implied by **Pinnacle's** de-vigged closing line. This says
  whether the bet was good.
- `expROI@own` — the same against **the entry book's own** de-vigged close. This
  says whether the price you took was better than what that book was still
  offering later.

When `expROI` is positive and `expROI@own` is not, the "edge" is a snapshot
mismatch between two books, not a price you could have taken. The first run
found exactly that: the only positive candidate (Interwetten, +6.6% against
Pinnacle's close) fell to −0.4% against Interwetten's own close, while the two
books disagreed at the close by 5.3% on average — more than the apparent edge.

Baselines on 18,888 matches, 2015-16 to 2025-26:

| rule (bet every match) | ROI |
|---|---:|
| favourite at Pinnacle's pre price | −1.35% |
| favourite at the best pre price across books | −0.13% |
| longshot at Pinnacle's pre price | −6.27% |
| longshot at the best pre price across books | −3.40% |

Line shopping recovers almost the whole margin, and the longshot bias is
visible in raw ROI. Neither alone produces a positive edge.

### Walk-forward model

`paperlab football-model` fits a Poisson attack/defence model (xG-blended,
time-decayed, Dixon-Coles corrected) on every match before each season and
predicts only that season, so no observation is used to forecast itself.

Result on 17,081 out-of-sample matches: **model log loss 0.9968 vs Pinnacle
close 0.9608; Brier 0.5947 vs 0.5703; hit rate 51.5% vs 54.3%.** Model-driven
selections lose after the margin — `value@ps 2%` is −6.8% ROI (95% CI
[−9.8, −3.8]) and `expROI` tracks realised ROI, confirming the probabilities
are genuinely worse than the market rather than a snapshot artifact.

### Handicaps and totals

`paperlab football-markets` prices Over/Under 2.5 and Asian handicaps from the
same walk-forward scoreline matrix, where the book's margin is thinner
(Pinnacle 2.1% on handicaps vs 5.4% on 1X2).

The corpus is 17 divisions (the top five plus the Championship, League One,
Scottish Premiership, 2.Bundesliga, Serie B, Segunda, Ligue 2, Eredivisie,
Belgium, Portugal, Turkey and Greece) and the model is fitted per league, so a
Championship attack is never compared against a Premier League defence.

| market | information given the close | calibrated blend ROI | 95% CI | n |
|---|---|---:|---|---:|
| totals 2.5 | model coefficient **−0.031** | −3.90% | [−7.5, −0.4] | 2,578 |
| Asian handicap | model coefficient **−0.014** | −2.10% | [−5.1, +0.9] | 3,258 |

**No information in either market.** The model is worse than the price on
totals and handicaps, exactly as it was on 1X2.

An earlier run on five leagues and half-ball lines only reported +4.44% for
handicaps. That result did not survive expansion, and it should not have been
believed at the time: it compared a raw win probability (pushes counted as
losses) against a price-implied probability that is conditional on no push, and
its fitted model coefficient changed sign between specifications. Across the
specification grid the ROI ranges from −6.7% to +1.5% and the model coefficient
from −0.12 to +0.09 — noise. The corrected comparison uses the conditional win
probability and includes quarter lines with split-stake settlement.

The lesson is the guard that caught it: a model is only informative if its
weight stays positive *after* controlling for the price, and that test must be
run on the full sample with the outcome defined the way the price is quoted.

The blend refits its market/model weights on prior seasons only, so no season's
outcome is used to predict itself.

### Lineups and players

`paperlab football-lineups` tests whether *who is on the pitch* adds anything,
using free FotMob data and a minutes-weighted player attack/defence Poisson
model.

Data comes from FotMob's public JSON API: one request per league-season for the
fixture list, one per match for the lineup (starters, subs, unavailable
players). Five leagues × four seasons are cached locally — 6,933 matches and
about 200,000 player-match rows.

The lineups are **pre-match**, not hindsight: for each match a player's expected
minutes are their mean minutes across the team's previous five matches, and
anyone listed as unavailable is zeroed. Using the actual XI and substitution
minutes would leak information only known at kick-off.

Holdout is the 2022/23 season, trained on the three seasons before it:

| league | n | player log loss | team log loss | market log loss |
|---|---:|---:|---:|---:|
| EPL | 380 | 1.0470 | 1.0340 | 0.9622 |
| La Liga | 380 | 1.0454 | 0.9941 | 0.9759 |
| Bundesliga | 306 | 1.0441 | 0.9867 | 0.9963 |
| Serie A | 380 | 1.0591 | 1.0156 | 0.9753 |
| Ligue 1 | 380 | 1.0607 | 1.0537 | 0.9692 |
| **pooled** | **1,826** | **1.0515** | **1.0180** | **0.9749** |

The player model is **worse than the team model in every league**, and the
conditional coefficient swings between −3.4 and +2.3 across leagues — noise, not
signal. The pre-registered gate (the player model must beat the team model on the
same holdout) fails, so the direction stops here.

The honest reading: with three seasons of training data, player effects are too
collinear and too noisy to estimate better than a team rating. Beating the market
would require both a better player model *and* Unibet pricing the lineup worse
than Pinnacle, and there is no evidence of either.

### Tennis

`paperlab tennis-eval` joins Sackmann match data (2010–2026, serve/return
statistics) to tennis-data.co.uk closing odds (Pinnacle `PSW/PSL`, Bet365
`B365W/B365L`, 2004–2026; 2004–2012 are `.xls` and are skipped without `xlrd`).
The join is by player pair and nearest date within 16 days, because Sackmann
`tourney_date` is the event start rather than the match date.

Features are fixed and causal: opponent-adjusted hold % and break % per surface
with a 180-day half-life, rest days, matches in the last 7 and 14 days, a
surface-transition flag, and best-of-five. Seasons are refitted walk-forward,
ATP and WTA separately.

```bash
paperlab tennis-eval                  # full archive
paperlab tennis-eval --years 2015-2026 --json
```

Result over 52,863 out-of-sample matches with a Pinnacle close: model log loss
0.6471 vs 0.5792, pooled guardrail coefficient +0.016 [−0.025, +0.058]. The
market wins in every season.

Staked at a real soft book (Bet365, fixed flat-stake rule, 47,445 bets) the same
model returns **−11.40% ± 0.70pp**, t = −16.3 — negative in all 15 seasons and
all six tournament levels. Mean claimed edge was +14.76pp against a realised hit
rate of 32.5% where 33.3% was fair: the claimed edge was the model's own
miscalibration, not value.

### Live capture

`paperlab football-capture` polls Unibet Belgium's public Kambi endpoint
(`eu-offering-api.kambicdn.com`, no auth) and optionally Pinnacle via The Odds
API, storing timestamped snapshots in `data/football_live.db`.

```bash
paperlab football-capture            # Unibet + Pinnacle
paperlab football-capture --no-sharp # Unibet only, no API credits
```

The sharp leg needs `THE_ODDS_API_KEY` in the environment; without it the
command records Unibet only and leaves a warning. Snapshots are idempotent per
hour bucket, and `closing_line()` uses the last capture strictly before
kick-off, so a late poll can never be recorded as a closing price.

First snapshot: 232 events, 696 quotes. Re-measured on 2026-10-30 over 587
events, the 1X2 overround is 1.1164 overall (3.88% per selection), but the
big-league slices are much thinner: England 1.0726 (2.42%), Germany 1.0660
(2.20%), Belgium 1.0334 (1.11%). The high pooled figure is driven by esports and
lower divisions. Margin is flat across every price band, so Kambi does not
mislocate it onto longshots.

## Value betting

The predictive models are falsified, so the live track is a price comparison:
bet Unibet only when its price exceeds Pinnacle's de-vigged fair price by more
than the margin that competition charges.

```bash
paperlab valuebet-sports --prefix soccer_belg   # free, discovers keys
paperlab unibet-prices                          # free Kambi snapshot, 0 credits
paperlab valuebet-scan --sport football         # store candidates
paperlab valuebet-close                         # Pinnacle close, 30-70 min out
paperlab valuebet-settle                        # settle from Odds API scores
paperlab valuebet-report                        # edge, CLV, realised yield, credits
paperlab valuebet-clv-candidates                # candidate-level CLV, every stored close
paperlab backtest-value-rule                    # offline falsification, football-data files
```

`unibet-prices` is free: it reads the same unmetered Kambi list view as
`football-capture` and spends no Odds API credits. `backtest-value-rule` is
offline — it replays the rule over the local football-data.co.uk archive with no
network calls — and takes `--json` for machine-readable output.

`edge = p_fair * unibet_price - 1`, with `p_fair` de-vigged from Pinnacle only
(power method). A selection is a candidate when `edge >= margin + 1pp`, where the
margin is the measured per-selection figure for that competition (Belgium 1.11%,
Germany 2.20%, England 2.42%, tennis ATP/WTA 2.60%, ITF 4.10%).

The soft side comes from the Kambi capture and costs nothing; the Odds API is
used only for the sharp reference and costs **credits**, one per market per
region — `h2h` is 1, `h2h,totals` is 2. Unibet BE is not in the API's bookmaker
set, so the two sides are joined on date plus fuzzy team name. Esports and
simulated fixtures are excluded: they carry player handles in the team name and
fuzzy-match real fixtures convincingly, which invents a 70% edge out of nothing.

Candidates are stored in `data/unibet_scan.db` (`value_quotes`,
`value_candidates`, `closes`, `captures`). `valuebet-close` fetches only the
competitions that hold a value bet due to start in the next 30 to 70 minutes,
captures **both** bookmakers' prices, and records the close in its own table.
`valuebet-settle` settles past candidates from `/scores` (won, lost, or push on
an exact totals line) and writes the result to every capture of that selection;
a second run settles nothing. Every metered call is recorded in `captures`.

The CLV columns mean different things and must not be confused:

- **`clv_price`** — `unibet_entry / unibet_close − 1`. Entry at the book we
  bet at, against that same book's closing price. Missing when no Unibet close
  was captured; never substituted with the Pinnacle price. **This is the primary
  gate measure.**
- **`clv_prob`** — in the settled ledger, `p_close − p_entry`, both de-vigged
  from Pinnacle; in the candidate-level measurement, the de-vigged Unibet close
  probability against `1/entry`. **Descriptive only, and not gate evidence in
  either place.** It is not positive by construction: the selection rule's entry
  fair price is Pinnacle's while the close is Unibet's, so no shared term forces
  the sign, and the candidate measurement read **−1.854%** (n=294). Demoted by
  the 2026-11-11 amendment and excluded from the gate entirely by the
  2026-11-22 amendment.
- **`edge_vs_sharp`** — the old `unibet_price / pinnacle_close − 1`. Kept as a
  diagnostic only. It is dominated by Kambi's margin and is **not** CLV: it read
  +12.17% on data whose true fair-probability movement was +0.35pp.

The gate itself is in `PREREGISTRATION.md`, under the 2026-11-11 amendment:
candidate-level `clv_price` — measured on every stored candidate with a close,
not only on settled bets — with an event-clustered 95% CI, at least 80% close
coverage, and a 21-day checkpoint (kill if the CI upper bound is below +1%,
continue if the lower bound is above +1%).

`scripts/local_cycle.sh` runs the three passes. The cycle fires every 15
minutes, so the guards are what keep the free tier alive:

```bash
valuebet-scan  --sport football --min-hours 12                                  # ~180/month
valuebet-close                                                                 # ~105/month
valuebet-settle --min-hours 72                                                  # ~25/month
```

That is roughly **310 of the 500 monthly credits**. Spain, Italy and France are not
scanned: three scans produced 93 candidates and no value bets from them. Do not
run any of these by hand more often than the scheduled cadence.

**Totals are suspended.** Kambi publishes a line per outcome but
`unibet_scan.parse_markets` does not capture it, so totals were being compared
across different lines and produced +30% edges that do not exist. The pass is
commented out in `scripts/local_cycle.sh`; see `PREREGISTRATION.md` for the
re-enable condition.

## Reports and dashboard

`paperlab report` writes:

- `reports/latest.html` — bankroll, per-sleeve table, CLV, ROI, calibration.
- `reports/latest.md` — concise summary.
- `reports/daily/YYYY-MM-DD.md`

Retired sleeves are not shown in the live sleeve table, and their bets are kept
out of the "Open bets" and "Recent settled" tables. Both the sleeves and their
bets are collapsed into an **Archive** section, so the history survives without
being mistaken for activity. The dashboard serves the same template, so `/` and
`/report` both carry it.

`paperlab void-retired` closes any open bet left on a retired sleeve: the stake
is returned and only the entry fee is lost, the same accounting as a stale void.
The cycle runs it every pass, so a retired sleeve can never accumulate open bets
again.
- `reports/weekly/YYYY-Www.md`

The bankroll chart shows a placeholder until the first bet settles. CLV tables show the valid closing-price sample size; missing or invalid closes are not counted as zero.

Dashboard:

```bash
paperlab dashboard
# http://127.0.0.1:8765
```

The dashboard is bound to localhost, auto-refreshes every 60 seconds, and shows
scheduler health, per-sleeve metrics, open bets, and recent settlements.

Useful endpoints:

```bash
curl -s http://127.0.0.1:8765/health | python3 -m json.tool
curl -s http://127.0.0.1:8765/api/summary | python3 -m json.tool
```

For phone access, use Tailscale or another private tunnel. Do not expose the
dashboard to the public internet.

## Local autopilot

**Not running.** The agents below are unloaded and their plists removed as of
2026-12-17; the lab is closed. This section is kept so the setup is
reproducible.

The primary scheduler is **launchd**. GitHub Actions schedules are disabled;
workflows remain available through manual `workflow_dispatch`.

Install the launchd agents:

```bash
cd ~/Dev/paper-bet-lab
./scripts/install_launchd_automation.sh
launchctl list | grep paperbetlab
```

Agents:

- `com.paperbetlab.cycle` — every 15 minutes; close, settle, and scan.
- `com.paperbetlab.model` — daily at 06:07; refresh all models with frozen calibration.
- `com.paperbetlab.dashboard` — every 5 minutes and at load; keep the dashboard alive.
- `com.paperbetlab.alert` — every 15 minutes; notify when the cycle is delayed, stale, or failed. Independent of the cycle, so it still fires when the cycle is stuck.

Both scripts source `scripts/lib_common.sh`. Local work (cycle, model refresh,
closing backfill) always runs **before** any git operation, so a GitHub outage
or a git error cannot halt the lab. Git work is serialized behind
`data/.git.lock` and uses an explicit `git fetch` + `git rebase origin/main`
with retries, rather than `git pull --rebase`, to avoid the concurrent-rebase
failure that stalled the model refresh on 2026-10-29.

The old cron installer remains available as a fallback:
```bash
./scripts/install_local_automation.sh
```

**Important:** macOS clamshell sleep can still stop jobs while the lid is
closed. On AC power, either keep the lid open or disable clamshell sleep:

```bash
sudo pmset -c disablesleep 1
```

`pmset` `sleep 0` alone does not prevent clamshell sleep. The cycle script can
catch up after short gaps, but closing prices and scans that occur during long
sleep periods cannot be recreated live.

Logs:

- `data/logs/cycle.log`
- `data/logs/model.log`
- `data/logs/dashboard.log`
- `data/logs/launchd-*.log`

The Mac must stay awake and online. On AC power it currently has `sleep 0`; on
battery it sleeps, and the dashboard will show a stale cycle until it wakes.

Local cron pushes use a repository-scoped SSH deploy key at
`~/.ssh/paperbetlab_deploy`, and this clone has `core.sshCommand` set to use it.
If the key is ever removed, generate a new key and add it with:

```bash
gh repo deploy-key add ~/.ssh/paperbetlab_deploy.pub \
  --title "paper-bet-lab local cron" --allow-write \
  --repo <your-github-user>/paper-bet-lab
```

## GitHub Actions (manual fallback)

`paper.yml` runs a paper cycle and `model.yml` refreshes all models. Their
schedules are disabled; run them manually from the Actions tab if the local Mac
is unavailable.

## Data sources and licenses

- **Kalshi** public market data: read-only, no API key. Subject to Kalshi's
  terms. This project does not place orders.
- **ESPN** public endpoints: unofficial, subject to ESPN's terms. Used for
  schedules and as a result fallback; Kalshi settlement is authoritative.
- **Sackmann tennis archive** (mirror): CC BY-NC-SA 4.0. Personal,
  non-commercial use only. Attribution required. Raw data is not redistributed
  in this repository.
- **tennis-data.co.uk**: historical results and odds comparison. Personal,
  non-commercial use only.
- **nba_api**: MIT-licensed client for NBA stats.
- **football-data.co.uk**: historical soccer results. Personal,
  non-commercial use only.
- **openfootball Champions League**: public-domain football datasets.
- **UFCStats / Greco1899/scrape_ufc_stats**: historical UFC results. Follow the
  upstream repository's license and terms.
- Raw downloaded data is stored under `data/raw/` and is not committed.

## Disclaimer

This is a research experiment. It is not betting advice, not a promise of
profit, and not connected to any betting account. If you use anything here with
real money, you are responsible for your own decisions and losses.
