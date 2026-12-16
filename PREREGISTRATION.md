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

## Measurement repair: closing lines were in-play (2026-10-29, later)

Recorded **after** the repair and **before** any strategy, stake, threshold, or
universe change. This section withdraws earlier verdicts; it does not reverse
them.

### Defect

`start_time` was Kalshi `occurrence_datetime`, which is a **post-event**
timestamp, not kickoff (`kalshi.py:160-163` before the fix). Two consequences:

1. The "45 minutes before start" close was captured **inside** the event. For
   NBA it was a fourth-quarter price: 39 of 124 closes sat within 0.03 of the
   outcome and all 39 agreed with it; 25 events had complementary closes summing
   to exactly 1.000. Mean capture lead was +135 min past tip-off for NBA and
   +30 min past kickoff for soccer.
2. The scan window admitted events already in progress. An estimated 28 of 124
   NBA bets (23%) were placed at or after tip-off.

Every CLV-based number reported before this date was therefore an in-play price
move, not a closing-line value. The `late_closes()` audit could not detect this
because `closing_at` was compared to the same post-event timestamp.

### Repair

- `start_time` is now the resolved event start: `min(occurrence, close_time)`
  minus a per-sport duration (tennis 2.5h, NBA 2.75h, soccer 2.4h, UFC 0.8h),
  overridden by the ESPN schedule where that sport already uses it.
- Closes are captured at T−24h, T−6h and T−1h45m; the **T−6h** point is the
  primary CLV measurement, which tolerates a ±30 min start-time error.
- A close is stored only if it has a **two-sided quote** (`0 < bid, ask < 1`).
  The last-trade fallback is removed: near settlement it encodes the outcome.
- Every close carries `clv_valid` (1 = captured before the resolved start,
  0 = in-play, NULL = legacy) and `clv_source`.
- Closes were cleared and re-derived from Kalshi candles for all 420 settled
  bets and all predictions. Pre-repair values are preserved in
  `data/paper.db.bak-20261029-before-close-repair`.
- Fees now use Kalshi's rounded formula `ceil(0.07·C·P·(1−P))`, which costs a
  further ~0.4pp of ROI at €1 stakes.

### Effect on the CLV validation

The standing evidence that "the closing line is better calibrated" was itself
measured on in-play prices: entry Brier 0.1821 vs close 0.1426, a gap of 0.0395.
Re-measured on valid closes over 588 settled predictions the gap is **0.0043**
(entry 0.1967, close 0.1923). The direction holds — the close is still the
better probability estimate — but the effect is an order of magnitude smaller,
so CLV magnitudes should be read as indicative rather than decisive.

### Withdrawn verdicts

Measured on in-play prices, therefore withdrawn (not reversed):

- The 2026-10-28 favourite retirement and `soccer_favorite` control result.
- The 2026-10-29 `nba_model` and `soccer_model` no-skill retirements. Those
  gates were also computed unclustered; clustered CIs include zero.
- The underdog primary gate (+9.45% net edge, 143 events). It was measured on
  in-play closes and with a 1/price-levered estimator.

### Re-baseline on valid closes (420 settled bets, all `clv_valid = 1`)

| rule | n | CLV | CLV/price | fee | net edge (ratio of means) | median net edge | clustered CI95 | realized ROI |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| underdog | 144 | +1.31pp | +4.3% | 4.9% | **−0.6%** | −6.2% | [−4.2, +6.5] | +0.4% |
| model | 151 | +1.25pp | +3.2% | 4.2% | −1.1% | −4.7% | [−2.9, +10.4] | +1.7% |
| favorite | 125 | −2.68pp | −4.2% | 2.6% | −6.8% | −4.0% | [−8.6, −4.5] | −7.2% |
| all | 420 | +0.10pp | +0.2% | 4.0% | **−3.7%** | −4.9% | [−4.6, +3.0] | −1.4% |

Reading:

- **No demonstrated skill.** Pooled CLV is +0.10pp, indistinguishable from zero.
- **The favourite-longshot bias is real and now cleanly measured.** The control
  gate fires: favourite CLV −2.68pp, net edge −6.8%, clustered CI
  [−8.6, −4.5] excludes zero.
- **Betting the underdog recovers only part of that bias** (+1.31pp CLV ≈ +4.3%
  of stake) and the ~4.9% fee consumes it. Net edge is −0.6%.
- **The lab's loss is the toll, not the picks.** Gross CLV/price is +0.2% on the
  full book; the fee is −4.0%. That is the entire −1.4% ROI.
- The residual underdog CLV is concentrated in NBA (+4.1pp) while soccer
  (+0.6pp), tennis (−0.5pp) and UFC (−0.6pp) are flat. NBA also has the worst
  realized ROI (−13.7%), which is the kind of disagreement 124 bets can produce.

### Re-specified estimator (effective immediately)

- Primary statistic: `clv / entry_price` **ratio of means**, event-clustered.
- Reported alongside it: median net edge, trimmed mean, valid-close count, and
  the count of invalid closes. The mean of per-bet ratios is retained only as a
  labelled diagnostic; 31 bets below 0.20 carried 71% of that sum.
- Gate: underdog net edge (ratio of means, event-clustered) CI95 lower bound > 0
  on **valid closes only**. The sample clock restarts at this amendment. With
  sd ≈ 1.0 on event means, the gate needs ~380 events; at ~16/day that is
  reachable before 2026-11-19 only if the point estimate holds.
- The terminal date 2026-11-19 stands. If the gate has not fired, the lab
  declares no reliable edge and freezes.

### Execution arm (added, explicitly a hypothesis)

The fee and spread are the dominant term, so a maker-execution arm is recorded
for measurement, not as a result:

| execution | ROI on the same settled outcomes |
|---|---:|
| taker at ask (actual) | −1.4% |
| taker at bid | +2.0% |
| maker at bid (0.0175 fee) | **+5.1%** |

400 of 420 settled bets carry the data needed for this comparison; the 20
without a captured or reconstructible bid are skipped. Bids for legacy rows are
reconstructed as `2 × mid − ask` and labelled as such. Paper maker fills cannot
be verified and are reported with that caveat. The maker fee rate is
configurable (`execution.maker_fee_rate`) and should be confirmed against
Kalshi's live schedule for these series.

### Unchanged

No model, threshold, stake, or universe change. No sleeve was retired or
re-enabled by this repair.

## Sport breadth and the margin hurdle (2026-10-30)

Four football approaches had failed the skill gate on five divisions. This
amendment records the two ways that result was extended, and the number every
future test is now judged against.

### The hurdle

A model must beat the fair price by at least the per-selection margin the book
charges, so log loss is not the decision metric. Margins measured from live
Kambi/Unibet BE list views (only `OPEN` outcomes counted; suspended outcomes
excluded, since they fabricate sub-1.0 overrounds):

