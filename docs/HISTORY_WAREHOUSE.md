# Historical stats warehouse

Multi-season reference data for every league, loaded automatically by the
scheduled odds pull (`history_warehouse.py`, step 7 in `jobs/pull.py`).
Free sources only, zero Odds API credits, no new SQL: rows land in the
existing `props_game_results` / `props_player_game_logs` tables with a
`history_*` source tag, next to the 5-week ESPN backfill rows.

**Reference/training data only.** Live pick probabilities do not read
this warehouse. A history-trained challenger must first beat both the
current model and the market in the walk-forward harness
(`history_backtest.py`) before anything ships.

## What loads, from where

| League | Seasons | Source | IDs |
|---|---|---|---|
| NBA | 2018-19 … 2025-26 (8) | SportsDataverse ESPN player/team box season files | ESPN game + athlete |
| NHL | 2018-19 … 2025-26 (8) | SportsDataverse (fastRhockey) skater/goalie/team box + schedule files | NHL league (`nhl:<game_id>`) |
| NFL | 2018 … 2025 (8) | nflverse weekly player stats + games file (CC-BY 4.0) | ESPN event when present, GSIS player |
| NCAAF | 2018 … 2025 (8) | SportsDataverse ESPN player/team box + schedule files | ESPN game + athlete |
| NCAAB | 2020-21 … 2025-26 (6) | SportsDataverse ESPN player/team box season files | ESPN game + athlete |
| MLB | 2019 … 2026 (8) | MLB Stats API schedule + per-game box scores | `mlb:<gamePk>`, `mlbam:<person id>` |

Basketball/hockey seasons are named by ending year in the source files.
Only completed seasons load; the rolling 5-week refresh owns the current
season. MoneyPuck is not used here (its downloads are non-commercial
with credit; the existing MoneyPuck seed upload stays as-is) — NHL xG
aggregates are a possible later layer. Statcast pitch-level data is
deliberately not stored; MLB rows are box-score aggregates per
player-game.

## How it fills

Each pull spends up to `HISTORY_BUDGET_MIN` minutes (default 5) on the
next unfinished league-season, most recent season of every league
first. MLB chunks by month (box scores are per game); big season files
resume by row offset. Progress, per-season accuracy reports, and failure
counts live in `props_settings` (`history_warehouse_v1` marker,
`history_warehouse` status). Upserts are idempotent on the natural keys,
so re-running a chunk changes no counts. A failed unit is logged and
retried next pull; it never fails the odds pull.

The app banner shows plain-English coverage, e.g.
“History warehouse: NBA 3/8 seasons · NHL 2/8 seasons · … · loading a
piece each auto-pull”, plus any season the accuracy gate flagged.

## Accuracy gate (per league-season)

Every season is validated before it counts as training-grade
(`validate_season` in `history_warehouse.py`):

- game count inside the expected range (COVID-shortened seasons have
  their own ranges);
- zero duplicate natural keys after de-duplication (source duplicates
  are counted in the report, never hidden);
- blank player-id rows counted and excluded (name-only rows are not
  training-grade);
- at least 99% of player rows join to a game row;
- player stat sums reconcile to the final score per team-game
  (points/goals/runs; the NHL shootout winner goal is a known +1
  exception, counted separately);
- sanity ranges: minutes/time-on-ice caps with overtime allowance, no
  negative counting stats (yardage and plus/minus may be negative),
  dates inside the season window, no future-dated completed games.

A season that fails is still stored, but flagged
not-training-grade in the status line and excluded from training views
until fixed. Spot-checks against ESPN's summary endpoint (final score
must match exactly) are available for the ESPN-id leagues:

```
python history_warehouse.py NBA:2026 --spot-check 5
```

That command downloads the season file and prints the accuracy report;
it writes nothing. MLB takes a month unit: `MLB:2026:04`.

## Model accuracy gate

`history_backtest.py` is the walk-forward harness: expanding-window,
time-ordered folds snapped to game boundaries, feature-cutoff leakage
rows dropped and counted, blend weight learned on the train block only.
It compares current model vs market alone vs history-trained challenger
vs blend on log loss, Brier, and calibration error, overall and per
league/market. Promotion requires beating both current and market out of
sample with calibration no worse, over at least 200 test rows (under
that, the report says “not meaningful” instead of declaring a winner).
No accuracy improvement is claimed until that out-of-sample result
exists.

## Known gaps

- No historical odds in this build (game lines or props). That is a
  separate, mostly paid layer; the app's own captured opening/closing
  lines keep accumulating.
- NCAAF player rows have no position (the source file omits it) and
  include FCS opponents from the schedule file.
- NCAAB covers Division I box scores as published; a handful of
  team-games per season fail points reconciliation in the source
  (counted as exceptions, under the 2% gate).
- MLB postseason loads with the regular season (game types R/F/D/L/W);
  spring training and exhibitions are excluded.
- Storage: roughly 2–3M player-game rows across all seasons. Watch the
  Supabase database size as it fills; the status line's per-league
  counts are the check.

## Shadow trainer (learns as chunks land)

Justin chose Dec 16, 2026 not to wait for the full fill: `shadow_trainer.py`
(step 8 in `jobs/pull.py`, after the warehouse step) refits a challenger
per league whenever a new training-grade season lands, from whatever
history is loaded so far. Most recent seasons load first, so the most
useful training data arrives earliest; the current season stays owned by
the rolling refresh. A fingerprint of each league's loaded seasons lives
in `props_settings` (`shadow_trainer_v1`), so unchanged data does no
work, and at most one league refits per pull inside a bounded budget
(`SHADOW_BUDGET_MIN`, default 4 minutes). Zero Odds API credits, never
fatal to the pull, no new SQL.

Challengers are principled and point-in-time only:

- **Team model** — recency-weighted attack/defense ratings plus home
  edge, fitted on final scores, with margin/total dispersion and
  correlation from residuals. Moneyline, spread, game total, and team
  total all come from that one score distribution.
- **Player model** — opportunity first (minutes, time on ice,
  attempts/carries/targets, plate appearances/batters faced), then
  per-opportunity production shrunk toward the league prior by sample
  size, with fitted dispersion per stat. Covers the main prop markets
  per league (points/rebounds/assists/3PM and combos, shots on goal,
  pass/rush/rec yards, hits/total bases/strikeouts, and similar).

Shadow scoring runs two ways, both graded automatically:

1. **Historical walk-forward** — once a league has two or more
   training-grade seasons, the newest season is scored by a model
   trained only on the older ones. Player stats are tested against a
   synthetic line at the prior projection; that is a distribution
   calibration test, explicitly not a market test, and it can never
   pass the promotion gate by itself.
2. **Live shadow picks** — upcoming highlighted picks get a challenger
   probability stored beside (never replacing) the live one. When the
   pick grades, the shadow row grades with it, and log loss / Brier /
   calibration accumulate against the current model and market no-vig.

**Promotion gate is unchanged** (`history_backtest.py`): a challenger
must beat both the current model and the market out of sample over
200+ graded test rows per league/market, calibration no worse. Below
that the status says the sample is not meaningful yet, with its size.
No live pick probability, gate, sizing, or alert reads shadow output;
even a passed gate only earns a recommendation to Justin.

The app banner shows it in plain English, e.g. “Shadow trainer: NBA
learning from 3 seasons, 412 shadow picks graded · shadow only, live
picks unchanged until a challenger beats the current model and the
market over 200+ graded shadow picks”.
