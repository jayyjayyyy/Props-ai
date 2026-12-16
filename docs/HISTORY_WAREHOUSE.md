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
