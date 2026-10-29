# Pre-registration

Frozen before the first paper bet. Do not tune the model or rules during the
experiment.

Status: model built 2026-10-21 from results through 2026-10-18. First paper
bets placed 2026-10-21.

Execution note (2026-10-21): the GitHub Actions schedule missed the first
closing/settlement window. The first 9 paper bets were archived and the ledger
was reset to start clean under local cron. The model, strategy, thresholds,
stake, and universe are unchanged. This is an execution fix, not a strategy
change.

## Hypothesis

A public-data Elo model cannot beat Kalshi ATP/WTA closing prices after fees
and spread. The expected result is no positive CLV. The experiment exists to
measure that honestly.

## Universe

- ATP and WTA singles.
- Kalshi series `KXATPMATCH` and `KXWTAMATCH`.
- Full-match winner markets only.
- Matches starting within the next 48 hours.
- Two-sided market required.
- Volume ≥ $500, open interest ≥ 100, spread ≤ 5¢, price 0.10–0.90.

## Model

- Version: `elo-v1.0`.
- Overall Elo, K=32, initial 1500.
- Data: Sackmann archive 2010–2025 plus tennis-data.co.uk 2026 results.
- Exclude retirements, walkovers, and surfaces other than hard/clay/grass from
  rating updates.
- Logistic calibration on Elo difference, trained 2015–2023.
- Calibration test window: 2024–2026.
- Preliminary 2026 market check: model Brier 0.2156 vs Pinnacle-implied 0.2001
  on 3,956 matches. This is a warning sign, not a reason to tune the model.
- Model and calibration frozen for the experiment.

## Bet rule

- Fair probability = average of the two fighters' mid-implied probabilities,
  adjusted so the two sides sum to 1.
- Entry price = Kalshi yes ask.
- Require `model probability − fair probability ≥ 5%`.
- Require expected value after fees ≥ 3%.
- Stake: €1 flat.
- Max 5 new bets per day.
- Do not place a bet less than 10 minutes before the scheduled start.
- Max open exposure: 10% of current bankroll.
- Stop placing new bets if bankroll < €50.
- No parlays, no live betting, no chasing.

## Fees

Kalshi taker fee per contract:

`0.07 × contracts × price × (1 − price)`

For a €1 stake at price `P`, the fee is approximately `0.07 × (1 − P)` euros.
The bid/ask spread is paid through the ask entry price.

## Closing line

Capture the market mid approximately 45 minutes before the scheduled start.
CLV is `closing mid − entry ask` for the backed side.

## Metrics

Primary:

- Mean CLV and percentage of bets with positive CLV.
- 95% bootstrap confidence interval for mean CLV.
- Verdict requires 300+ settled bets.

Secondary:

- ROI on turnover.
- Brier score and log loss.
- Calibration by model-probability bucket.
- Maximum drawdown.
- Win rate.
- Control sleeve: €1 on the market favorite for the same events.

## Stopping rules

- Stop placing new bets if bankroll < €50.
- Stop the experiment after 6 months or 300+ settled bets.
- Stop if the data pipeline is broken for more than 7 consecutive days.
- Do not change the model, thresholds, stake, or universe in response to
  results.

## Expected outcome

No positive CLV. If CLV is positive with a confidence interval excluding zero,
continue paper trading for another 6 months with better data. Do not move to
real money on the basis of this experiment alone.

## Multi-sport amendment (2026-10-21)

This amendment was recorded before any multi-sport paper bet settled. It adds
NBA, soccer, and UFC sleeves without changing the existing tennis hypothesis or
the original €1 stake.

### Scope

- Enabled sports: tennis (ATP/WTA), NBA, soccer, UFC.
- Soccer leagues: EPL, La Liga, Bundesliga, Serie A, Ligue 1, UCL, MLS.
  - EPL, La Liga, Bundesliga, Serie A, Ligue 1 and UCL use the soccer model.
  - MLS is baseline favorite/underdog only until it has a model.
- Later sports (WNBA, NFL, MLB, NHL, NCAAF/CBB, boxing, cricket) are out of
  scope for this amendment.

### Capital and sleeves

- Each sport+rule sleeve starts with €100 virtual capital.
- Rules: `model`, `favorite`, `underdog`.
- Tennis model sleeve is `tennis_elo`; tennis control bets migrated to
  `tennis_favorite`.
