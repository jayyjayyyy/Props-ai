# Full-roster sim: level and spread (Dec 18 2026)

The full-roster sims (`bsim/`) price every player prop on the board. Both the NBA and the
NHL sim were low on every counting stat. The cause was the same in both, and it was not in
the per-minute rates.

## How it was measured

`scripts/sim_walkforward.py`. For each test date the sim is rebuilt from games before that
date, every game that day is simulated, and each player who played is scored against his
box score. Public sportsdataverse files, seasons 2025-26 and 2026-27 (to Dec 16).

- NBA: 477 games, 6,715 player-games (players averaging 18+ minutes). 163 games were used
  to choose settings; the other 314 (the rest of 2025-26 and all of 2026-27) were not.
- NHL: 245 games, 7,400 skater-games (12+ minutes of ice time). 108 to choose, 137 held out.

"Said over / went over" is the sim's chance that a player beats his own season average,
against how often he did. No market lines are involved, so this is the sim alone.

The live record agrees with it: on the Dec 13-17 boards the sim's median sat 10-15% under
the books' line on all five NBA stats (points 12.1 vs 13.6), and its raw Over chance
averaged 42-43% on lines that went over 47% of the time.

## What was wrong

**NBA: minutes went to players who did not play.** The sim shared 240 minutes among
everyone on the active list. A bench player's minutes are his average in the games he got
into, so a nine-minute man who sits half the time was handed nine minutes every night.
On average 12.2 players were listed and 10.6 played; about 14 minutes a team went to
players who never checked in. The real rotation came out 4.7% short of minutes. Per-minute
rates were right to within 2%.

**NHL: shots went to skaters who did not dress.** The sim listed the 18 skaters with the
most ice time and gave each a full night. About one of the 18 did not dress, even with
known injuries removed, and his share of the team's shots came out of everyone else's.

**NBA: minutes were far too certain.** A rotation player's actual minutes fell outside the
sim's middle 80% in 40% of games. The spread that belonged to minutes was sitting in the
per-minute draws instead, on a curve that leans right. Real scoring has more bad nights and
fewer huge ones than that curve drew, which is why the median was low even where the
average was right.

## What changed

- `nba.play_rate` / `rot`: each bench player gets a play rate from his team's last 10
  games (regulars at 20+ minutes: always in). Expected minutes count him for the share of
  nights he plays, and in each run he either plays or sits and the others share his
  minutes. His own numbers are for the nights he plays, as books settle them.
- `nhl.dress_rate` / `dress`: the same for skaters, with 20 listed so that about 18 dress.
  Skaters who dress play their own ice time (the position totals are no longer stretched
  to fit a short list).
- Listed players take 98.5% of minutes, points and shots; call-ups not on the list take
  the rest. Team scores, goalie saves and totals are unchanged.
- NBA minutes on a bell curve, wider (see the second pass for the final spread). Per-minute
  draws 1.5x tighter. A player's own scoring night is a bell curve (k 11) in place of a
  right-leaning one (k 6.1). `nba.OLD_SHAPE` keeps the earlier settings for side-by-side
  replays.

## Second pass: who gets the minutes, and the shape

Run on the same games after the level was fixed. The 314 held-out NBA games and 137
held-out NHL games were not used for any choice here either.

- **Short-handed teams (NBA).** The sim gave an absent player's minutes to teammates at his
  position and then stretched everyone alike. The box scores say otherwise: starters play
  their own minutes however short the team is (0.96-1.02 of their average), 20-28 minute
  players take about half a share of the extra, and the bench takes two to three shares
  and gets into more games. `nba.fill_minutes` does that (`elastic`, `prLift`), and the
  position handout is off (`outShare` 0). This was the largest single gain: minutes error
  per player 4.93 -> 4.43.
- **Minutes miss by minutes, not by percent (NBA).** The miss is about 6.3 minutes for a
  34-minute starter and for an 8-minute reserve alike. `minAbs` 5.2 replaces one percentage
  for everyone, which was too wide for starters and far too narrow for the bench.
- **Scoring nights lean toward bad ones (NBA).** `ptsLean` 0.2.
- **Shot nights are much tighter than drawn (NHL).** `sogK` 6 -> 30. Ice-time spread
  `toiSd` 0.10 -> 0.13. `nhl.OLD_SHAPE` replays the earlier set.
- Checked and unchanged: how much recent games count for rates (0.2-0.35 is best, 0.35 in
  use), the pull toward the position average, and how many games set a player's minutes
  (10, newest counting most). Each was already at its best value.

## Results

NBA, all 477 games. "Before" is the sim as it was, "first" is the level fix, "now" adds the
second pass.