| market | overround | per-side margin |
|---|---:|---:|
| football 1X2, all 587 events | 1.1164 | 3.88% |
| football 1X2, England | 1.0726 | 2.42% |
| football 1X2, Germany | 1.0660 | 2.20% |
| football 1X2, Belgium | 1.0334 | 1.11% |
| tennis match odds, all 93 | 1.0789 | 3.95% |
| tennis, ATP/WTA main tour | 1.0521 | 2.60% |
| tennis, Challenger | 1.0646 | 3.23% |
| tennis, ITF | 1.0819 | 4.10% |

Two structural findings follow, and both close doors:

- Margin is **flat across price bands** (football 11.15–11.17% in every band from
  1.0-1.3 to 6+; tennis 7.0–8.1%). There is no favourite-longshot misallocation
  to harvest.
- Margin is **lowest in the sharpest competitions** (England, Germany, Belgium)
  and highest in obscure ones (11–13%). Moving to a soft league raises the price
  you pay faster than it lowers the information the market holds.
- Unibet's public feed exposes only 1X2 and total goals (football) and match
  odds, total games and game handicap (tennis). No DNB, Asian handicap, BTTS or
  correct score, so no cross-market Dutch book is constructible. Zero genuine
  arbitrage events were found in 680 events.

### Track A: all 17 divisions

`football-model --by-division`, Poisson state fitted per division, walk-forward,
guardrail `outcome ~ logit(ps_close) + logit(model)` with a match-clustered CI.
57,166 out-of-sample matches with a Pinnacle close.

No division has a positive coefficient whose CI excludes zero. The largest
positive is Portugal +0.048 [−0.129, +0.224]. Serie B is significantly negative
(−0.151 [−0.259, −0.043]) and the pooled coefficient is −0.036 [−0.070, −0.002].
Belgium, the target league, is +0.038 [−0.121, +0.197]. The big-five result
generalises: this is a football result, not a big-five result.

**Kill rule (met, division football closed):** a division counts only if its
conditional coefficient CI excludes zero *and* the implied edge exceeds that
competition's measured per-side margin, Bonferroni-corrected across 17 divisions.

### Track B: tennis, 2013–2025

Serve/return model (opponent-adjusted hold % and break %, surface-specific,
180-day half-life; rest days, matches in 7/14 days, surface transition). Features
fixed before the run. 52,863 out-of-sample matches with a Pinnacle close.

Model log loss 0.6471 vs close 0.5792 — the market wins in every season.
Guardrail coefficient on `logit(model)`:

| split | n | coef | CI95 |
|---|---:|---:|---|
| all | 52,863 | +0.016 | [−0.025, +0.058] |
| ATP | 27,566 | −0.038 | [−0.092, +0.016] |
| WTA | 25,297 | +0.105 | [+0.038, +0.172] |
| clay | 14,798 | +0.018 | [−0.053, +0.089] |
| grass | 6,247 | −0.019 | [−0.124, +0.085] |
| hard | 31,818 | +0.027 | [−0.033, +0.086] |
| fav 1.00-1.30 | 15,029 | +0.097 | [+0.008, +0.186] |

The pre-specified test — all matches — is null. The WTA and favourite-band
positives are **post-hoc splits and are not promotable**: they are the same
subset (WTA fav <1.30 gives +0.193 [+0.049, +0.337]), ATP is null in both bands,
and the per-season pooled coefficient turns negative after 2021 (−0.081 in 2022,
−0.003, −0.053, −0.171 in 2025). A signal confined to one tour over one decade is
what an overfit split looks like.

**Priced at a soft book (Bet365, 2013–2025).** The model was then run as an
actual staking rule — flat 1u on the side with the higher `p × price`, settled at
the Bet365 closing price — because a coefficient that includes zero is not the
same as "costs nothing".

| split | n | ROI | SE | hit | mean claimed edge |
|---|---:|---:|---:|---:|---:|
| all | 47,445 | **−11.40%** | 0.70pp | 32.5% | +14.76pp |
| ATP | 24,420 | −11.36% | 1.01pp | 32.7% | +14.07pp |
| WTA | 23,025 | −11.43% | 0.97pp | 32.3% | +15.48pp |

95% CI [−12.77%, −10.02%], t = −16.3. Negative in all 15 seasons, in all six
tournament levels, and on the Bet365-only subset where Pinnacle is absent
(−12.39%, n=2,070). The same bets at Pinnacle return −7.01%, so the book costs
4.35pp and the model's own error costs the rest.

The instructive part is the calibration, not the loss: mean model probability
48.0%, mean de-vigged Bet365 probability 33.3%, realised hit rate 32.5%. The book
is calibrated to 0.8pp on the selections the model picks; the model is 15pp too
high. **The realised edge is −0.76pp** — below the +2.60pp bar by 3.4pp before
the margin is even charged. The claimed +14.76pp edge was miscalibration. Error
grows with price (Grand Slam: claimed +16.3pp, hit 26.7%, ROI −17.4%), which is
why ROI loss exceeds the probability error.

### Kill rule met

Tennis counts only if the pooled coefficient CI excludes zero out-of-sample and
the implied edge exceeds the measured per-side margin (2.60% main tour). No
re-specification of the feature list after seeing a result; a stronger model
family requires a fresh holdout that was not used to design it.

### Power: which nulls are actually decisive

A flat-stake ROI has standard error `sd / sqrt(n)` with `sd` roughly 1.2–1.6 for
value-price selections. At 95%:

| sample | n | detectable ROI | tightest margin in that sample |
|---|---:|---:|---:|
| Belgium alone | 2,589 | ±5.0% | 1.11% |
| one football division, median | 3,344 | ±4.4% | 2.20–3.88% |
| all football pooled | 57,166 | ±1.1% | — |
| all tennis pooled | 52,863 | ±1.2% | 2.60% |

So **the individual division nulls are underpowered and are not evidence of
absence** — they cannot distinguish a 1.1% edge from zero. The decisive numbers
are the pooled ones: football realised ROI −4.67% against a ±1.1% interval, and
tennis coefficient +0.016 [−0.025, +0.058]. Those rule out a positive edge of
economic size. This is recorded so that a future reader does not cite, say, the
Belgian null as proof, nor as a reason to retry it.

### Standing conclusion

Seven independent predictive tests — three football market families, big-five
1X2, lineup-aware player model, 12 additional divisions, and tennis — all show
the same thing: the closing price already contains the information, and the
book charges 2.2–4.1% per selection to take the other side. No predictive
sleeve is enabled. Any future direction must be evaluated against the margin
table above, not against log loss or Brier score.
## Value betting at Unibet (2026-10-31)

Seven predictive routes are falsified (see above). The only mechanism with
retail evidence is a soft book mispriced against a sharp one. Adopting it means
reversing the earlier constraint that ruled out line shopping; that is recorded
here as a deliberate reversal, not a drift.

It is not latency. The target is a price that is wrong relative to the sharp
market and remains wrong for hours. Nothing in this track depends on seeing a
move before someone else does.

### Mechanism