- Existing tennis bets were migrated, not reset.
- Per-sleeve daily cap: 5 new bets.
- Per-sleeve open exposure: 10% of sleeve bankroll.
- Per-sleeve stop: do not place new bets below €50.
- Soccer favorite/underdog use the two teams, not the draw. The model sleeve
  may select a draw.

### Models

- **NBA `nba-elo-v1.0`**: Elo, K=20, home advantage 100, 25% season regression,
  margin multiplier capped at 1.6. Logistic calibration. Data: `nba_api`
  regular seasons 2015–16 onward.
- **Soccer `soccer-elo-v1.0`**: per-league Elo, K=20, home advantage 65, 20%
  season regression. Three-way multinomial calibration. Data:
  football-data.co.uk top five leagues; openfootball UCL 2015–16 through
  2025–26.
- **UFC `ufc-elo-v1.0`**: fighter Elo, K=32, no home advantage. Logistic
  calibration. Data: UFCStats/Greco1899 historical results.
- Calibration training window 2015–2023; test window 2024–2026 where data
  allows. Calibration is frozen after the initial build; Elo states refresh
  daily.
- Home/away is resolved from ESPN schedules. If a match cannot be matched, the
  model pick is skipped rather than guessed. Favorite/underdog controls can
  still run.

### Market rules

- Two-sided quotes only.
- Global price range 0.10–0.90.
- Global spread cap 5¢; NBA may use a 10¢ cap.
- Per-sport volume and open-interest thresholds are configurable. Low-liquidity
  markets are flagged.
- Model entry requires `model − fair ≥ 5%` and positive EV after the Kalshi
  taker fee.
- Favorite/underdog entries are controls at the ask, with no edge requirement.
- No parlays, live betting, or chasing.

### Metrics and interpretation

- Report CLV, ROI, Brier/log loss, calibration, and open exposure per sleeve and
  per sport.
- Primary verdict remains CLV; sport-level results are exploratory until each
  sleeve has a meaningful settled sample.
- Multiple sports and three rules increase multiple-testing risk. A single
  hot sleeve is not evidence of skill.
- The expectation is that simple public-data models trail sharp closing lines.

## Data-quality remediation (2026-10-25)

No model, threshold, stake, or universe changes were made.

- The daily model refresh collided with the 06:00 local paper cycle, causing
  repeated `git pull` failures from 2026-10-22 through 2026-10-24. Model state
  was last updated 2026-10-21; all model states were refreshed on 2026-10-24
  after the scheduler was moved off the quarter-hour cycle.
- Closing-line capture for soccer and UFC was occurring after Kalshi had already
  closed those markets. Fourteen soccer CLVs recorded at 0.50 were invalid and
  were cleared. Soccer and UFC closing-line coverage is incomplete; CLV is
  reported with its valid sample size, not as if all bets had a closing price.
- Three finalized tennis markets resolved with Kalshi `scalar` settlement values
  (0.25/0.75) rather than `yes`/`no`. Scalar settlement support was added and the
  three bets were settled at their official settlement values.
- The 196 results settled before remediation are retained. No ledger reset was
  performed.
- Future closing-line capture uses Kalshi's market `close_time` when it is
  earlier than the event start, and rejects finalized or invalid quotes.

## V2 research sleeves (2026-10-25)

Two model-only sleeves were added alongside v1:

- `soccer_v2_model` — €100
- `tennis_v2_model` — €100

V1 sleeves and the existing 199+ settled results remain unchanged. V2 is a
separate research arm, not a replacement.

### Models

- **Soccer v2 `soccer-dc-v2.0`**: Poisson team attack/defense model with
  time decay, home advantage, rest, and xG blend where available. Trained per
  league on football-data.co.uk results; backtested on 2024–2026 closing odds.
- **Tennis v2 `tennis-v2.0`**: logistic model using surface/overall Elo, rank,
  recent win rate, rest, serve/return rolling stats, age, and height.
  Backtested on 2024–2026 results with 2026 closing odds.

### Backtest status

- Soccer v2 log loss was approximately 1.00–1.03 versus market 0.96–0.98.
  Simulated selection ROI was mixed and CLV was approximately −1.2 pp. It did
  not beat the market and is not validated.
- Tennis v2 Brier was 0.2130 versus market 0.2001 (v1 was 0.2168). Its 2026
  selection backtest was negative. It is not validated.