| Stat | Level vs actual | Said over (before / first / now) | Went over | Brier | CRPS |
|---|---|---|---|---|---|
| Points | -1.9% / +0.3% / -0.4% | 0.446 / 0.475 / 0.488 | 0.493 | 0.2449 / 0.2431 / 0.2390 | 3.676 / 3.644 / 3.568 |
| Rebounds | -3.3% / +1.3% / +1.1% | 0.433 / 0.463 / 0.465 | 0.470 | 0.2474 / 0.2465 / 0.2414 | 1.422 / 1.420 / 1.388 |
| Assists | -6.2% / -1.9% / -2.0% | 0.428 / 0.452 / 0.453 | 0.469 | 0.2437 / 0.2419 / 0.2390 | 1.074 / 1.067 / 1.055 |
| Threes | -6.5% / -1.7% / -2.3% | 0.364 / 0.388 / 0.387 | 0.403 | 0.2222 / 0.2205 / 0.2189 | 0.701 / 0.695 / 0.691 |
| Pts+Reb+Ast | -2.8% / +0.2% / -0.3% | 0.452 / 0.486 / 0.494 | 0.501 | 0.2460 / 0.2428 / 0.2363 | 4.706 / 4.663 / 4.508 |

- Minutes error per player: 5.11 / 4.95 / 4.43. Outside the sim's middle 80%: 49% / 21% / 20%.
- Pts+Reb+Ast error per player: 6.57 / 6.56 / 6.34 points.
- Points beat the sim's median 55.7% / 52.0% / 50.4% of the time.

The 314 held-out games alone, before -> now: points Brier 0.2448 -> 0.2398 and said over
0.446 -> 0.489 against 0.499; Pts+Reb+Ast Brier 0.2463 -> 0.2370, CRPS 4.737 -> 4.560;
rebounds Brier 0.2452 -> 0.2407; assists 0.2447 -> 0.2399; threes 0.2223 -> 0.2190.
Every stat improved there on both scores.

NHL, all 245 games (before / first / now):

| Stat | Level vs actual | Said over | Went over | Brier | CRPS |
|---|---|---|---|---|---|
| Shots on goal | -5.4% / +0.2% / +0.2% | 0.399 / 0.421 / 0.436 | 0.445 | 0.2393 / 0.2374 / 0.2371 | 0.735 / 0.731 / 0.727 |
| Goals | -5.7% / +0.3% / +0.4% | 0.157 / 0.166 / 0.168 | 0.173 | 0.1327 / 0.1324 / 0.1324 | 0.152 / 0.152 / 0.152 |
| Assists | -5.2% / +2.0% / +2.0% | 0.256 / 0.271 / 0.271 | 0.269 | 0.1876 / 0.1875 / 0.1876 | 0.242 / 0.242 / 0.242 |
| Points | -5.4% / +1.4% / +1.4% | 0.365 / 0.383 / 0.385 | 0.389 | 0.2175 / 0.2168 / 0.2169 | 0.330 / 0.329 / 0.329 |

Ice time outside the sim's middle 80%: 30% / 29% / 19%. For the NHL the level is fixed but
the scores barely moved outside shots on goal: goals, assists and points are rare events
and most of their error is chance.

## What is still off

- NBA assists and threes run about 2% low and their Over chance 1.6 points low. The
  per-minute rates for those two are 2-4% under what players produce; the cause was not
  found.
- Stat-by-stat level still moves 2-3% between samples (NBA rebounds +2.8% on the held-out
  games, -2% on the others; NHL assists +3.9% held out, 0% on the rest).
- What remains is mostly chance. A rotation player's points miss by 5.0 a game with the
  average right to half a percent; the books' own lines missed by 4.9 on the Dec 13-17
  boards. Minutes are the largest part that could still be predicted (4.4 a game), and
  what would help there is news the box scores do not hold: confirmed starters and
  minutes limits.
- The NFL sim was not tested: four graded games is not enough, and it shares snaps
  differently.

## NBA game totals (team model)

The game sim's total comes from `teams.py`, not the roster sim. On the 31 graded NBA games
of Dec 13-17 with the model's working saved:

| | Minus the books' line | Miss per game |
|---|---|---|
| Model as shipped | -0.4 | 11.2 |
| Without the players-out cut | +0.8 | 10.8 |
| The books' line | 0 | 10.7 |

The model took half of each missing player's value off the total (1.2 points a game on
average, 24 of 31 games). That is what made its Over chance read 48% on full-game totals.
In the 11 games with the biggest cuts it sat 0.8 under the line and the games finished 8.5
over. Replacements take the shots, the opponent scores more easily, and recent results
already hold any absence that is not new; the roster sim reached the same conclusion over
two seasons (`injF` 0). For the NBA the cut now comes off the margin only
(`teams.OUT_TOTAL_SHARE`). Other sports are unchanged.

The share of an NBA game's points in the first quarter and first half was right as it was
(25.1% and 50.1% over 4,093 games). The share of the margin was not, and neither were the
shares in other sports: see "Halves, quarters and periods" below.

Not settled by this: those 38 games ran 2.8 points over the books' own lines (23 Overs).
That is one week, and the books missed it too.

## Halves, quarters and periods