`edge = p_fair × soft_price − 1`, where `p_fair` is Pinnacle de-vigged with the
power method. A selection is a candidate when `edge ≥ margin + 1pp`, with
`margin` being the measured per-selection margin of that competition:

| competition | margin |
|---|---:|
| football 1X2, Belgium | 1.11% |
| football 1X2, Germany | 2.20% |
| football 1X2, England | 2.42% |
| tennis match odds, ATP/WTA | 2.60% |
| tennis, Challenger | 3.23% |
| tennis, ITF | 4.10% |
| football 1X2, other | 3.88% |

### Coverage, verified 2026-10-31

- The key is live: 500 credits, 0 consumed at verification.
- `soccer_belgium_first_div` and all 17 mapped football divisions are carried by
  The Odds API; Pinnacle priced 8 of 9 Belgian fixtures on the sampled slate.
- **Unibet BE is not in the API's EU bookmaker set** — only `unibet_nl`,
  `unibet_se` and `unibet_fr` appear. The soft side therefore comes from the
  Kambi capture, which is free and unmetered; the API supplies the sharp
  reference and the other EU books as a consensus cross-check.
- Tennis is priced per tournament (`tennis_atp_vienna_open`), not per tour, so
  the tennis universe changes weekly and must be discovered at runtime.

### Gate (fixed before the first candidate)

The paper clock starts with the first stored candidate. It runs to 500 settled
paper bets, then:

1. **Mean CLV at the Pinnacle close exceeds the competition margin, and its
   event-clustered 95% CI lower bound is above zero.** CLV needs no match
   results, so this is readable from the first day.
2. **Realised yield's event-clustered 95% CI excludes zero.**

Both conditions, not either. Missing either closes this route as well, and
closes it for the same reason the others were closed.

### Amendment: condition 1 was mis-specified (2026-11-05)

The original condition 1 above says "mean CLV at the Pinnacle close". That is
`edge_vs_sharp` — the Unibet entry price over **Pinnacle's** closing price — which
the 2026-11-01 amendment established is dominated by Kambi's own margin rather
than by line movement. It currently reads **+12.67%**, above every competition
margin. **As written, this gate would pass immediately and for a reason that has
nothing to do with skill.**

Corrected before any further bets are counted, with four observations on the
board:

1. **Primary — `clv_price`.** Mean of Unibet's entry price over **Unibet's own
   closing price** must exceed the competition margin, with the event-clustered
   95% CI lower bound above zero. This is the only measure of the price actually
   taken against the price the same book closed at.
2. **Coverage — at least 80%.** The gate is undecidable below that; the clock
   continues rather than reporting a result drawn from whichever bets happened to
   receive a close. Coverage is printed by `valuebet-report` and shown on the
   dashboard.
3. **Secondary — `clv_prob`.** Mean fair-probability move from the Pinnacle
   close must be above zero. This is the stricter, noisier measure, so the gate
   cannot pass on price CLV alone.
4. **`edge_vs_sharp` is a diagnostic and can never satisfy condition 1.**

Disclosure: at n=4 `clv_price` is already +11.98% with a CI of [+3.27%, +20.69%].
A rule that passes on four observations is exactly the rule that needs the
coverage guard above, which is why both changes are made together.

Condition 2, realised yield with a clustered CI excluding zero, is unchanged.
The 150-bet early checkpoint stands: at 150, a negative `clv_price` closes the
route rather than waiting for 500.

### Quota discipline

The Odds API free tier is 500 **credits** per month, and a call costs
`markets × regions`. Measured on 2026-10-31: one sport key, `regions=eu`,
`markets=h2h` costs 1 credit; adding `totals` costs 2. This is not one request
per month of slack, so the allocation is fixed here:

- football `h2h` only, at 1 credit per competition per snapshot;
- six competitions, two snapshots a day = 12 credits/day ≈ 360/month, leaving
  ~140 for settlement and retries;
- `totals` is added only if `h2h` produces fewer than 150 candidates in the
  first month.

Every capture records `x-requests-remaining` and `x-requests-last`. Running out
mid-month invalidates the sample, so the capture is allowed to skip rather than
exhaust.

### What would close it early

- Pinnacle does not price the competition, so no fair price exists.
- Unibet's feed and the Odds API disagree on which events exist by more than
  10%, meaning the join is unreliable rather than the market.
- Mean CLV is negative after 150 bets. There is no reason to wait for 500.

### Unchanged

No predictive sleeve is re-enabled. Kalshi paper sleeves remain frozen. No paid
data and no paid API tier.

## Credit budget and close capture (2026-10-31)

The Odds API free tier is **500 credits per month**, charged as
`markets × regions` per call. Verified on the live account: `h2h` costs 1,
`h2h,totals` costs 2, `/scores?daysFrom=3` costs 2, and `/sports`, `/events` and
`/participants` cost nothing. Responses with empty data are free, so querying an
out-of-season competition costs nothing.

Balance at writing: 480 remaining, 20 used, all of them manual verification
calls. The scheduled job had spent nothing.

### Allocation

| pass | credits/month |
|---|---:|
| regular scans, 6 competitions × 2/day | ~360 |
| closing capture, 1 credit per competition per matchday | ~45 |
| settlement, 2 credits per competition, twice a week | ~70 |
| **total** | **~475** |

The budget is not a target. Credits buy qualifying value bets, and at roughly two
credits per value bet the 500-bet gate needs about 1,000 credits — twice the
monthly quota. The honest expectation is 8–12 weeks, and no allocation of this
budget reaches 500 bets in a month.

### Priority when the budget is short

1. **Closing capture.** A stale close does not measure the thing the gate asks
   about, so CLV against it is not evidence either way. This pass is never
   dropped to fund more scanning.
2. **Settlement.** Without it the second gate condition cannot fire at all.
3. **Regular scans.** The only genuinely discretionary spend.

### One bet per selection (binding)

Consecutive scans see the same mispricing for hours, so a selection can be
flagged as value at 10:00, 12:00 and 14:00. That is **one bet**, at the price
available when it first qualified — not three. Counting each capture would
inflate the sample and correlate the outcomes, which is exactly the
pseudo-replication that makes a gate fire on nothing.

`unique_value_bets` keeps the first capture per `(event_id, market, selection)`,
and both the report and the settlement count use it. Settlement still writes the
result to every capture of that selection so the history is complete and no row
stays pending, but it reports and counts one bet.

### Settlement cadence

Settlement costs two credits per competition and returns three days of results.
It sweeps at most once every six hours, and only for competitions that actually
hold an unsettled bet, so a match in progress cannot bill a sweep every fifteen
minutes. The cycle runs `valuebet-settle --min-hours 6` and
`valuebet-close` unguarded, because the close pass selects competitions by
kick-off window and costs nothing when the window is empty.

### Close definition (binding)