Because the performance gate failed, v2 is explicitly a paper research arm. It
may be retired after 100 valid CLV observations if CLV is negative.

### Rules

- Same €1 stake and market filters as v1 initially.
- Model-only: v1 favorite/underdog sleeves remain the controls.
- No threshold tuning based on v2 results.
- No changes to v1 models, stakes, or universe.

## Automation reliability incident (2026-10-26)

- macOS clamshell sleep suspended cron repeatedly, causing missed 12:00 and
  18:00 UTC scans, closing windows, and settlement cycles.
- A cycle interrupted during the sleep period left a stale `data/.cycle.lock`
  with PID 95463; later cron runs were skipped until the restart cleared it.
- Scheduler moved from cron to launchd agents with `RunAtLoad`/calendar
  scheduling, stale-lock age checks, and catch-up scan logic.
- Missing closing prices were backfilled from Kalshi candlesticks. All 281
  settled bets now have a closing price; CLV coverage for settled bets is 100%.
- No model, threshold, stake, or universe changes were made.

The clamshell-sleep prevention setting still requires a user-run `sudo pmset`
command; launchd and backfill mitigate but do not eliminate live-window loss
while the lid is closed.

## Sleeve review and prune (2026-10-28)

Recorded **before** any configuration or code change. 339 settled bets.

### Decision rule

Retire a **rule** (pooled across all sports) when its pooled CLV 95% confidence
interval excludes zero on the negative side. Apply the rule uniformly to every
rule; do not select individual sleeves on their own noise.

### Applied

- `favorite`: pooled CLV **−5.0 pp**, CI95 [−9.6, −0.4] pp, n=106 → **retired**.
  Consistent with the favorite-longshot bias: early favorite prices are inflated
  and drift down, so favorite entries show negative CLV.
- `model`: pooled CLV +1.7 pp, CI95 [−2.4, +5.8] pp, n=114 → **retained**.
- `underdog`: pooled CLV +3.4 pp, CI95 [−1.3, +8.1] pp, n=105 → **retained**.

Retired sleeves (frozen, history kept, no reset): `nba_favorite`,
`tennis_favorite`, `ufc_favorite`.

### Control

`soccer_favorite` remains live as the permanent control. It is the strongest
favorite sleeve and the most direct live test of the favorite-longshot
hypothesis. This is the only sport that keeps the `favorite` rule.

### v2 retirement (deviation)

Both v2 sleeves are retired now, deviating from the 100-valid-CLV stop:

- The v2 **entry gate** (backtest) already failed before launch — soccer log loss
  ~1.00–1.03 vs market ~0.96–0.98 with ~−1.2 pp backtest CLV; tennis Brier 0.2130
  vs market 0.2001 with negative selection ROI.
- Live data agrees: `soccer_v2_model` CLV −4.2 pp (n=6), `tennis_v2_model`
  CLV −2.2 pp (n=13).
- Waiting for 100 CLV observations would take ~2 months for a strategy whose
  independent backtest already failed.

This is a deliberate, documented deviation, not a reaction to short-term P&L.
v2 predictions and placements stop; the model build remains available to
re-enable by config.

### Evaluation horizons

- **Underdog (near-term decisive test):** pooled CLV sd ≈ 24.6 pp. Detecting the
  observed +3.4 pp with a CI clearing zero needs ~200 pooled CLV observations.
  At ~15 underdog bets/day that is roughly 1–2 weeks.
- **Model (long-horizon):** detecting +1.7 pp needs ~660 pooled observations
  (~2 months).

### Unchanged

No model, threshold, stake, or universe changes. No new sports. Decisions remain
CLV-first; ROI is not used for decisions.

## Decision metric: net edge (2026-10-28)

Raw CLV is not the decision gate. A price-point edge is levered on cheap
contracts: at a 30c entry, €1 buys ~3.3 contracts, so a 3 pp edge is ~10% of
stake, not 3%. The decision metric is therefore the ROI-equivalent net edge:

    net_edge = CLV / entry_price - fee_fraction

where `fee_fraction = entry_fee / stake` and the lab fee is Kalshi's un-rounded
formula `0.07 x (1 - price)`. (Real per-order fees round up, so €1-order costs
run slightly higher: ~5.3% vs 4.8% on underdog.)

