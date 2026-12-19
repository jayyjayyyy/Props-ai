# MLB sim (bsim/mlb.py), Dec 19 2026

A full-game simulator for baseball, one plate appearance at a time, built to give MLB the same
kind of player-by-player sim the NBA, NHL and NFL props already have. It is not connected to
the live board yet (see "Not done yet" at the end).

## How it plays a game

- **Each plate appearance.** The batter's chance of each outcome (strikeout, walk, hit by pitch,
  single, double, triple, home run, reached on an error, out in play) comes from his rates, the
  pitcher's and the league's with the odds-ratio (log5) rule, adjusted for platoon (batter side
  against pitcher hand), the park and home field. Rates are weighted by age (a game 240 days old
  counts half, last season's counts 0.6 on top) and pulled toward the league by a set number of
  plate appearances per outcome.
- **The runners.** After each outcome the runners move the way they really did for that outcome,
  base state and number of outs, drawn from 549,224 plate appearances of Retrosheet play-by-play
  (2024-2026): double plays, sacrifice flies, first to third on a single, runners thrown out. Steals,
  wild pitches, passed balls and pickoffs happen between plate appearances as often as they do in
  each base state. RBI come with the play.
- **Pitchers.** The starter faces batters up to his own usual number for the night (from his
  starts, a 22-batter start for a pitcher with few), with about 1 start in 14 ending early and a
  hook after a five-run outing in 40% of runs. The team's bullpen (its relievers' last 45 days)
  pitches the rest.
- **The game.** Nine innings, no bottom of the ninth when the home team leads, walk-offs, extra
  innings with a runner on second, and a coin flip if still tied after twelve. A starting batter
  is replaced late in 20% of games, so his plate appearances drop to the real 4.0.
- **This season's run level.** League rates so far this season are compared with the tables'
  and, as the season fills in, last season's games and the league prior are moved onto this
  season's footing (2026 had more walks than 2024-25).

Out of every run: each batter's hits, total bases, home runs, runs, RBI, hits + runs + RBI,
walks and strikeouts; each starter's strikeouts, outs, hits, walks, runs and batters faced; each
team's runs, its runs in the first five innings and in the first inning.

## Data

Retrosheet event files (https://github.com/chadwickbureau/retrosheet) through Chadwick:
`cwevent` for the league tables (`scripts/mlb_fit_tables.py` writes `bsim/mlb_tables.json`),
`cwdaily` and `cwgame` for the walk-forward (`scripts/mlb_walkforward.py`). Players are built
from per-game box lines only (plate appearances, at-bats, hits, doubles, triples, home runs,
walks, strikeouts, hit by pitch; batters faced and the same for pitchers), the fields a live
game log carries.

## Walk-forward

Every 8th day of the season, players rebuilt from games before that date only, each game played
3,000 times with its real lineups and starters. League tables fitted on earlier seasons only
(2024 for the 2025 test, 2024-25 for the 2026 test).

| | 2025: sim / actual | 2026: sim / actual |
|---|---|---|
| Games | 256 | 270 |
| Team runs, both sides | 8.87 / 8.74 | 8.96 / 8.95 |
| Game total: sim spread / its miss | 4.24 / 4.39 | 4.27 / 4.55 |
| Home team wins | 0.542 / 0.500 | 0.545 / 0.548 |
| Batter plate appearances | 3.95 / 4.01 | 3.97 / 4.01 |
| Hits Over 0.5: said / went | 0.609 / 0.610 | 0.605 / 0.603 |
| Total bases Over 1.5 | 0.350 / 0.355 | 0.348 / 0.347 |
| Home run | 0.115 / 0.113 | 0.115 / 0.114 |
| Hits + runs + RBI Over 1.5 | 0.457 / 0.455 | 0.457 / 0.447 |
| Starter strikeouts (average) | 4.81 / 4.96 | 4.75 / 4.74 |
| Starter outs (average) | 15.53 / 15.32 | 15.36 / 15.29 |

Against the app's current MLB stats model (model.model_prob on each player's own earlier games,
same players and lines; Brier, lower is better):

| | 2025: stats model / sim | 2026: stats model / sim |
|---|---|---|
| Hits Over 0.5 | 0.2420 / 0.2351 | 0.2434 / 0.2373 |
| Hits Over 1.5 | 0.1716 / 0.1693 | 0.1686 / 0.1667 |
| Total bases Over 1.5 | 0.2324 / 0.2269 | 0.2301 / 0.2236 |
| Starter strikeouts | 0.2544 / 0.2467 | 0.2503 / 0.2472 |

The sim is better on every one in both seasons. Starter strikeouts per start: correlation with
what happened 0.452 for the sim against 0.427 for his season average.

Found and fixed while testing: the plain odds ratio flattened starters' strikeout differences
(actual strikeouts rose 1.4 for each 1 the sim predicted); a power of 1.6 on the pitcher's
strikeout rate against the league's takes that to 1.05 (`pPow`). Park factors compare each
park with the same team's road games, so the home team's own hitters and pitchers cancel out;
they lowered the game-total CRPS in 2025 from 2.501 to 2.457.

Still off: walks run a little high for starters in 2025 (1.71 against 1.57), and the starter's
batters faced runs a little high in 2025 and low in 2026. The two seasons disagree, so only half
of each fix is in (`lvl`, `spLvl`).

## Second pass (same day)

- **Memory:** a game's weight now halves every 240 days instead of 120. On the same walk-forward
  this was better or level on nearly everything in both seasons (starter strikeouts CRPS 1.318 to
  1.308 and 1.248 to 1.239; game totals 2.464 to 2.460 and 2.536 to 2.532). 60 and 400 days, and
  last season's games at 0.3 or 0.9, were no better.
- **Shrink:** pulling batters' and pitchers' rates toward the league twice as hard or half as hard
  moved every score by under 0.0005, so the settings stay.
- **Temperature:** within the same park, home runs per plate appearance ran 0.79x in the 50s and
  1.20x in the 90s against the 70s (2024-26). A home-run adjustment for the night's temperature
  (`tempHR`, per degree from the park's own average, `parkTemp` in the tables) helped 2025 game
  totals (CRPS 2.461 to 2.456) and hurt 2026 (2.528 to 2.536), with home-run props level, so it
  is off. The live app will need each night's temperature and roof for it anyway.

## Game lines: sim against the board's team model

The board prices MLB moneylines and totals with the team model (teams.py: recency-weighted run
margins with schedule strength, regressed, plus the starters' ERA). Replayed on the same
walk-forward games (starter ERA from runs allowed):

| | 2025: team model / sim | 2026: team model / sim |
|---|---|---|
| Home win, Brier | 0.2425 / 0.2496 | 0.2434 / 0.2424 |
| Over 8.5, Brier | 0.2436 / 0.2407 | 0.2478 / 0.2484 |
| Total, miss (runs) | 4.43 / 4.41 | 4.50 / 4.55 |

About even, each ahead in places, so the sim is not a clear gain on game lines; its value is
the player props. A 50/50 mix of the two on the moneyline sat between them.

## Not done yet

The live app does not call this sim. Its MLB props still come from the stats model and the light
game sim. To connect it, the app needs each night's lineups and probable starters and the season's
box lines for every player in them. ESPN's MLB box scores are the likely source, but their field
names cannot be checked from here and there are no MLB games until spring training. The plan: once
spring games are captured (props_player_game_logs fills from finals), map those fields to the
inputs above, run this walk-forward on the captured lines, then add MLB to `engine.prop_checks`
(Hits, Total Bases, Strikeouts) and the Sim tab.