A close is the Pinnacle price captured between 30 and 70 minutes before
kick-off, stored in its own table so it cannot be confused with a routine
snapshot. The upper bound is 70 rather than 120 because the capture cycle runs
every 15 minutes and takes the first price inside the window: a 120-minute
window would systematically record a price two hours out, which is not the
closing line. A later, genuinely closing re-capture is a follow-up, not part of
this specification. When no close exists, CLV for that bet is reported as
missing, not substituted with the last available quote. Measuring a
twelve-hour-old price and calling it the close would be a silent specification
error of exactly the kind that invalidated the earlier CLV work.

### Per-competition yield record

For each competition and capture, record events seen, candidates, value bets and
credits spent. After one week the allocation is decided by measured value bets
per credit, not by prior. Predicted from margins: Belgium (1.11%), Germany
(2.20%) and England (2.42%) carry most of the qualifying bets; Spain, Italy and
France sit on the 3.88% fallback margin and therefore need 4.88% edges.

### Phase 2 composition test

Drop Spain, Italy and France; buy `totals` on Belgium, Germany and England. That
is 3 competitions × 2 markets = 6 credits per scan, the same as the current six
competitions, concentrated on the cheapest margins. Keep the composition with the
higher value bets per credit after one week. No other change to thresholds.

### Checkpoint

At 150 value bets, read mean CLV against its event-clustered CI. Negative closes
this route early rather than at 500. No re-specification of the margin table or
the cushion before then.

## First read: close capture, CLV definition, and a provisional reallocation (2026-11-01)

33 hours of unattended running produced 3 scans (18 credits), 5 closing captures
(5) and 3 settlement sweeps (10). Every pass behaved as specified.

**Close capture verified.** All five closes landed inside the 30–70 minute
window: 56, 70, 66, 66 and 62 minutes before kick-off. This was the defect that
mattered most and it is fixed.

**Settlement verified.** 7 unique value bets; 5 settled, 1 won, 4 lost,
flat-stake yield −44%. At n=5 that is noise.

### `clv_price` was not closing-line value

The price view was `unibet_price / pinnacle_close − 1`, which compares a soft
book to a sharp one and reads +12.17% almost entirely from Kambi's margin. It is
now renamed `edge_vs_sharp` and kept as a diagnostic.

Two CLV measures replace it:

- `clv_prob = p_close_fair − p_entry_fair`, from Pinnacle de-vigged at both
  moments. First reading: **+0.35pp, standard error ≈ 0.9pp**. Indistinguishable
  from zero.
- `clv_price`, redefined as `unibet_price / unibet_close − 1`: entry at the book
  actually bet at, against that same book's closing price. Unibet closes are now
  captured; before this they did not exist, so no genuine price-side CLV could
  be computed at all.

A bet without an Unibet close reports `clv_price` as missing. Substitution with
the Pinnacle close is forbidden — that is the error this amendment exists to
correct.

### Provisional allocation (amends the budget above)

Three scans, 225 candidates, 8 value bets:

| competition | candidates | value bets |
|---|---:|---:|
| Jupiler Pro League | 39 | 5 |
| Premier League | 51 | 2 |
| Bundesliga | 42 | 1 |
| La Liga | 39 | 0 |
| Serie A | 36 | 0 |
| Ligue 1 | 18 | 0 |

Spain, Italy and France spent 3 of 6 credits per scan to produce 93 candidates
and nothing. **They are dropped from the scheduled scan**, leaving Belgium,
England and Germany. This is provisional: three scans is fixture luck as much as
signal, and the decision is reviewed after one week. Reinstating them is a
one-line config change.

Belgium also gets a **totals market trial** at one extra credit per scan, since
it carries 5 of the 8 value bets and totals is where bookmaker models are
weakest.

### Budget after the amendment

| pass | credits/month |
|---|---:|
| scans, 3 competitions × 2/day | ~180 |
| totals trial, Belgium × 2/day | ~60 |
| closing capture | ~105 |
| settlement, twice weekly | ~25 |
| **total** | **~370** |

Settlement moves from a six-hour to a 72-hour guard: `/scores` returns three days
at once, and a match in progress can no longer bill a sweep every six hours. CLV
gates first and is available immediately, so a three-day settlement lag costs
nothing that matters.

### Unchanged

Thresholds, cushion, margin table and the 150-bet checkpoint. No live money.

## Totals trial suspended: the line was never captured (2026-11-01)

The Belgium totals trial was enabled and immediately produced a candidate at
**+30.33%** on `Sint-Truiden v OH Leuven Over 2.48` against a Pinnacle fair
probability of 0.526. An overlay that size does not exist in a liquid market.

Cause: Kambi publishes the totals line on each outcome (`"line": 1500` for 1.5
goals), but `unibet_scan.parse_markets` does not capture it. The stored Unibet
frame therefore had no line, and `build_candidates` resolved the line from the
Pinnacle side. Unibet's slate offered 2.5, 2.75, 3 and 3.5; Pinnacle's 2.75 was
taken for all of them, so the comparison was frequently Over 3.5 at Unibet
against Over 2.75 at Pinnacle. The resulting edges are arithmetic artifacts.

Actions taken:

- The eight totals candidates and 184 totals quotes from that capture are
  deleted; a backup is at `data/unibet_scan.db.bak-*-before-totals-purge`.
- The totals pass is commented out of `scripts/local_cycle.sh` with the reason
  inline.
- Head-to-head scanning is unaffected: 225 h2h candidates, 7 unique value bets,
  and the line cannot be misread in a two-way market.

This is recorded rather than quietly fixed because it is a near-miss of the kind
this project exists to catch. A trial that had been left running would have
accumulated months of +20% to +30% "value bets" that were nothing but mismatched
lines, and every one of them would have been counted toward the 500-bet gate.

**Re-enable condition:** `parse_markets` returns `line` per outcome, the frame
carries it into candidate construction, and totals are matched only on an exact
line equality. A test must assert that a 2.5 Unibet offer never matches a 2.75
Pinnacle offer.

## Margin measurement replaces the hardcoded table (2026-11-01)

Every candidate is gated on `edge >= margin + 1pp`, where `margin` came from a
hardcoded table keyed on country tokens. That table is the threshold, so an
error in it is an error in which bets exist.

Measured live per competition from a free Kambi fetch:

| competition | measured per-side margin | sample | table charged |
|---|---:|---:|---:|
| Premier League | 0.72% | 1 | 2.42% |
| Jupiler Pro League | 0.85% | 4 | 1.11% |
| Bundesliga | 1.80% | 2 | 2.20% |
| La Liga | 1.88% | 4 | 3.88% |
| League One | 2.13% | 1 | 2.42% |
| Serie A | 2.46% | 5 | 3.88% |
| Ligue 1 | 2.46% | 4 | 3.88% |

With the measured figures the stored candidates yield 4 Premier League value
bets rather than 2.

**Correction, same day.** The Premier League's 0.72% was a one-event outlier. A
later free scan covering 28 Premier League events gives a median overround of
1.1287, i.e. **4.29% per side** — *higher* than the 2.42% the table charges.
Every other figure above survived a larger sample (Bundesliga 2.30% at n=5,
Serie A 2.46% at n=5, Jupiler 0.85% at n=4, La Liga 1.92% at n=4, Ligue 1 2.43%
at n=4).