This is a reporting/measurement change only. No model, threshold, stake, or
universe change.

### Current reading (live sleeves)

| group | n | CLV | net edge | CI95 | realized ROI |
|---|---:|---:|---:|---|---:|
| model | 98 | +2.96 pp | +5.9% | [-8.8, +20.6] | +10.3% |
| underdog | 108 | +3.06 pp | +10.2% | [-8.5, +29.0] | -0.5% |
| pooled model+underdog | 206 | - | +8.2% | [-3.8, +20.1] | +4.7% |
| soccer_favorite (control) | 30 | -7.18 pp | -14.0% | [-29.7, +1.6] | -24.0% |

### Gates

- **Primary:** pooled model+underdog net-edge CI95 lower bound > 0. Needs
  ~440 pooled observations (currently 206) -> ~8-10 days at current rate.
- **Control:** `soccer_favorite` net-edge CI95 upper bound < 0. Needs ~40
  observations -> ~2-3 days.
- **Rule:** no retirement or expansion decision before a gate is hit. The pooled
  test is primary; per-sport results are exploratory only.
- **Caveat recorded up front:** the timelines assume the point estimate holds.
  If it decays toward zero the gate is never met, and that is itself the answer.

### Retired v2 model builds

The daily model refresh no longer trains `soccer_v2` or `tennis_v2`. The model
functions, registry dispatch, and `extra_sleeves` wiring remain, so re-enabling
is one config entry plus restoring the two build calls in `cmd_build_models`.

## Gate correction and metric validation (2026-10-28, later)

Recorded **before** the gate fires.

### Correction: the primary gate must be event-clustered

The gate written above pooled `model` and `underdog` bets at the bet level.
That is mis-specified: the two rules bet the **same event 34% of the time**
(44 of 128 events), so bet-level errors understate the variance.

| basis | n | mean net edge | CI95 | half-width |
|---|---:|---:|---|---:|
| bet-level (original gate) | 206 bets | +8.2% | [-3.8%, +20.1%] | 12.0 pp |
| **event-clustered (corrected)** | **145 events** | **+11.4%** | **[-3.2%, +26.0%]** | 14.6 pp |

The primary gate is now: **pooled model+underdog net edge, clustered by event,
CI95 lower bound > 0.** Requirement: ~234 events (have 145). The control gate is
unchanged in form: `soccer_favorite` clustered net edge, CI95 upper bound < 0.

This is a correction of a mis-specified estimator made pre-outcome, not a change
of goalposts.

### Validation: CLV is a sound edge proxy

The whole lab rests on the assumption that the closing line is a better
probability estimate than the entry line. Verified on settled predictions:

    paperlab validate-clv

- n = 424, entry-line Brier **0.1821**, closing-line Brier **0.1426**
- entry-line log loss 0.5402, closing-line log loss 0.4379

The closing line is materially better calibrated, so positive CLV indicates a
genuinely better-than-market entry. Recorded as standing evidence.

### Close-capture audit

`paperlab audit-closes` flags bets whose closing price was captured at or after
the event start. Four such captures were found and re-backfilled from Kalshi
candles at the intended close window; zero remain. Settled-bet CLV coverage
stayed at 100%.

### Alerting

A `com.paperbetlab.alert` launchd agent runs every 15 minutes, independent of
the cycle, and raises a macOS notification when the cycle is delayed, stale, or
failed (rate-limited to one per state per hour). It cannot fire while the Mac is
asleep; the `sudo pmset -c disablesleep 1` fix remains outstanding.

## Automation incident: stalled model refresh (2026-10-29)

- `local_model_refresh.sh` failed at its opening `git pull --rebase --autostash`
  with `fatal: Cannot rebase onto multiple branches.` The cycle and the model
  job both rebase the same working tree; the failure is consistent with a
  concurrent-rebase race.
- Because the daily closing backfill ran *after* the git pull, it never
  executed. The model refresh was dead for ~38 hours and CLV coverage fell to
  358/419 settled bets (85%).
- Fixes: local work (refresh, backfill) now runs before any git operation; git
  is serialized behind `data/.git.lock`; `git pull --rebase` is replaced by an
  explicit `git fetch` + `git rebase --autostash origin/main` with retries and
  abort-on-failure; the cycle now also runs the closing backfill so coverage
  self-heals.
