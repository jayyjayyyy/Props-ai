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

Checked and fine: the share of scoring in the first quarter and first half. Over 245 games
this season they were 24.97% and 49.86% of the final total, against the 25% and 50% the
model uses, and the spreads the model uses for them (8.6 and 12.5 points) match what those
games show (8.5 and 12.0).

Not settled by this: those 38 games ran 2.8 points over the books' own lines (23 Overs).
That is one week, and the books missed it too.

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