So the sign of the error is the opposite of what the first snapshot suggested: on
the Premier League the table was **too lenient**, not too strict, and the four
value bets it produces at 2.42% would not all survive a 5.29% bar. No table value
was changed, and this is precisely why none was: a single snapshot produced a
conclusion that a 28-event sample reversed.

The confound is time-to-kick-off. Kambi opens far fixtures wide and sharpens
them near the whistle, so a competition's median margin depends on when the
sample was taken. A median across many snapshots, weighted by events, is the only
stable estimate — which is what the accumulation below is for.

**The table is not replaced yet.** A one-event sample cannot distinguish a book
that sharpens prices near kick-off from a genuinely cheap market, and an earlier
56-event English median put the country at 2.42%. The measurement therefore
accumulates first:

- every scan computes each competition's 1X2 overround from the Unibet frame it
  already holds, at zero credit cost, and stores one observation per competition
  per capture;
- a competition's measured median replaces the table once it accumulates at least
  **50 events**;
- every candidate records `margin_source` (`table` or `measured`) so a later
  reader can tell which rule admitted a bet.

A median taken across snapshots is used rather than the latest value: the margin
moves with time to kick-off, and a single snapshot is the error this amendment
exists to remove.

### What the data already settled

Dropping Spain, Italy and France was correct, and **not** because their threshold
was too high. Their best candidates carried edges of +0.13%, −0.40% and −2.09%.
Those fail at 2.88% as easily as at 4.88%. The leagues are empty; they were not
mischarged.

### Next competition

The Championship is not added to the scan until its margin is measured. It
carries 12 matches a round, more than anything currently scanned, and English
football is the best slice so far. Measuring all competitions is free: the same
Kambi list view that a scan already fetches covers every league Unibet lists, so
a periodic `unibet-scan` builds the evidence without spending Odds API credits.

### Unchanged

The 150-bet CLV checkpoint, the cushion, and the stake. Totals stay disabled
until the line-equality test is green.

## In-play prices were being compared to pre-match prices (2026-11-03)

Adding the Champions League and The Championship fixed the midweek sample — a
scan matched 26 events instead of 1 — and immediately produced edges that cannot
exist:

| fixture | selection | Unibet | Pinnacle fair | edge |
|---|---|---:|---:|---:|
| Charlton Athletic v Bolton | Charlton | 4.60 | 0.437 | **+100.9%** |
| Birmingham v Millwall | Millwall | 7.00 | 0.248 | +73.4% |
| Feyenoord v Inter | Feyenoord | 8.00 | 0.208 | +66.1% |
| Barcelona v Aston Villa | Aston Villa | 12.50 | 0.103 | +29.2% |

The fixtures and team names were correct. The cause: **the scan ran at 20:12 UTC
while those matches were in progress.** Kambi serves live prices on the same
`Full Time` market once a match kicks off, while The Odds API keeps the last
pre-match price. Charlton kicked off at 19:45; at 20:12 Unibet priced them 21.00
because they were losing, while Pinnacle still had 7.89.

This is the same defect that invalidated the earlier CLV work, recorded in the
2026-10-29 amendment: *"closing prices were being captured in-play"*. It has now
recurred in a different pass, so the fix is structural rather than procedural.

### Fixes

1. **Events already started are dropped** before matching, using the Unibet
   `start_time` against the capture time. The scan reports `events_in_play` so it
   is visible rather than silent. On the 20:12 capture this removed 61 of 121
   events, leaving 36 candidates and one plausible value bet.
2. **A fair price needs two sharp references to agree.** Pinnacle is checked
   against the Betfair exchange, which is a traded market with no margin. Median
   disagreement across 54 events is 0.76pp, but a stale Pinnacle quote can be
   20pp out. A selection is flagged value only when the two agree within 5pp;
   `p_fair_alt` and `sharp_gap` are stored so a reader can see which test
   admitted a bet.

The eight false value bets from the 20:12 capture were deleted. The eight
original bets predate the defect — every one was captured before its kick-off —
so they stand.

### Note on ordering

Both defences are kept even though the in-play filter alone would have caught
this case: a stale sharp quote can occur pre-match too, and the agreement check
is the only thing that detects it.

### Unchanged

Thresholds, margins, the 150-bet checkpoint. The competition set now runs
Belgium, England, Germany, The Championship and the Champions League, chosen for
midweek coverage.

## Breadth over frequency: twelve competitions, one scan a day (2026-11-06)

The scan set was five competitions twice a day, chosen by judgement. The margin
measurement has since priced every competition Unibet offers, so the set is now
chosen by measured margin instead.

### Why breadth, not frequency

A selection already flagged as value is deduplicated, so a second scan of the same
fixture mostly re-finds the same bets. Extra **competitions** add fixtures
linearly; extra **scans** do not. The 12-hour cadence was therefore halved to
24 hours and the credits moved into breadth.

### The set

Everything at or below ~2.5% per side. Above ~3% a competition needs a 4%+ edge to
qualify and has never produced one.

| competition | measured margin | measured events |
|---|---:|---:|
| Champions League | 1.11% | 50 |
| Europa League | 2.01% | 54 |
| Liga Profesional Argentina | 2.24% | 20 |
| Conference League | 2.25% | 52 |
| Ligue 2 | 2.35% | 16 |
| Brasileirao Serie B | 2.39% | 13 |
| Allsvenskan | 2.41% | 13 |
| The Championship | 2.45% | 36 |
| Brasileirao Serie A | 2.51% | 22 |
| Jupiler Pro League | 0.85% | — |
| Premier League | 4.16% | 101 |
| Bundesliga | 2.30% | 5 |

The Premier League stays despite being the most expensive: it is the most heavily
measured competition (101 events) and its threshold is now 5.23%, so it will
qualify rarely and correctly rather than often and wrongly.

### Budget

One scan a day across twelve competitions is not twelve credits — The Odds API
charges nothing for a competition with no fixture today. The first twelve-key scan
matched only 5 competitions with fixtures and cost 5 credits. At ~5–7 credits a
day plus closing and settlement, the month lands near **310 of 500**.

### Pruning rule

After one week, value bets per competition per credit is recorded. Anything at
zero is dropped, as Spain, Italy and France were. The Championship is the first
candidate: 0 value bets from 36 candidates.

### Unchanged

No threshold, cushion, margin or gate change. The measured-margin mechanism
already prices every new competition automatically; the 2026-11-05 gate amendment
stands.

## Amendment 2026-11-11 — historical falsification of the same-timestamp value rule

The live rule has never been replayed against history. It now has been, on every
football-data.co.uk price file in the archive, and the result is not a marginal
one: the same-timestamp comparison is indistinguishable from zero on 62,870
matches, and the price CLV of the selections it produces is negative in every
book that can be measured. What looked like a strategy was an artifact of using
the closing line as the entry reference.