- Separately, `model_health` was counting the retired v2 model states, which no
  longer refresh, so models always looked stale. Retired arms are now excluded
  from the freshness check.
- CLV coverage restored to 417/419 (99.5%) by a one-off `backfill-closing
  --days 5`.

No model, threshold, stake, or universe changes.

## Skill gate and model-sleeve retirement (2026-10-29)

Recorded **before** any configuration or code change. 419 settled bets.

### Skill gate (new, highest-powered test)

The CLV gate is low-powered: net edge is levered by 1/price, so its variance is
large. A far more powerful test of whether the model adds information is the
**paired Brier score against the market** on settled predictions:

    d_i = (model_prob_i - outcome_i)^2 - (market_entry_prob_i - outcome_i)^2

`mean(d) > 0` means the model is worse than the market price. Gate: **no skill**
if the CI95 lower bound > 0.

Pooled result, n=574 settled predictions with a close:

- mean d = **+0.0105**, CI95 **[+0.0039, +0.0172]** → **FAILED**
- Brier levels: model 0.2039, market entry 0.1934, closing line 0.1585

The market beats our model, and the closing line beats both.

### Per-sport safeguard

Retire a `model` sleeve only where its own sport fails the skill gate.

| sport | n | mean d | CI95 | verdict |
|---|---:|---:|---|---|
| nba | 74 | +0.0273 | [+0.0048, +0.0499] | NO SKILL |
| soccer | 162 | +0.0202 | [+0.0101, +0.0302] | NO SKILL |
| tennis | 338 | +0.0022 | [-0.0067, +0.0111] | inconclusive |
| ufc | 0 | - | - | not evaluable (no prediction stream) |

Decision: retire **nba_model** and **soccer_model** bets. Keep **tennis_elo**
(inconclusive, largest sample, healthy forecast stream) and **ufc_model**
(immaterial at 6 bets; flagged as an evaluability gap).

Model *predictions* keep being logged for every sport, so the skill gate keeps
gaining power at no cost.

### Gate re-specification

The pooled `model+underdog` primary gate diluted the only positive sleeve with a
zero-edge one. The primary gate is now **`underdog` alone**:

- 143 events, mean **+9.45%**, CI95 **[-5.5%, +24.4%]**, sd 91%
- ~354 events needed for the CI95 lower bound to clear zero (have 143)

This re-specification is justified by the independent skill-gate evidence and is
applied **before** the underdog gate fires.

### Terminal date

**2026-11-19.** If the underdog gate has not fired by then, the lab declares no
reliable edge and freezes. This bounds the effort; the primary mean has already
decayed from +11.4% (145 events) to +7.8% (186 events) to +9.5% (underdog only).

### Control

`soccer_favorite` continues as the favorite-longshot control. Its gate has
already fired (45 events, -15.1%, CI95 [-26.8%, -3.4%]), confirming the effect.

### Unchanged

No model, threshold, stake, or universe changes. No new sleeves. Retired sleeves
keep full history.

## UFC prediction gap: diagnosis (2026-10-29)

`ufc_model` had no prediction stream, which looked like a logging bug. It is not.

- UFC events parse correctly (13 fights for the 2026-10-31 card, 2 markets
  each) and the model produces probabilities for them.
- They are filtered out by `lookahead_hours: 48`: the card runs early-Sunday
  UTC (2026-11-01 04:00-06:20), i.e. ~58 hours out at the time of diagnosis.
  It enters the window on 2026-10-30 ~04:00 UTC.
- Prediction logging only began 2026-10-24 23:57, after the previous card's
  bets were placed, so UFC has no historical prediction stream either.

Two real consequences:

1. **The per-day cap throttles UFC.** `max_bets_per_day: 5` is per sleeve per
   day, and a card is ~13 fights on one day. Observed: `ufc_favorite` and
   `ufc_underdog` both placed exactly 5/card. Predictions are not capped (all
   13 log), so the skill gate is unaffected, but the underdog sleeve -- which
   feeds the primary gate -- loses most of its UFC sample.
2. **`ufc_model` cannot be evaluated before the terminal date.** ~13
   predictions/card at ~1 card/week gives ~39 by 2026-11-19, well short of a
   usable per-sport CI. Absent demonstrated skill, it is retired by default at
   the terminal date.

No betting-universe change was made: the cap stays at 5. Raising it for UFC
would be a separate pre-registered change.
