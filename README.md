# Paper Bet Lab

An unattended, paper-only sports trading experiment.

The lab watches Kalshi match-winner markets, compares frozen public-data
models against market prices, records hypothetical €1 bets, captures closing
prices, settles from Kalshi results, and publishes CLV/ROI reports.

**No real money. No betting account. No deposits.** The entire bankroll is
simulated.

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
`PREREGISTRATION.md`: favorites were retired on a pooled CLV rule, the v2 arms
on a failed backtest entry gate, and `nba_model`/`soccer_model` on the paired
Brier skill gate (the model is significantly worse than the market there).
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
paperlab audit-closes          # flag closes captured at/after event start
paperlab audit-closes --fix    # clear and re-fetch them from Kalshi candles
paperlab validate-clv          # closing line vs entry line calibration
paperlab coverage              # per-sport prediction coverage and last gaps
```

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
- `sports`: enabled sports, Kalshi series, ESPN paths, and optional per-sport
  liquidity overrides.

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
6. Capture the closing mid 45 minutes before the start.
7. Settle from Kalshi's market result.

No parlays, no live betting, no chasing.

## Reports and dashboard

`paperlab report` writes:

- `reports/latest.html` — bankroll, per-sleeve table, CLV, ROI, calibration.
- `reports/latest.md` — concise summary.
- `reports/daily/YYYY-MM-DD.md`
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
  --repo user/paper-bet-lab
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