This is the same defect recorded on 2026-10-29 and again on 2026-11-03 — a
comparison at the wrong moment produces a profit that does not exist — now
confirmed on history rather than caught in a single capture. The rule is amended
accordingly, and the gate is replaced with one that can actually fail.

### Sample

- 204 football-data.co.uk files, 17 divisions, seasons 2015-16 to 2026-27.
- 68,633 settled matches.
- 62,870 with both a soft book and Pinnacle pre-match prices.
- 62,851 additionally with Pinnacle closes.
- Reproducible with `paperlab backtest-value-rule --json`
  (`src/paperlab/vbacktest.py`); no network, no credits.

Book codes below are football-data.co.uk's column prefixes. ROI is flat-stake
over the selections the book actually priced, and every `t` is the t statistic of
the per-bet return against zero.

### Same-timestamp test

Soft price against Pinnacle **pre-match**, which is the comparison the live
scanner actually makes. Book level, `edge > 0`:

| book | n | ROI | t |
|---|---:|---:|---:|
| b365 | 11,982 | +0.118% | 0.06 |
| bw | 4,494 | +0.609% | 0.20 |
| iw | 5,256 | +4.275% | 1.93 |
| lb | 720 | −4.899% | −0.47 |
| vc | 7,319 | −5.108% | −1.93 |
| wh | 5,409 | −4.027% | −1.41 |

No book clears even the 2.0 t bar, and the spread across six books (−5.1% to
+4.3%) is wider than any single estimate is precise. The largest sample is the
one nearest zero and the second largest sits at the negative end, so pooling them
would report a number neither supports.

### Live rule exactly

With `edge = p_fair × price − 1` and the threshold the scanner uses, per-side
margin + 1pp. Book level:

| book | n | ROI | t |
|---|---:|---:|---:|
| b365 | 4,127 | +1.518% | 0.41 |
| bw | 853 | +6.356% | 0.60 |
| iw | 1,506 | +14.975% | 2.87 |
| lb | 275 | −10.440% | −0.46 |
| vc | 2,671 | −12.878% | −2.39 |
| wh | 1,551 | −0.958% | −0.13 |

Both significant results, `iw` at +2.87 and `vc` at −2.39, point in opposite
directions; the rest of the spread from +6.4% to −10.4% is the signature of
noise, not of a book being wrong. Held out to seasons 2021-22 onward, b365 gives
n=1,279, +5.811%, t=0.83, with per-season means ranging from
**+19.7% (2021-22)** to **−54.7% (2025-26)**. A rule whose season-to-season mean
moves 74pp is not measuring an edge.

### CLV in price terms

`(1/p_close)/entry − 1` for those same live-rule selections, i.e. what the price
did between the bet and the close:

| book | n | price CLV | t |
|---|---:|---:|---:|
| b365 | 4,127 | −0.919% | −4.54 |
| vc | 2,671 | −1.728% | −6.13 |
| wh | 1,551 | −1.546% | −3.79 |
| iw | 1,506 | −4.254% | −15.76 |
| bw | — | −0.037% | — |
| lb | — | −2.012% | — |

This is the directional answer and it is unambiguous: the selections got
**worse** between entry and close, in every book, with t statistics from −3.8 to
−15.8. Whatever the same-timestamp comparison is picking up, the market moves
against these bets after they are placed.

`clv_prob` is positive in every book (+0.34% to +1.85%) and that is a **defect of
the original gate**, not evidence. The selection rule already requires
`p_fair > 1/price`, so `p_close − 1/price` is positive by construction whenever
`p_close ≈ p_fair`. `clv_prob` can never fail the way the gate asks it to, and it
must not be used as evidence of skill.

[Correction 2026-11-22: that construction argument holds only where the entry
fair price and the close come from the same book. In the candidate-level
measurement the rule's entry fair price is Pinnacle's and the close is Unibet's,
so no shared term forces the sign; `clv_prob` measured **−1.854%** there and is
uninformative in either direction, not merely incapable of failing. See the
2026-11-22 amendment.]

### Look-ahead control

The same soft price against Pinnacle's **close**, b365: n=40,825, +4.540%,
t=5.40, rising to **+11.774%** at `edge > 2%` and **+21.862%** at `edge > 4%`.

That is the figure that would have looked like a profitable strategy, and it is
the exact specification error this amendment exists to record. The closing line
is not observable when the bet is placed; comparing an entry price to it measures
the market's information, not our own.

### Movement forecast

Can the move be forecast from same-timestamp features? Ridge regression on
`p_close − p_open`, Bet365 single book, trained on seasons up to 2021-22 and
tested after:

| selection | R² test | ROI | n | t |
|---|---:|---:|---:|---:|
| Home | −0.0006 | +10.1% | 258 | 0.67 |
| Draw | +0.0090 | +3.5% | 656 | 0.53 |
| Away | −0.0076 | −5.2% | 694 | −0.50 |

R²_test is essentially zero on every selection: −0.0006 and −0.0076 are worse
than predicting the mean, and +0.0090 explains under 1% of the variance of the
move. The realised ROI on those same forecast selections is noise in both
directions. Closing-line drift is not forecastable from same-timestamp features.

### What the data says

The same-timestamp rule is indistinguishable from zero across 62,870 matches, and
its price CLV is negative. The reason is structural: **Unibet BE is a competent
book** — measured Jupiler margin 1.11% per side — so there is no soft side to
exploit in 1X2. A rule that needs a 2.11% mispricing to exist is looking for a
gap twice the width of the book's entire margin.

**Power.** With a per-bet ROI standard deviation near 0.95, n=500 gives a standard
error of about **4.2pp**, so the original 500-bet gate could never detect a 3%
edge — that is 0.7 standard errors, and the gate would have reported "no result"
whichever way the truth lay. Even 11,982 bets bound ROI only to about **±2.4pp**
at 95%. The old gate was not strict; it was underpowered, and its 150-bet
checkpoint was worse.

### Amended gate and decision rule

1. **Primary — candidate-level `clv_price`.** Unibet's entry price against
   Unibet's own close, measured on every `value_candidates` row with a stored
   close, **not only on settled bets**, with an event-clustered 95% CI and a
   minimum **80% close coverage**. A candidate without a close is the failure
   this measurement has to make visible, so coverage is over the whole candidate
   table.
2. **Secondary — `clv_prob` is demoted to descriptive only.** It is mechanically
   positive under the selection rule (above) and can never falsify anything. It
   is printed for diagnosis and satisfies no condition. [Correction 2026-11-22:
   it is not mechanically positive in the candidate-level comparison — the entry
   fair price is Pinnacle's and the close is Unibet's — so it is uninformative
   either way. Only `clv_price` is a gate input. See the 2026-11-22 amendment.]
3. **21-day checkpoint from 2026-11-11.** At the checkpoint:
   - CI **upper bound below +1%** → **kill** the track. This closes it for the
     same reason the predictive routes were closed.
   - CI **lower bound above +1%** → **continue** to the next checkpoint.
   - A CI that straddles +1% is neither outcome: no verdict, and the track keeps
     measuring until the interval resolves.