The team model and the light sim projected a full game and took one share of it for every
sport: half for a first half, a quarter for a first quarter, a third for a first period, for
the total and the margin alike. `scripts/period_shares.py` measures the real shares from
period scores (NBA 4,093 games and NCAAB 20,916 over four seasons, NFL 1,025; NHL 274 and
NCAAF 126 from this season's warehouse). They now live per sport in `bsim/periods.py`.

| | Share of the total: was | measured | Share of the margin: was | measured |
|---|---|---|---|---|
| NBA first half | 50% | 50.1% | 50% | 59% (57% used) |
| NBA first quarter | 25% | 25.1% | 25% | 31% (30% used) |
| NCAAB first half | 50% | 47.1% | 50% | 55% |
| NFL first half | 50% | 50.2% | 50% | 60% |
| NFL first quarter | 25% | 19.5% | 25% | 22% |
| NCAAF first half | 50% | 51.5% (51% used) | 50% | 58% used |
| NHL first period | 33.3% | 30.1% (30.5% used) | | |

What that did to a number: a 148-point college game had a 74.0 first half where the games
play 69.6; a 45-point NFL game had an 11.3 first quarter where they play 8.8; a 10-point NBA
favourite was 5.0 ahead at the half where teams that good are 5.7 ahead. The spread of the
period margin was also too narrow (66% of the game's for a half; measured 79% NBA, 76% NCAAB
and NFL), which made the model too sure whenever it disagreed with a first-half spread. Shares
were steady season to season (NCAAB first half 47.0-47.3% in each of four seasons).

The books' own period lines agree: on the graded boards their NCAAB first-half total was
47.4% of their game total, their NFL first-quarter total 19.3%, their NBA first-half spread
54% and first-quarter spread 29% of the game spread.

An NHL first period is now a count. Over 1.5 needs two goals: the bell curve around a third
of the game said 68%, the 274 games say 58.4%, a Poisson count at 30.5% says 57%.

On the 496 graded period bets (65 games; too few to score on results alone) the model's
distance from the books' no-vig chance fell from 8.6 to 6.6 points: NHL first-period totals
13.5 to 2.7, NFL first-quarter totals 15.2 to 6.3, NBA first-quarter spreads 5.5 to 4.0.
NBA first-half and first-quarter totals did not move (their share was already right); what
is left there is the model's game total itself sitting about 4 points from the books' line.

## Third pass: assists and threes, newer games count more

NBA assists and threes were still about 2% low. Two causes, each measured before the fix:

- Short-handed teams. Points were already rescaled to the team's projection, so the players
  left score more when teammates sit. Assists and threes were not. With the team's minutes
  10% or more above normal, assists per minute ran 3.4% over the sim and threes 6.2%. Both now
  take half of the lift points take (`astUp`, `fg3Up` 0.5; the full lift overshot).
- Stale rates. A player's rate was 65% whole season and 35% last ten games. Over 19,575
  player-games, weighting every game by age (half weight 20 games back, `RATE_HALF`) predicted
  the next game better on all four stats, in both seasons and early or late in the season.

Same 477 games as above, before and after this pass:

| | Level | Over chance (went) | Brier | CRPS |
|---|---|---|---|---|
| Points | -0.4% / -0.4% | 0.488 / 0.488 (0.493) | 0.2390 / 0.2390 | 3.568 / 3.566 |
| Rebounds | +1.1% / +1.2% | 0.465 / 0.465 (0.470) | 0.2414 / 0.2414 | 1.388 / 1.388 |
| Assists | -2.0% / -0.9% | 0.453 / 0.460 (0.469) | 0.2390 / 0.2384 | 1.055 / 1.051 |
| Threes | -2.3% / -1.2% | 0.387 / 0.391 (0.403) | 0.2189 / 0.2181 | 0.691 / 0.690 |
| Pts+Reb+Ast | -0.3% / -0.2% | 0.494 / 0.496 (0.501) | 0.2363 / 0.2363 | 4.508 / 4.507 |

Assists and threes improved in both seasons; the rest is unchanged within run-to-run noise.

Seen and left: a player's points and threes per minute run about 10% low on nights he plays
under 80% of his minutes and 7% high on nights he plays 20% over (rebounds and assists do
not). The sim draws minutes and the scoring night separately. Tying them was tried next and did
not help (see the end of the NFL section).

## NFL: the listed players are not the whole offence

The NFL sim had never been checked against results. `scripts/nfl_walkforward.py` does it the
same way as the NBA and NHL checks: 339 games (2025 weeks 6-18, 2026 weeks 6-15), each week
rebuilt from earlier weeks only, game-day inactives out, 5,379 player-games.

Every player stat was high. The cause is the NBA one again: a team's roster lists only players
with a role (2+ targets, 3+ carries or 8+ passes a game) and the sim gave them all of the
team's targets, carries and touchdowns. In the real games the unlisted players took 13.0% of
targets, 8.5% of carries, 13.5% of receiving touchdowns and 5% of rushing ones, and one
touchdown in ten was a return or a defensive score that no passer or receiver gets. Team
points, passing yards and completions were already right, so nothing was rescaled: the
unlisted share is set aside (`othT`, `othC`, `othTd`, `othRtd`, `defTd`) and still counts for
the quarterback. Two smaller changes: catches per target down 4% with the yards kept
(`catchScale`; receptions and completions ran ahead of yards), and a team's pass rate keeps
half its gap to the league (`prW`; lower CRPS on passing yards, completions and rushing yards).

Same players before and after (those the old sim projected for a real role):

| | Level: was / now | Actual over the sim's median: was / now | CRPS: was / now |
|---|---|---|---|
| Receptions | +26.6% / +5.6% | 0.397 / 0.493 | 1.259 / 1.189 |
| Receiving yards | +21.6% / +5.9% | 0.422 / 0.489 | 16.54 / 16.15 |
| Rushing yards | +15.9% / +6.0% | 0.414 / 0.464 | 19.87 / 19.29 |
| Carries | +11.2% / +1.8% | 0.452 / 0.521 | 3.466 / 3.413 |
| Completions | +8.0% / +3.6% | 0.433 / 0.488 | 3.795 / 3.698 |
| Passing yards | +5.7% / +4.9% | 0.519 / 0.517 | 45.08 / 44.88 |
| Passing TDs | +9.8% / -1.2% | 0.478 / 0.521 | 0.656 / 0.649 |
| Anytime TD | said 32.4% / 27.3%, went 25.8% | | Brier 0.1888 / 0.1836 |

CRPS improved in both seasons on every row but carries in 2025 (level). Game totals and
spreads do not change: against the closing lines the sim's total misses by 10.6 points a game
where the line misses by 10.3, and its Over chance averaged 50.4% with 51.3% going over.

What is left: means still run about 5% over on yards while the medians are right, because the
sim's top end is too fat (actual lands in its bottom tenth 12-16% of the time).
The biggest projections are still the most overstated (a receiver projected for 84 yards
averaged 73). Tried and dropped: scaling targets per dropback down (quarterbacks went 11% low),
pulling passing efficiency toward the league, more usage noise, more early exits.

Also tried on the NBA sim and dropped: tying a player's scoring per minute to how long he
plays that night (the pattern noted above). It made the Over chance on points worse
(0.488 to 0.479 against 0.493) with CRPS no better, with or without a tighter scoring night.

## Fourth pass: closing the remaining gap

**NFL.** Where a real result fell inside the sim's range showed the cause of the last 5%:
a listed, active player finished with nothing 14.9% of the time against about 11% in the sim,
and every other tenth of the range was level. So the fix is the missing idle days, not a
smaller projection: an active listed player now gets nothing about 1 day in 20 (7% for a
small role, 3% for a big one; `idle`) and his targets go to unlisted players, so the
quarterback's line is unchanged. The starter also leaves or is pulled more often than the sim
had it (`qbExit` 2.8% to 5.5%; he throws about 96% of his team's passes over a season), and
half as much of an absent player's share goes to his own position group (`vacPos`).

| Same players | Level: first NFL pass / now | Actual over the sim's median | In the sim's bottom tenth |
|---|---|---|---|
| Receptions | +5.6% / +1.9% | 0.493 / 0.514 | 13.2% / 10.0% |
| Receiving yards | +5.9% / +2.1% | 0.489 / 0.509 | 13.9% / 10.7% |
| Rushing yards | +6.0% / +2.4% | 0.464 / 0.485 | 11.6% / 9.2% |
| Carries | +1.8% / -1.7% | 0.521 / 0.538 | 15.6% / 12.9% |
| Completions | +3.6% / +2.2% | 0.488 / 0.502 | 15.4% / 13.8% |
| Passing yards | +4.9% / +3.1% | 0.517 / 0.541 | 11.3% / 9.7% |

CRPS is lower again on every stat (receiving yards 16.15 to 16.08, rushing yards 19.29 to
19.19, completions 3.698 to 3.684). Still off: the top quarter of projections runs 3-10% high
(a back projected for 18 carries gets 16). Squeezing every share toward the middle fixed that
level and made CRPS worse, so it is left. Passing yards cannot have both the average and the
midpoint right until the sim's top end is thinner; the setting splits the difference.
Tried and dropped here: shrinking a team's play count toward the league, and loosening the
tie between a team's score and its yards.

**NBA.** Assists and threes take three quarters of the short-handed lift instead of half
(`astUp`, `fg3Up` 0.75): assists -0.9% to -0.3%, threes -1.2% to -0.6%, Over chance 0.460 to
0.462 against 0.469 and 0.391 to 0.394 against 0.403, Brier and CRPS level or a touch better.
Rebounds run 1.2% high, more so short-handed; pulling them down the same way fixed the level
and made the Over chance and Brier worse (0.465 to 0.460 against 0.470), so they are left.

## The correction curves

Every raw sim chance goes through a curve per stat before it is shown (`dfs.CAL`: a lean, and
how much of the gap from 50% to keep). Those curves were fitted for the sims before the fix:
they lifted Overs where the old sim ran low (NBA threes, NHL shots and points) and cut them
where it ran high (NFL catches and yards). Left alone on top of the fixed sims they would
push the other way. Measured on the walk-forward games, at lines set from each player's season
average, on the lines the sim sees as close calls (35-65%), which is where book lines sit:

| | Old curve on the fixed sim | New curve |
|---|---|---|
| NHL points | 4.1 points over | 0.1 over |
| NBA blocks | 4.3 over | level |
| NHL assists | 2.7 over | level |
| NBA threes | 1.6 over | level |
| NHL shots on goal | 1.2 over | level |
| NBA points | 1.0 under | 0.1 under |
| NBA turnovers | 1.8 under | level |
| NHL blocked shots | 3.1 under | level |
| NFL receptions | 5.6 under | 0.8 under |
| NFL rush + receiving yards | 4.9 under | 0.4 under |
| NFL passing yards | 4.6 under | 1.9 under |
| NFL passing TDs | 4.4 under | 0.3 under |

Across all 26 stats the average lean on close calls goes from 1.8 points to 0.2.

How each curve was set. The lean is refit on those close calls; where the two seasons
disagree on its sign or size (most NFL stats, with 500-3,000 props each) only half of it is
taken. The slopes are the part that says how far to trust the sim when it disagrees with a
line, and season-average lines cannot answer that (a book's line knows more than a season
average), so they are not refit: each is the old slope divided by how much less extreme the
fixed sim's raw chances are on the same player, game and line (NBA 0.81-0.94, NHL and NFL
about 1). The two NFL quarterback curves kept an Under read at a third of an Over read
(0.32 against 0.65), which was worse than no curve at all on both the old and the fixed sim;
they are symmetric now. Goalie saves are unchanged (the sim's saves did not move).
`dfs.OLD_CAL` keeps the previous set. The scheduled refit from graded results still runs
on top and only uses results priced by the fixed sims.

Not checked: the slopes against real book lines for the fixed sims. That needs graded games.

## Fifth pass: NBA and NHL over/under by role

The level was right on average but not for every kind of player. On the same walk-forward
games (NBA 6,715 rotation player-games, NHL 13,183 skater-games):

**NBA.** A bench player's minutes miss by more than a starter's (actual spread 6.6 minutes for
a 12-18 minute player, 5.3 for a 33+ minute one; the sim had 5.3 and 6.2), and a starter rarely
plays far over his usual minutes. Points did the same: a 6-point scorer landed outside the
sim's middle 80% 32% of the time, a 20-point scorer 14%. Now: minutes spread by role
(`minSlope` 0.14 around 26 minutes) with a starter's high side trimmed (`minHi` 0.55); the
scoring night swings more for a small scorer and less for a big one (`ptsRole` 1.5, and
`statRole` 2.0 for rebounds, assists and threes); a big scorer's night no longer leans to bad
nights more than a small one's (`leanRole`); the team's points tilt slightly to its bigger
scorers (`ptsTilt` 0.03; 20-point scorers were 0.5 points short).

| | CRPS before / after | Over chance (went) before / after |
|---|---|---|
| Points | 3.565 / 3.540 | 0.488 / 0.487 (0.493) |
| Pts+Reb+Ast | 4.506 / 4.479 | 0.496 / 0.497 (0.501) |
| Assists | 1.051 / 1.049 | 0.462 / 0.461 (0.469) |
| Threes | 0.689 / 0.688 | 0.394 / 0.392 (0.403) |

Better in both seasons on points and Pts+Reb+Ast; rebounds, assists and threes about level.
At the season-average lines a 6-point scorer's Over is now 0.427 said, 0.437 went (was 0.449 /
0.438) and a 20-point scorer's 0.487 / 0.490 (was 0.475 / 0.488).

**NHL.** Goals, assists and points ran 7-8% high, almost all of it in bottom-six forwards and
third-pair defensemen (a sub-10-minute skater's goals +48%, assists +58%): every skater was
pulled toward the average skater of his position. He is now pulled toward skaters of his
position at his ice time (`tierPrior`: four bands each for forwards and defensemen), for shot,
goal and assist rates and for shooting percentage. That fixed the bottom of the lineup and left
the team's goals 4% high (3.14 a team-game against 3.01); `goalLvl` 0.93 takes that out of
skater goals (empty-net goals are not scaled; shots are untouched).

| | Over chance said / went: before | after | Brier before / after |
|---|---|---|---|
| Points | 0.385 / 0.369 | 0.368 / 0.369 | 0.2152 / 0.2144 |
| Goals | 0.167 / 0.160 | 0.160 / 0.160 | 0.1268 / 0.1264 |
| Assists | 0.271 / 0.259 | 0.259 / 0.259 | 0.1840 / 0.1834 |
| Shots on goal | 0.435 / 0.436 | 0.436 / 0.436 | 0.2365 / 0.2361 |

Better in both seasons on every row. Tried and dropped: raising the dress chance of skaters
who sit sometimes (they dress 87-89% of the time with injuries taken out, the sim said 60-85%;
fixing it pushed shots 2% low).

The sim generation is 3 for both (`VERSION`), and the correction curves were refit on the
new sims the same way as above (NHL goals keep a lean of -0.13: both seasons say the sim's
close calls on goals still run high).

**Real lines, Dec 12-17.** Priced again on the 1,741 NBA and 427 NHL props that were graded:

| | Went over | Books said | Old sim + old curve | Now |
|---|---|---|---|---|
| NBA | 0.479 | 0.492 | 0.455 | 0.489 |
| NHL | 0.447 | 0.450 | 0.402 | 0.411 |

NBA now sits next to the books. NHL is 3.6 points under the books on these 10 games (mostly
points and assists), which the two-season replay does not show; that is about one and a half
standard errors, so it is left to the scheduled refit, which now takes only generation-3 rows.

## Calibration curve

`dfs.CAL` was fitted on the old sim's numbers and is left as it is; its slopes were in line
with the live record. Its refit (`sim_cal`) must not learn from results graded on the old
level, so each priced row is now stamped with the sim's generation (`_meta_sim_v`,
`bsim.engine.SIM_VERSION`) and the scheduled refit skips NBA and NHL rows from the old one
(`sim_cal.current_generation`). There are no new-generation results yet, so the curve
starts collecting from the first board pulled with this code.

## Tried and dropped

- Holding each team's rebounds, assists and threes to its season total: moved levels by
  under 2% in mixed directions.
- Wider minutes on the old log curve: put the long tail on the high side and made the
  median worse.
- More early exits (2% -> 4%) and bell curves for every stat: no measurable change.
- Near-Poisson draws for NBA rebounds, assists and threes: closed the Over gap a little
  but rebounds scored worse on the held-out games.
- Handing an absent player's minutes to his position only when the absence is new: still
  worse than no handout.
- A tighter NHL team shot night (`gkShot`): helped skaters slightly, but it also sets
  the spread of team totals and saves, which this pass did not re-check.

## Dec 19: NHL top scorers' assists, and a real-lines check

**NHL assists.** Broken down by how much the sim expects a skater to score, the bottom half
of the lineup was level but a team's top scorers came out short on assists: the top tenth
averaged 0.59 assists a game in the sim against 0.70 in their own season average and 0.69
in the games (2025-26, Dec-Mar). Goals and shots were level. The cause: a skater can never
assist his own goal, so the sim only gives him assists on his teammates' goals, but his
assist weight was his plain season rate, which was earned the same way. For a player who
scores an eighth of his team's goals that took an eighth off his assists. His weight is now
divided by (1 - his share of the team's expected goals) (`aOwn`); a team's total assists and
every goal are unchanged.

| Season (skaters 12+ min) | Brier, points Over 0.5: before / after | Brier, assists Over 0.5: before / after |
|---|---|---|
| 2024-25 | 0.21057 / 0.21040 | 0.18105 / 0.18077 |
| 2025-26 | 0.21123 / 0.21082 | 0.18198 / 0.18156 |
| 2026-27 to Dec 18 | 0.21263 / 0.21230 | 0.18304 / 0.18247 |

Tried and dropped: no shrink on the assist weights, a power on them (both took assists from
the bottom of the lineup, which was already right), and a tighter team shot night or skater
shot night. NHL generation is now 4 (`VERSION`, `sim_cal.MIN_SIM_V`).

Still off: for the top scorers the sim's average is now about right, but their chance of at
least one point is 3-4 points low (0.62 said, 0.66 went this season), so their point nights
come out too clumped. On the graded NHL props (Dec 13-18) the sim is still 4 points under the
books on points and 5 on assists; the app holds the sim to 20% of the blend, so the blended
price was level with the books.

**NBA on real lines, Dec 13-17** (`scripts/real_line_replay.py`), priced with the current sim
from games before each date:

| | Props | Went over | Books | Sim | Brier books | Brier sim | Brier 20/80 |
|---|---|---|---|---|---|---|---|
| Points | 2,183 | 0.497 | 0.490 | 0.492 | 0.2401 | 0.2407 | 0.2394 |
| Pts+Reb+Ast | 1,602 | 0.504 | 0.518 | 0.511 | 0.2477 | 0.2486 | 0.2472 |
| Rebounds | 1,017 | 0.429 | 0.483 | 0.480 | 0.2292 | 0.2325 | 0.2292 |
| Assists | 595 | 0.487 | 0.486 | 0.470 | 0.2389 | 0.2435 | 0.2391 |

The app's live NBA Points record trailed the books (0.2418 against 0.2403) because the old sim
said Over 0.447 on average where 0.493 happened; the current sim's 20/80 blend is ahead of the
books on the same props. A shift on the calibration curve for assists and threes, fitted on
four nights and tested on the fifth, made every held-out night worse or no better, so the
curve is left to the scheduled refit.

## Dec 19, second pass: how spread out the games are

The skater, shot and points checks above all looked at one player at a time. Looking at whole
teams and games showed both sims had the width of the game wrong, in opposite directions.

**NHL: too wide.** A team's shots in the sim spread with a variance of 102 a game against 35
in real games, even counting what the sim misses on its average, so team totals, game totals and
goalie saves all spread too far. Most of it was two shared draws: one pace for the game (gamma
30) and one shot night for each team (gamma 15). Both are now light (200; `paceK`, `gkShot`),
and `goalLvl` moves from 0.93 to 0.95 so skater points stay level (said Over 0.376, went 0.376).

| 2025-26, Nov-Mar | Before | After |
|---|---|---|
| Team shots: sim variance / real (after the sim's miss) | 107.5 / 34.0 | 40.1 / 33.8 |
| Goalie saves CRPS | 3.550 | 3.323 |
| Game total CRPS / Brier Over 5.5 / Over 6.5 | 1.245 / 0.2542 / 0.2466 | 1.218 / 0.2493 / 0.2448 |
| Team total CRPS | 0.954 | 0.942 |
| Skater points Over his average, Brier | 0.2105 | 0.2103 |

This season to Dec 18 moves the same way (game total Brier Over 5.5 0.2521 to 0.2457). The
skater curves were refit for the narrower sim the same way as before, on 16,328 skater-games
over three seasons, and kept only where the new curve scored better: assists (close calls ran
1.6 points over), shots on goal (2.1 over) and hits (2.5 over, and in all three seasons).
Goals, points and blocks keep their curves; saves keep theirs (their test lines sit too close
to the sim's middle to read a slope). On the graded NHL props (Dec 13-18) the sim's points
Over moved from 0.449 to 0.466 against the books' 0.488 (Brier 0.2403 to 0.2395), assists from
0.325 to 0.345 (0.2229 to 0.2214). NHL generation 5.

**NBA: too narrow.** Game totals spread 14.3 points in the sim where its miss on real games
was 18-19, and margins 10 where it was 14-15; the books' alternate totals price about 20. The
player shapes were fit with the team score as it was, so the extra spread goes on the game
score only (`gameSd` 3.9 shared, `sideSd` 6.4 per side) and players keep reading the core
score. Their numbers do not move.

| | Total CRPS: before / after | Margin CRPS | Win Brier |
|---|---|---|---|
| 2025-26, 246 games | 11.011 / 10.821 | 8.017 / 7.859 | 0.1876 / 0.1885 |
| 2026-27 to Dec 17, 199 games | 10.283 / 10.178 | 9.201 / 8.882 | 0.2470 / 0.2416 |

Tried: widening the team score itself (`possSd`, `ppSd`) scored about the same on totals but
moved player props (points Brier 0.2361 to 0.2367).

**NFL: checked, left.** On 324 games (2025 weeks 6-18, 2026 weeks 6-15) with the closing lines
blended in as live, the sim's game totals spread 15.1 points against a miss of 13.3 and margins
14.0 against 12.0, so it is a little wide too. But the width comes from scoring drive by drive
(touchdowns and field goals as counts), not from a noise setting: taking the team scoring noise
(`teamNoise`) from 0.10 to 0 moved the spread by 0.4 points and every score by less than 0.001.
Against the closing lines the sim's Over and cover chances score about the same as a coin flip
(Brier 0.250 and 0.252), as expected when the line is blended in, so nothing changes here.

**NHL win chances** after the spread change: Brier 0.2435 to 0.2420 (2025-26) and 0.2443 to
0.2440 (this season).

**How much the NBA sim should count on real lines (Dec 13-17).** Weighting the sim at 30-40%
next to the books instead of 20% scored slightly better on points (0.2394 to 0.2391) and
Pts+Reb+Ast, and slightly worse on assists and threes, with the best weight changing night to
night. Too thin to change by hand; the learned blend (`engine.BLEND`) will move it once graded
results from the new sims come in.

## Dec 19: NHL and NFL game lines held at the books

The app's NHL and NFL game-line chances strayed 1–4 points from the books and lost to them. Graded boards since mid-November, Brier (lower is better):

| Market | Books | App before | Held within 1 pt |
|---|---|---|---|
| NHL moneyline (74) | 0.2534 | 0.2584 | 0.2546 |
| NHL puck line (78) | 0.2047 | 0.2097 | 0.2056 |
| NHL game total (140) | 0.2467 | 0.2460 | 0.2463 |
| NHL team total (86) | 0.2358 | 0.2377 | 0.2357 |
| NFL moneyline (8) | 0.1055 | 0.1219 | 0.1098 |
| NFL spread (14) | 0.2446 | 0.2613 | 0.2489 |
| NFL game total (16) | 0.2464 | 0.2657 | 0.2482 |
| NFL team total (22) | 0.2357 | 0.2715 | 0.2411 |

NFL has few live games, so the team model was also replayed on six seasons (2021–2026 regular season, weeks 6+, 1,070 games, team ratings built only from earlier weeks) against the nflverse closing lines. Books alone: spread 0.2496, total 0.2496, moneyline 0.2044. Every share of the model's number made all three worse (5%: 0.2498 / 0.2500 / 0.2047; 20%: 0.2508 / 0.2517 / 0.2060). The model alone: 0.2649 / 0.2704 / 0.2217.

Change: `learn.GUARD_CAP_MARKET` sets a 1-point default guard for NHL moneyline and spread and for all four NFL game lines. These markets don't borrow a wider sport-level or pooled cap, and the guard learner judges any looser cap against the 1-point default. NHL totals and NBA game lines keep the 5-point default.

Also fixed: tests/test_models.py stubbed `teams.rating` at import time, which broke `test_teams_rating_regresses_toward_last_season` in a full run. The stub is now a per-file fixture.

### Period lines too

NFL first-half and first-quarter lines and the NHL first-period total had the same problem. Graded so far:

| Lines | Books | App before | Held within 1 pt |
|---|---|---|---|
| NFL 1H/1Q (40) | 0.2308 | 0.2446 | 0.2303 |
| NHL 1P total (60) | 0.2334 | 0.2350 | 0.2327 |

`learn.GUARD_TIGHT_PERIODS` gives these lines the same 1-point default.

I also re-tuned the NFL team model itself against six seasons of closing lines (half-life, regression and margin/total spread). The best settings got about 0.005 closer to the books but stayed 0.01–0.02 behind them on every line. With the 1-point hold in place that would barely change a shipped number, so the team model's settings are unchanged.

### Team totals and NBA period lines

The same check on NBA and on team totals (graded lines; Brier for books / app / held within 1 pt):

| Lines | Books | App | Held |
|---|---|---|---|
| NBA team total (148) | 0.2504 | 0.2532 | 0.2507 |
| NHL team total (90) | 0.2347 | 0.2361 | 0.2344 |
| NBA 1H total (88) | 0.2509 | 0.2606 | 0.2511 |
| NBA 1H spread (80) | 0.2518 | 0.2546 | 0.2526 |
| NBA 1Q total (82) | 0.2504 | 0.2525 | 0.2506 |
| NBA 1Q spread (76) | 0.2499 | 0.2519 | 0.2509 |

These get the 1-point default too. NBA full-game spread, total and moneyline keep the 5-point default: the app beat the books on the spread (0.2484 vs 0.2510) and on the game total since Dec 15.

Tried and dropped: a "dud game" share for NFL yards props (any player can have a near-zero game). The stats model is 2–4 points high on alternate lines well below his average. But the best share differed between the 2025 and 2026 seasons, and the gain was under 0.001.

## NFL and NHL, Dec 19 2026 (second pass)

Walk-forward on public box scores, each day or week rebuilt from earlier games only.
NFL: nflverse, 2025 weeks 6-18 and 2026 weeks 6-15 (339 games, closing lines from
nflverse `games.csv`). Settings were chosen on 2025 and checked on 2026. NHL: 2025-26
every third day Nov 1-Apr 12 (370 games) and 2026-27 every other day Oct 25-Dec 18 (180).

**NFL one catch's yards (`catchSd` 0.75 -> 0.6).** Passing and receiving yards CRPS better
in both seasons (passing -0.17% / -0.41%, receiving -0.36% / +0.09%). Lower rushing noise
and a stronger yards-per-carry shrink helped 2025 and hurt 2026, so they were dropped.

**NFL market blend (`anchorPrice`).** With the blend on, the sim leaned on the line number.
NFL scores lean right, so a sim centred on the line still called the Under: on closing
totals its Over chance averaged 48.9% while games went Over 51.3%. It now leans toward the
books' chance at the line along its own spread of scores (as the NHL sim does) and averages
50.0%. Brier at the closing line hardly moves either way: NFL closing totals and spreads are
close to coin flips, and the model has no edge on them. Market weights were left alone; the
differences between 0.8 and 0.9 were within noise.

**NHL team goals (`teamLvl` 1.04).** Only listed skaters scored, so team goals came out
0.37 (2025-26) and 0.13 (2026-27) a game short while the regulars' own goals were level.
Goals by depth players and call-ups now count for the team score and no one's prop.

| | Total bias | Over 5.5 said / went | Over 6.5 said / went | Total CRPS |
|---|---|---|---|---|
| 2025-26 before | -0.37 | 0.516 / 0.586 | 0.400 / 0.478 | 1.219 |
| 2025-26 now | -0.16 | 0.551 / 0.586 | 0.435 / 0.478 | 1.206 |
| 2026-27 before | -0.13 | 0.538 / 0.556 | 0.420 / 0.467 | 1.405 |
| 2026-27 now | +0.08 | 0.572 / 0.556 | 0.454 / 0.467 | 1.402 |

Raising the skaters' own goal level (`goalLvl` 1.0) gave the same totals but put the
regulars' points 4-8% high, so it stays at 0.95. Moneyline Brier: 0.2473 before, 0.2472 now
(4,000 runs a game; the 1,500-run difference was noise).

**NHL regulars' shots (`sogLvl` 0.98).** They ran 2.5% and 1.0% high, and the Over at a
player's own average was called about one point high in both seasons (0.445 vs 0.435, 0.449
vs 0.439). Now 0.436 / 0.440. The 2% goes to depth players, so team shots, saves and goals
are unchanged. Shots-on-goal Brier 0.2363 -> 0.2359 and 0.2349 -> 0.2346.

NHL sim VERSION 6, NFL VERSION 3, so graded rows from the older sims don't train the
calibration curve. Not changed: the live NFL board (one graded week, Dec 13-17) had passing
Overs hitting 79% and rushing Unders 68%. That is too small a sample to tune on.
