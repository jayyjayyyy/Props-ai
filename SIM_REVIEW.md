# Simulation review

Two simulators price bets.

- `sim.py` plays each game 10,000 times (100,000 on a close call) from the team model's margin and total. Player stats are a normal or Poisson draw around a mean that is solved to match the stats model, then nudged by the game script.
- `bsim/` is the full-roster simulator (NBA, NHL, NFL). It draws every player's line from recent box scores, shares a pace shock, and is already logit-calibrated on 2022–26 stat lines (`bsim/dfs.py` `CAL`). `sim.joint` prices same-game parlays off the light sim so each leg keeps its own probability.

A full season-by-season backtest was not run here. The full-roster sim reads large public stat files on first use, and those files are not in the repo. The numbers below are from the code and from the offline tests, not from a new fit.

## What changed

**NHL shootout goal (implemented).** `bsim/nhl.py` used to add one goal, and one shot, to a random skater on the shootout winner, and that goal was in the game total. About one NHL game in six reaches a shootout. Sportsbook totals, team totals, and player goals do not count the shootout goal. ESPN's displayed score does, which is why grading was wrong in the same direction (`grading.py` now drops it for totals and spreads, and keeps it for the moneyline). The sim now keeps a regulation-plus-overtime total and uses the extra goal only to break the moneyline tie. Player goal and shot props no longer receive a fictional shootout tally.

**Negative team scores (implemented).** `sim.py` could draw a margin wider than the total and give one team a negative score. Both sides are clipped at zero.

## Ranked by expected accuracy gain

1. **NHL shootout vs totals (done).** Systematic. A shootout was adding about one goal to the total in every tied game and sometimes a goal to a skater who did not score it. That pushes totals and anytime-goal props toward the over. Removing it should be worth on the order of a few percentage points of calibration on NHL totals, and it removes a false goal from player props in those games. Grading now matches the same rule, so the track record and the sim agree.

2. **Overdispersion on NBA counting stats (not done).** `bsim/nba.py` draws points, threes, rebounds, and assists from Poisson. Real NBA lines are overdispersed: the variance is larger than the mean, especially threes and points. Poisson tails are too thin, so overs on big lines and unders on small lines are both mis-priced. NHL shots already use a gamma mixture around the Poisson mean (`rng.gamma` then `rng.poisson`), which is a negative binomial. Doing the same for NBA points and threes, with the dispersion fit on held-out seasons, is the largest remaining player-prop gain. Expect a clearer improvement on 3PM and on points overs than on rebounds.

3. **Empty net (not done).** The NHL sim has no pulled goalie. In a one-goal game the trailing team pulls the goalie for about a minute and scoring rates jump. That is a few tenths of a goal per close game, concentrated in the total and in the leading team's goals. Worth doing before more iterations. It will not move blowouts.

4. **Minutes and TOI tied to the score (partly there).** The light sim cuts starter minutes in blowouts and tilts NFL pass/run with the lead. The full-roster sim jitters TOI with a lognormal and rescales a team to a target, but a player's minutes do not fall because his team is up 20 with four minutes left, except through that team-level scale. A blowout minutes model shared with the score draw would tighten points and assist props for stars. Medium gain, mostly on the wings of the distribution.

5. **Goalie quality on the moneyline and the total (partly there).** The full-roster NHL sim shrinks the starter's save percentage and uses it. The light sim does not. Confirmed starters are now a hard gate on NHL moneylines in Justin's profile, which keeps the app from betting the sim's assumed goalie. The sim itself should refuse to price an NHL total or moneyline until both starters are known, instead of using a default. Medium on moneylines, smaller on totals.

6. **Home, rest, and back-to-backs (partly there).** NHL shot rates already move with home ice and a back-to-back. NBA pace in the full-roster sim is a team rating, not a rest adjustment. The light sim passes fatigue into the team model (`teams.py`) before the draw. A direct rest term inside `bsim/nba.py`, fit on back-to-backs rather than copied from the team model, is a small to medium gain on totals.

7. **Correlation between teammates and the total (partly there).** `sim.joint` keeps each leg's probability and only borrows the shared game script, which is the right shape for a parlay. Inside `bsim`, players share a pace draw but their residual Poisson draws are independent, so two teammates' points are less correlated than real possessions. A shared possession shock (one team shooting night, split by usage) would raise same-game parlay prices when both legs are overs and lower them when they conflict. Medium for parlays, small for single bets.

8. **Iterations and seeds (already adequate).** The light sim uses 10,000 draws and 100,000 on a close call. The full-roster path uses 100,000. That is enough for a probability to about a percentage point. Seeds are fixed (`seed=11` in `sim.py`, `seed=7` in `bsim`), so a given board is reproducible. More draws will not move the picks. Logging the seed next to a quoted probability would make a later backtest comparable. Low gain.

9. **Holdout calibration of the full-roster curves (not redone).** `CAL` in `bsim/dfs.py` is a logit fit by stat, with each season held out, on large samples (the file cites ~50k NFL, ~167k NBA, and ~190k NHL player-lines). That is the right idea. It is not refit in this change, and goals were left uncalibrated (`hg` is `[0, 1, 1]`). After the shootout fix, NHL goal props should be refit, because the old fit learned a sim that invented shootout goals. Expect a small further gain on goals once that is redone. Do not refit on the same games the weights are judged on.

## What a backtest would need

Run `bsim` on a finished slate with the stat files it already downloads, score totals with regulation-plus-overtime only, and compare Brier and calibration slope before and after the shootout change. The offline tests check that a 4–3 ESPN shootout grades as a total of 6, and that the moneyline still goes to the team ESPN shows ahead.