Either outcome is written back into this section as a dated line. The section is
not rewritten, so the rule that was tested stays legible after the result is
known.

The 500-bet gate and the 150-bet checkpoint in the 2026-10-31 section are
superseded by the 21-day rule above; both counted settled bets, and the sample
needed to make either of them informative is larger than the credit budget can
buy.

### Unchanged

Thresholds, cushion and the margin table. The scan set, the dedup rule, and the
close-capture window are unchanged. No live money.

## Amendment 2026-11-22 — the CLV join was fabricating matches; corrected result

The candidate-level CLV table the 21-day checkpoint reads was joining fixtures to
one another. Under the false join it reported `clv_price` mean **+2.648%**, 95%
CI **[−1.969%, +7.264%]**, with **Premier League +18.569% on n=81**. The same
table on the same data, after the join is fixed, reads **+0.357%** with CI
**[−0.490%, +1.204%]**. The difference was match fabrication, not market
movement.

### The artifact

- `paperlab valuebet-clv-candidates` over `data/unibet_scan.db`: 759 candidates,
  315 eligible, **294 matched rows across 74 fixtures**.
- 9 of those 294 rows had **|CLV| > 50%** under the false join. All of them came
  from a close that belonged to a different fixture.
- The concrete case: **Coventry City v Crystal Palace** (men's, 15:00Z, away
  entry 2.90) was joined to **London City Lionesses (W) v Crystal Palace (W)**
  (17:15Z, away 16.00). The women's away price stood in for the men's close and
  produced a fake **≈ +455%** on that row. The two fixtures share one team name
  and a day, and nothing else.

### Root cause

`_match_unibet_events` iterated the **stored** Unibet events and, for each one,
picked the best-scoring candidate and, when that score cleared the fuzzy name
threshold, wrote `matches[candidate_event_id] = stored_event_id`. The key was
the *candidate* id while the loop ran over *stored* events, so any later stored
fixture that also cleared the threshold against the same candidate overwrote
the earlier mapping. Fuzzy names alone cannot
separate Coventry City v Crystal Palace from London City Lionesses (W) v Crystal
Palace (W) once the extra words are tolerated, and the day-level date check did
not separate them; only the kick-off does. The 17:15 women's fixture therefore
overwrote the 15:00 men's fixture.

### Fix

The close join now runs through `_stored_event_matches` in `src/paperlab/valuebet.py`
on **exact identity**, never on the fuzzy score:

1. **Kick-off truncated to the minute, UTC.** The Kambi and Odds API feeds
   publish the same start time, so the minute is a stable key.
2. **Both normalised team names.** Casefolded and whitespace-collapsed, with
   trailing women's/youth/B markers stripped: `Crystal Palace (W)`,
   `Crystal Palace W` and `Crystal Palace (U21)` all reduce to
   `crystal palace`, on both sides of the join.
3. **Ambiguity rejected.** A key shared by more than one stored event matches
   nothing rather than whichever event came last. The candidate is left
   unmatched, and unmatched is visible in the coverage denominator.

The kick-off minute is what separates the two Crystal Palace fixtures; the
marker stripping stops the women's suffix from inventing a second unreal key.
Where those two still collide, the ambiguity rule refuses the match instead of
guessing.

### Corrected result

| metric | value |
|---|---:|
| candidates stored | 759 |
| eligible (kick-off after the first Unibet snapshot) | 315 |
| matched with a stored close | 294 |
| unique fixtures | 74 |
| coverage of eligible | **93.3%** |
| `clv_price` mean | **+0.357%** |
| `clv_price` 95% t-interval, per-fixture means | **[−0.490%, +1.204%]** |
| `clv_prob` mean (n=294) | **−1.854%** |
| rows with \|CLV\| > 50% | **0** |
| rows above 20% | 8, all same-fixture price moves (largest +47.1%, smallest −46.3%) |

By competition:

| competition | n | `clv_price` |
|---|---:|---:|
| Premier League | 81 | −0.341% |
| Brasileirao Serie A | 63 | +2.887% |
| The Championship | 33 | −0.358% |
| Bundesliga | 27 | +0.588% |
| Jupiler Pro League | 27 | +0.255% |
| Ligue 2 | 21 | −2.253% |
| Allsvenskan | 18 | −0.155% |
| Liga Profesional Argentina | 15 | +0.362% |
| Brasileirao Serie B | 9 | −0.867% |

The Premier League falls from **+18.569%** to **−0.341%**: the women's fixtures
that drove the false positive were concentrated there. The eight rows above 20%
are price moves within one fixture — the same event's own entry and close — and
none of them is a join error. The largest, +47.1%, is a genuine intra-fixture
line move, not a fabricated pair.

`clv_prob` measured **−1.854%** and is reported for diagnosis only. It is not
mechanically positive here: the rule's entry fair price is Pinnacle's while the
close is Unibet's, so the selection rule imposes no tautology. It is evidence
neither way, and the commentary that called it positive by construction in the
2026-11-11 amendment is corrected there and here.

### Decision rule at the checkpoint

The gate is unchanged: 80% coverage, then a 21-day checkpoint on the
event-clustered 95% CI of candidate-level `clv_price`.

- **Coverage precondition: met.** 93.3% ≥ 80%.
- **Kill** requires the CI **upper bound below +1%**. It is **+1.204%**, so the
  kill branch does **not** fire.
- **Continue** requires the CI **lower bound above +1%**. It is **−0.490%**, so
  the continue branch does **not** fire either.

Neither outcome applies. The track stays **open and undecided**, not killed. The
CI width is 1.694pp; halving it needs roughly four times the current fixture
count, about 300 fixtures against the 74 measured, so the checkpoint cannot
resolve on the present sample. No threshold is changed in response to the
corrected number.

### Unchanged

The gate, the +1% band, the 21-day checkpoint, the 80% coverage precondition,
the credit budget, the scan set, the dedup rule, and the close-capture window.
Only the join changed. No live money.

## Kalshi lab: no reliable edge — frozen (2026-12-16)

The terminal date was 2026-11-19. The primary gate never fired, and by the
cutoff it was already significantly negative, not merely undecided. The lab
ran on past the date because nothing enforced it; that lapse is recorded here
rather than hidden.

### Result at the terminal date (settled_at <= 2026-11-19, n=843)

| gate | events | mean net edge | CI95 | status |
|---|---:|---:|---|---|
| primary: underdog | 416 | -4.75% | [-6.73%, -2.77%] | rejected |
| control: favorite | 95 | -6.09% | [-8.28%, -3.90%] | FIRED |

The pre-registered decision applies: **declare no reliable edge and freeze.**

### Result at the freeze (2026-12-16, n=1,300 settled)

| | |
|---|---:|
| settled / open | 1,300 / 6 |
| bankroll | 1,347.92 |
| realized P&L | -45.81 |
| ROI | -3.5% |
| CLV (valid n=1,298, invalid 0) | -0.3 pp |
| CLV CI95 (event-clustered, 823 events) | [-0.6, -0.2] pp |
| net edge ratio of means / median | -5.4% / -6.2% |

