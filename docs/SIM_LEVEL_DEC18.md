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
- NBA minutes: spread 0.13 -> 0.22 on a bell curve. Per-minute draws 1.5x tighter. A
  player's own scoring night is a bell curve (k 11) in place of a right-leaning one (k 6.1).
  `nba.OLD_SHAPE` keeps the earlier settings for side-by-side replays.

## Results

NBA, all 477 games (old -> new):

| Stat | Level vs actual | Said over | Went over | Brier | CRPS |
|---|---|---|---|---|---|
| Points | -1.9% -> +0.3% | 0.446 -> 0.475 | 0.493 | 0.245 -> 0.243 | 3.678 -> 3.645 |
| Rebounds | -3.3% -> +1.3% | 0.433 -> 0.464 | 0.470 | 0.247 -> 0.246 | 1.423 -> 1.419 |
| Assists | -6.2% -> -1.8% | 0.428 -> 0.452 | 0.469 | 0.244 -> 0.242 | 1.074 -> 1.066 |
| Threes | -6.5% -> -1.7% | 0.364 -> 0.388 | 0.403 | 0.222 -> 0.220 | 0.702 -> 0.695 |
| Pts+Reb+Ast | -2.8% -> +0.2% | 0.452 -> 0.486 | 0.501 | 0.246 -> 0.243 | 4.710 -> 4.665 |

Minutes: 25.9 simulated against 27.0 played -> 27.2 against 27.0. Outside the sim's middle
80%: 49% -> 21%. Points beat the sim's median 55.7% of the time -> 52.0%.

On the 314 held-out games alone the picture is the same (points -2.2% -> 0.0%, said over
0.446 -> 0.476 against 0.499; Pts+Reb+Ast -2.8% -> +0.3%, 0.452 -> 0.488 against 0.505),
with one exception: rebounds went from -1.6% to +3.1% there, and their scores did not
improve (Brier 0.245 -> 0.245, CRPS 1.417 -> 1.417).

NHL, all 245 games (old -> new):

| Stat | Level vs actual | Said over | Went over (three sets) |
|---|---|---|---|
| Shots on goal | -5.4% -> +0.3% | 0.40 -> 0.42 | 0.44-0.46 |
| Points | -5.4% -> +1.5% | 0.365 -> 0.383 | 0.38-0.39 |

Shots Brier improved on all three sets (0.2410 -> 0.2396, 0.2416 -> 0.2389, 0.2360 ->
0.2345). Goals, assists and points Brier moved by about 0.001 or less either way.

## What is still off

- The sim's Over chance is still 1.5-2.5 points under what happened on most stats (it was
  4-5). The median is a little low even with the average right.
- Stat-by-stat level moves 2-3% between samples (NBA rebounds +3% on the held-out games,
  -2% on the others; NHL assists +6% on one set, 0% on another). Nothing was tuned to
  chase that.
- NHL ice time is still too certain (27% outside the middle 80% on one date checked).
- The NFL sim was not tested: four graded games is not enough, and it shares snaps
  differently.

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