| gate | events | mean | CI95 | status |
|---|---:|---:|---|---|
| primary: underdog | 721 | -5.7% | [-6.9%, -4.5%] | **FAILED** |
| control: favorite | 223 | -5.6% | [-6.6%, -4.6%] | FIRED |
| skill: model vs market | 987 | +0.0131 | [+0.0080, +0.0182] | NO SKILL |

The underdog sleeve went from +9.4% (143 events, late October) to -5.7% (721
events). Both sides of the market lose the same ~5.6%: the toll is fee plus
spread, not the picks. The underdog edge was noise.

The report's primary gate status is now two-sided: FIRED when the lower bound
is above zero, **FAILED** when the upper bound is below zero, "not fired"
otherwise. "Not fired" was hiding a significant loss.

Between the terminal date and the freeze, 457 settlement rows and -12.73 of
P&L accumulated after the decision was due. `data/PAUSE_BETTING` is set so the
Kalshi scan stops while settlement, close capture, and reporting continue. The
value-bet track is unaffected and keeps scanning.

## Amendment 2026-12-16 — the candidate-level CLV was inverted

`candidate_clv()` computed `clv_price = close / entry - 1`. The pre-registered
definition (2026-11-05, "Unibet's entry price over Unibet's own closing price")
is `entry / close - 1`, which is what `report()` has always used. The two are
reciprocals: on the same 30 value bets their correlation is **-0.92**.

Proof the registered orientation is the right one: a bet at 1.90 whose price
closes at 1.80 took the better side. `entry / close - 1` is +5.6%, and
`p_close - p_entry` is positive too; `close / entry - 1` is -5.3%. It is the
expected value per unit staked given the closing line is the true probability.

### Corrected result on the gate metric (event-clustered, n=1,209 rows, 367 events)

| subset | rows | events | mean clv_price | CI95 |
|---|---:|---:|---:|---|
| all candidates | 1,209 | 367 | **+0.667%** | **[+0.174%, +1.159%]** |
| value-flagged | 30 | 30 | **+6.90%** | [+2.07%, +11.74%] |
| non-value | 1,179 | 367 | +0.48% | [+0.004%, +0.957%] |

Coverage precondition: 1,209 / 1,227 eligible = **98.5%** >= 80%.

### Gate outcome

The Nov 11 checkpoint rule: kill when the CI upper bound is below +1%,
continue when the lower bound is above +1%. The corrected CI **straddles +1%**
([+0.174%, +1.159%]), so **neither outcome applies** - the track is open and
undecided, **not killed**. Before the fix the inverted CI [-0.412%, +0.356%]
fell entirely below +1% and read as a kill.

The 2026-11-22 amendment's candidate-level numbers were computed with the
inverted formula and are superseded by the table above. The gate, the +1% band,
the coverage precondition, the scan set, and the credit budget are unchanged.

`report()` was already on the registered orientation: 34 value closes, +7.49%
CI [+2.69%, +12.30]; realised yield 40 settled (14W/26L) **+63.2%** CI
[-13.0%, +139.4] - very wide, as a 40-bet sample must be. 417 credits remain.

## Lab closed (2026-12-17)

Both tracks are closed. No live money was ever used and the automation is
unloaded. This section is the final state of the record.

### Value-bet track — closed, not pursued

The track was open and undecided at the last checkpoint. It is closed now by
decision, not by a kill branch.

- Coverage precondition: 1,209 matched / 1,227 eligible = **98.5%** (>= 80%).
- Candidate-level `clv_price` (pre-registered orientation, event-clustered,
  367 events): **+0.667%**, CI95 **[+0.174%, +1.159%]** -> straddles +1% ->
  neither kill nor continue.
- Value-selected subset: 30 matched rows, +6.90% CI [+2.07%, +11.74%]; the
  report view has 34 closes, +7.49% CI [+2.69%, +12.30%].
- Realised yield: 40 settled (14W / 26L), **+63.2%**, CI95 [-13.0%, +139.4%].

Why close rather than wait:

- The historical replay of the same rule (2026-11-11 amendment, 62,870
  matches, 17 divisions, 2015-16 to 2026-27) is indistinguishable from zero and
  its price CLV is negative in every measurable book. Unibet BE is a competent
  book (measured Jupiler margin 1.11% per side), so there is no soft side to
  exploit in 1X2.
- The live value-selected result rests on n=30 and a yield CI that spans zero.
  It is not evidence strong enough to overturn that prior.
- Continuing costs Odds API credits and time for an edge whose prior is
  already negative. The track is closed on that basis; no threshold is changed.

The value-bet rules, margin table, and 21-day gate remain documented above for
anyone who wants to re-open the track with a fresh, larger sample.

### Kalshi lab — frozen 2026-12-16

| | |
|---|---:|
| settled / open | 1,300 / 6 |
| bankroll | 1,347.92 |
| realized P&L | -45.81 |
| ROI | -3.5% |
| CLV (valid n=1,298, invalid 0) | -0.3 pp |
| CLV CI95 (event-clustered, 823 events) | [-0.6, -0.2] pp |
| net edge ratio of means / median | -5.4% / -6.2% |

Gates: primary underdog **FAILED** (-5.7%, CI [-6.9%, -4.5%]); favorite
control -5.6% (CI [-6.6%, -4.6%]); model skill **NO SKILL** (paired Brier
+0.0131, CI [+0.0080, +0.0182]).

### What was tested and what it cost

| route | evidence | verdict |
|---|---|---|
| Kalshi model sleeves (tennis, NBA, soccer, UFC) | 1,300 settled paper bets; CLV-CI and skill gate | no edge; frozen |
| Seven predictive routes (football 1X2, totals, Asian handicap, lineup-aware player model, breadth divisions, tennis) | ~60k matches per route, walk-forward | falsified; closing price already contains the information |
| Value betting soft book vs sharp (Unibet vs Pinnacle) | 62,870-match historical replay; 1,209 live candidate closes | historical replay ~zero; live undecided; closed |

The Kalshi laboratory result: the underdog sleeve went from +9.4% (143 events,
late October) to -5.7% (721 events). Both sides of the market lose the same
~5.6%: the toll is fee plus spread, not the picks.

### Final state of the machine

- `data/PAUSE_BETTING` is set; the Kalshi scan is stopped.
- The four launchd agents (`com.paperbetlab.cycle`, `.model`, `.dashboard`,
  `.alert`) are unloaded and their plists removed from
  `~/Library/LaunchAgents/`. The installer remains at
  `scripts/install_launchd_automation.sh` if the lab is ever re-opened.
- No processes are running. No further bets, scans, or API credits are spent.

### What would re-open it

Nothing in this record supports re-opening the same routes. A future attempt
should start from a fresh pre-registration, a fresh holdout, and an expectation
that the closing price is the benchmark, not the model.
