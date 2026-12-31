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

2. **Overdispersion on NBA counting stats (done).** Points, threes, rebounds, assists, steals, blocks, and turnovers are gamma-Poisson. Shapes were fit on 2025-26 games before 21 Feb 2026. The points tail Brier improved. Threes were too fat before and were pulled back. See the holdout table below.

3. **Empty net (done).** In a one-goal game the trailer pulls with probability 0.65. The leader then scores with probability 0.16, otherwise the pulling team scores with probability 0.06. It counts for the total, the team total, and the puck line, and one skater is credited. It adds about 0.04 goals. The sim's total is still low before any market blend; that gap was not patched with a constant.

4. **Minutes and TOI tied to the score (done).** NBA starters lose about four minutes when the margin is 15 or more (`blow` 0.60). The garbage-time bonus was cut because bench minutes do not rise in those games. NHL stars lose up to 18% of their ice time when their team leads by three or more. Taking goals away with that ice time made the total worse, so NHL goals are left alone.

5. **Goalie uncertainty (done).** If neither goalie has 75% of the recent starts, each simulation draws one of them. A confirmed starter, or a clear starter, is a single save percentage. The moneyline gate still waits until both starters are announced. The light sim widens the NHL total (same mean) when the board does not have both goalies.

6. **NBA rest (done).** A back-to-back costs the tired team 0.75 points. NHL shot volume already had a back-to-back term.

7. **Teammate correlation (done).** One team-night shock is shared by teammates' points, threes, and assists, and by `sim.joint` through the same `Game`. Holdout teammate correlation was 0.101; the sim moved from 0.043 to 0.105.

8. **Iterations and seeds (already adequate).** The light sim uses 10,000 draws and 100,000 on a close call. The full-roster path uses 100,000. That is enough for a probability to about a percentage point. Seeds are fixed (`seed=11` in `sim.py`, `seed=7` in `bsim`), so a given board is reproducible. More draws will not move the picks. Logging the seed next to a quoted probability would make a later backtest comparable. Low gain.

9. **NHL goal calibration after the shootout fix (checked, not changed).** On a February 2026 holdout, a logit refit did not beat the raw probabilities (Brier 0.1158 vs 0.1156). `CAL["hg"]` stays the identity. The other `CAL` rows were not refit; they were already holdout fits on much larger samples, and this season's file is one year.

## Level bias, three seasons (2023-24, 2024-25, 2025-26)

The team-rating formula, with no Monte Carlo, is not systematically low. Walk-forward NBA game totals (possessions × both teams' points per possession, shrunk) sit within a few points of the next three weeks and the sign flips: high by 5 one month, low by 3 the next. NHL team goals from shots × team shooting percentage match the next month within about 0.2 goals across all three seasons (often within 0.05). The ~0.7 goal hole was in the simulator, not the ratings.

Skater box scores already contain almost every goal (about 0.09 per game short of the team total, the empty-net goals that are not on a skater line). The sim was lower than that because each player's shot conversion is shrunk toward a prior, and those rates were never put back together into the team total. `goal_scale` multiplies them so the expected goals equal the team total, minus the empty-net mean so the late pull is not counted twice.

Sixteen to twenty games per window, 400 runs, line at the team model's own total. Predicted mean, then Brier and log loss of going over that line:

| Window | Shrunk rates | Scaled to team total | Actual | Brier | Log loss |
|---|---|---|---|---|---|
| 2024-01-15 | 5.98 | 6.01 | 5.55 | 0.211 → 0.214 | 0.612 → 0.620 |
| 2025-01-15 | 5.73 | 5.80 | 6.15 | 0.275 → 0.266 | 0.744 → 0.726 |
| 2026-01-15 | 5.84 | 6.00 | 7.00 | 0.257 → 0.248 | 0.706 → 0.690 |
| 2024-03-01 | 5.96 | 5.98 | 6.40 | 0.254 → 0.246 | 0.702 → 0.685 |
| 2025-03-01 | 5.72 | 5.76 | 5.90 | 0.240 → 0.233 | 0.674 → 0.659 |
| 2026-03-01 | 5.75 | 5.94 | 5.55 | 0.237 → 0.225 | 0.666 → 0.642 |

Five of the six windows improved on both Brier and log loss. The January 2024 window got slightly worse (0.003 Brier) on a low-scoring fortnight. The scaling stays, because it removes a structural shortfall and the other windows all moved the right way. `scripts/sim_backtest.py` reruns this.

A flat "add 0.7 goals" or "add 8 NBA points" does not survive the other seasons, so it was not added. NBA player points already use a decay blend that beat a single decay on the 2025-26 holdout (RMSE 6.386 vs 6.395 for the best single decay) and tied it on the two seasons before. That blend was left as it is.

The 0.8 weight toward a posted total was not changed. Against a trailing 30-game league average, which is a much weaker number than a Kalshi line, the model should get more of the blend (about 0.6 to 0.8 of the weight, i.e. a market weight near 0.2–0.4). Carrying the 2024 choice onto 2025, and the 2025 choice onto 2026, beat a market weight of 0.8 on that weak anchor. A real Kalshi line is not that anchor. The prior stays 0.8 until graded bets that have both a market probability and a sim probability pick a different weight on a held-out slice (`learn.pick_blend`, 80 training rows minimum). That path does nothing until those rows exist.

## Holdout backtest (2025-26 box scores)

Files are the public sportsdataverse dumps for the season that ended in 2026 (`player_box_2026`, `team_box_2026`, NHL skater/goalie/team boxes). The fit window is games before 2026-02-21 for the NBA and before 2026-02-01 for the NHL. The numbers below are on games after that cut. Brier is the mean squared error of a predicted probability. Lower is better.

### NBA counting stats

Gamma-Poisson shapes were fit from each player's game-to-game variance before the cut (median shape across players with 18+ games). Checked two ways.

Trailing-mean model, holdout player-games, line four points above the trailing mean (the tail a Poisson gets wrong):

| | Poisson | Previous sim shape (k=9) | Fitted (k≈5.3) |
|---|---|---|---|
| Brier | 0.2116 | 0.1979 | **0.1954** |
| Predicted hit rate | 0.117 | 0.191 | 0.212 |
| Actual hit rate | 0.257 | 0.257 | 0.257 |

Threes were the other way: the old shape (k=4) was fatter than the games. On a line 1.5 above the trailing mean the actual hit rate was 0.143, Poisson said 0.143, the old shape said 0.174, and the fitted shape (k=7.1) said 0.164. The fitted curve is the one in `nba.DEFAULTS`.

Full simulator, 82 holdout games, 1,049 player-lines, 800 runs:

| Bet | Previous Brier | New Brier |
|---|---|---|
| Points, line at the sim median | 0.2673 | 0.2666 |
| Points, four points above that line | 0.2853 | **0.2807** |
| Threes, line at the sim median | 0.2427 | **0.2414** |

The level of the sim is still low (those overs hit about 65% at the sim's own median). Dispersion fixed the tail, not that bias. A constant add-on would be fit to this one window, so it was not added.

### Shared team night

Same 82-game run. Correlation of the top two teammates' point residuals was **0.101** in the holdout box scores. The simulator's correlation for the top two players went from **0.043** to **0.105**. Game-total Brier did not move, which is what should happen: the total was already one draw, and the new shock only ties the players to it. `sim.joint` uses the same `Game`, so a same-game parlay sees that shock.

### Back-to-backs

Team points on a back-to-back were **−0.88** in the fit window (293 games) and **−0.67** after it (148 games). `b2b` is 0.75 points off that team's expected score. On 24 holdout back-to-back team-games the absolute error was 11.64 without it and 11.70 with it. That is noise next to an 11-point error, and the direction showed up in both windows, so the term stays.

### Blowout minutes

Starters played **31.6** minutes in close games and **27.6** when the margin was 15 or more (holdout, same gap as the fit window's −3.6). `blow` went from 0.35 to 0.60 so a 32-minute starter loses about four minutes in that kind of game. Bench minutes did not rise in those games (they fell 0.6), so the old garbage-time bonus was cut from 0.5 to 0.15.

NHL stars lose ice time when their team is up by three or more, up to 18%. Taking goals away with that ice time pulled an already-low total further down (5.73 → 5.63 on 37 February games) and the Brier got worse, so only the ice time changes. Goals stay.

### Empty net

On 37 regular-season games from 1–9 Feb 2026, with 600 runs:

| Version | Total Brier | Predicted mean | Actual mean |
|---|---|---|---|
| No empty net | 0.2519 | 5.73 | 6.49 |
| Empty net on | 0.2585 | 5.77 | 6.49 |

A shorter 16-game window went the other way (0.289 → 0.282). The mean moves the right way, by about 0.04 goals, which is the size of a pull in roughly two-thirds of one-goal games (16% empty-net goal for the leader, 6% for the team that pulled). The total model is still about 0.7 goals low with no market line blended in; that gap was not patched with a constant. The market blend on the Sim tab (80% toward the book total) is what Justin's prices use when a line is up.

### Goalie mixture

Same 37 games. Mixing the two goalies when neither has 75% of the recent starts left the mean at 5.74 (5.73 with one goalie) and moved the Brier from 0.252 to 0.260. A named starter, or one goalie with three quarters of the recent starts, stays a single goalie. The moneyline gate still waits until both starters are confirmed. The mixture is only so an unconfirmed game is not priced as if the guess were certain.

### NHL goal calibration

On 576 skater-games in that February window the raw chance of a goal was 0.139 and the actual rate was 0.160 (Brier 0.126 with the new rules, 0.125 without — the empty-net goal is rare). A logit recalibration fit on the first half of those rows (a=0.28, b=1.01) scored **0.1158** on the second half against **0.1156** with no calibration. It was not adopted. `CAL["hg"]` stays `[0, 1, 1]`, which is the identity. The old curve had been left as the identity because it was fit while the sim still invented shootout goals; refitting on this holdout did not earn a change.

## Round: position, power play, minutes, Kalshi closes

Same six windows as the level-bias check (16 Jan and 1 Mar in 2024, 2025, and 2026). Eight NHL games and the skaters who played. 200 runs. `scripts/sim_round2.py`.

### Forwards and defensemen (kept)

A shared 9.5% shooting prior sits between forwards (about 12%) and defensemen (about 6%). The prior now is each position's own rate from games before the cutoff. Anytime-goal Brier, all skaters:

| Window | n | Shared prior | Position prior | Log loss |
|---|---|---|---|---|
| 2024-01-15 | 252 | 0.1094 | 0.1085 | 0.363 → 0.355 |
| 2024-03-01 | 260 | 0.1214 | 0.1200 | 0.389 → 0.387 |
| 2025-01-15 | 261 | 0.1182 | 0.1161 | 0.381 → 0.372 |
| 2025-03-01 | 252 | 0.1332 | 0.1317 | 0.431 → 0.424 |
| 2026-01-15 | 251 | 0.1246 | 0.1236 | 0.401 → 0.396 |
| 2026-03-01 | 251 | 0.1069 | 0.1075 | 0.364 → 0.373 |

Five of six windows improved, forwards and defensemen each. Defensemen moved more (for example 0.0280 → 0.0246 on 15 Jan 2025). March 2026 went the other way by 0.0006. Game-total Brier on the same 8 games did not move in one direction (n=8, Monte Carlo noise). The position prior is on.

### Power-play tilt (dropped)

A player's share of his goals that came on the power play was scaled by how many penalties the opponent takes and how many power-play goals they allow. On top of the position prior, anytime-goal Brier changed by about 0.0002, a tie in two windows and a gain smaller than the noise in the rest. It was not added.

### NBA minutes by role (dropped)

When a starter who averages 28 minutes sat, minutes were pushed toward the sixth man instead of split by who already plays, and that player got a 6% usage bump. Points over each remaining player's season average, six games per window:

| Window | n | Old split | Role model |
|---|---|---|---|
| 2024-01-15 | 60 | 0.2718 | 0.2749 |
| 2024-03-01 | 63 | 0.2940 | 0.2953 |
| 2025-01-15 | 61 | 0.2445 | 0.2470 |
| 2025-03-01 | 62 | 0.2944 | 0.2978 |
| 2026-01-15 | 71 | 0.2650 | 0.2666 |
| 2026-03-01 | 65 | 0.2805 | 0.2789 |

Worse in five of six windows. The old split stays: 60% of the missing player's minutes, shared by teammates at the same position in proportion to the minutes they already play.

### Kalshi closing line (measured, blend unchanged)

The public history feed's first pages are the 2026-27 season, which these box scores do not cover. Looking up the event for a known game (away abbreviation, then home) reaches 2025-26. The close is the last traded price whose high-low range stays inside 20 cents, so the candle where the game ends and the price runs to 0 or 1 is left out. Strike nearest 6.5. The sim uses only games before that day.

| Slice | n | Kalshi close Brier | Sim Brier | Close log loss | Sim log loss |
|---|---|---|---|---|---|
| 2026-01-15 | 10 | 0.2586 | 0.2458 | 0.710 | 0.686 |
| 2026-01-16 | 5 | 0.2357 | 0.2344 | 0.664 | 0.661 |
| 2026-03-01 | 6 | 0.2288 | 0.1950 | 0.649 | 0.581 |
| 2026-03-02 | 3 | 0.2542 | 0.2215 | 0.702 | 0.634 |
| All four | 24 | 0.2459 | 0.2277 | 0.684 | 0.648 |

The sim beat the close on every slice. Twenty-four totals, one strike, one season, is not the 80 graded bets `pick_blend` waits for, so the 0.80 weight on a live Kalshi line stays. The sidebar says when a sport and market has switched.

## What a backtest would need

The checks above are that backtest. They use one season and a few hundred to a thousand player-lines, not the 167,000-line fit behind the older `CAL` table. Re-run `scripts/sim_backtest.py` when a new season file is out. The script is not part of CI; CI covers the mechanisms with no network.

## Stats model and injuries (Dec 2026)

Checked on two NBA seasons of public box scores: all of 2024-25 from 1 Dec 2024, and 2025-26 from 21 Feb 2026 (after the window the `bsim` shapes were fit on). Lines at, two below and two or three above each player's recency-weighted average, scored on the next game. `scripts/model_dist_check.py` and `scripts/nba_outs_check.py` rerun these.

### Count stats are wider than a Poisson (stats model, adopted)

`model.model_prob` used a plain Poisson for rebounds, assists, threes, steals, blocks and turnovers. It now uses the negative binomial shapes `bsim.nba` already fits (`model.NB_SHAPE`). Brier, 2024-25, Poisson → negative binomial:

| Stat | Line below | At average | Line above |
|---|---|---|---|
| Rebounds | 0.1728 → 0.1692 | 0.2464 → 0.2462 | 0.1622 → 0.1609 |
| Assists | 0.1572 → 0.1551 | 0.2440 → 0.2439 | 0.1172 → 0.1168 |
| 3PM | 0.1291 → 0.1274 | 0.2405 → 0.2402 | 0.0875 → 0.0875 |
| Blocks | 0.1920 → 0.1808 | 0.2361 → 0.2337 | 0.0440 → 0.0444 |

2025-26 went the same way. Steals and blocks on high lines were flat or a hair worse; everywhere else it improved. MLB counts stay Poisson: there is no fitted shape for them yet. NHL and NFL have their own shapes now, below.

### Small slices of games (stats model, adopted)

Last 5, last 10, season, home/away and vs-this-opponent used the raw share of games that cleared the line, so two games vs a team could say 100%. Count stats now pull the slice's average toward the projection by 8 games' worth and run it through the same curve; points and other smooth stats pull the slice's hit rate toward the projection's chance by 6 games' worth. Blended chance (projection plus those checks, default weights), Brier, old → new:

| | 2024-25 | 2025-26 late |
|---|---|---|
| Rebounds at average | 0.2464 → 0.2453 | 0.2457 → 0.2441 |
| Assists at average | 0.2444 → 0.2434 | 0.2440 → 0.2427 |
| 3PM at average | 0.2413 → 0.2393 | 0.2404 → 0.2392 |
| Points at average | 0.2498 → 0.2487 | 0.2492 → 0.2485 |

Every stat and line moved the right way in both seasons except steals on high lines in 2024-25 (0.0479 → 0.0476 for the count version, a tie).

### Players out (stats model, adopted)

Teammates out added up to 6 points and opponents out up to 4 points to the pick's chance after the blend, always toward the Over, for every stat, on top of the game-environment check that already re-cuts his share from games those teammates missed. That nudge is gone. When the environment check has not already used who's out, a "Teammates out" check (+2% to the projection per teammate, up to 6%) goes into the blend for usage stats only. Opponents out are left to "Opponent missing defenders". Not backtested: the box scores don't say who was on the injury report.

### Whole-number lines (stats model, adopted)

A whole-number line pushes when he lands on it. The stats model counted that as an Over win. The chance is now of winning given no push, and hit rates leave pushes out. Kalshi lines were already half-points.

### Calibration from graded bets (learn.py, adopted)

Isotonic calibration started at 40 graded bets per sport and market and could map a range to 0% or 100%. It now starts at 200 (Platt before that) and a step is never a certainty. The model's share of the blend with the market grew with the sample (n/(n+30), so 90% at 270 bets) whether or not the model was beating the market. It is now capped at half until a held-out slice of graded bets with both prices picks the weight (`pick_blend`, same rule as the sim). No graded record was available here, so this was checked with tests only.

### NBA points read low (sim, explained, nothing added)

At the sim's own median, holdout overs hit about 71% and players scored 3.3–3.4 points more than the sim's mean, in both seasons. Telling the sim who actually sat each game took that to 51–54% and −0.5 to +0.0 points. The gap was minutes handed to players who didn't play, which the live app gets from the injury report. No constant was added.

### Missing stars (sim, adopted)

`injF` (the short team scores less) made totals worse: 2024-25 total bias −0.16 → −4.71 (0.5) → −9.32 (1.0), 2025-26 −1.82 → −6.02 → −10.21. The total doesn't drop when a star sits. The margin does. `injM` moves the same edge into the margin only. Margin error, real outs:

| injM | 2024-25 (68 games) | 2025-26 (42 games) |
|---|---|---|
| 0 | 12.66 | 9.80 |
| 0.5 | **12.10** | **9.73** |
| 1.0 | 12.60 | 10.51 |

Totals didn't move. `injM` is 0.5. The 2025-26 gain is small.

### NHL and NFL count props (stats model, adopted)

`scripts/nb_shape_fit.py` fits one negative binomial shape per market on older seasons of public box scores (NHL: sportsdataverse player box scores, 2023-24 and 2024-25; NFL: nflverse weekly player stats, 2024) and scores it on the newest season (NHL 2025-26 to date, NFL 2025 to date). Lines below, at and above each player's recency-weighted average over his last 20 games. Brier, Poisson → negative binomial:

| Market | Shape | All lines | Line below | At average | Line above |
|---|---|---|---|---|---|
| NHL Shots on Goal | 10 | 0.1986 → 0.1982 | 0.2024 → 0.2010 | 0.2377 → 0.2374 | 0.1566 → 0.1568 |
| NHL Points | 3 | 0.1653 → 0.1647 (normal curve: 0.1745) | 0.2390 → 0.2331 | 0.2290 → 0.2281 | 0.0918 → 0.0923 |
| NHL Goals | 0.75 | 0.1022 → 0.1008 | 0.3462 → 0.2475 | 0.1738 → 0.1703 | 0.0304 → 0.0313 |
| NHL Assists | 1.5 | 0.1312 → 0.1302 | 0.2643 → 0.2470 | 0.2049 → 0.2026 | 0.0545 → 0.0551 |
| NHL Blocked Shots | 4 | 0.1938 → 0.1925 | 0.2157 → 0.2120 | 0.2394 → 0.2376 | 0.1367 → 0.1371 |
| NFL Receptions | 15 | 0.1944 → 0.1934 | 0.1896 → 0.1874 | 0.2427 → 0.2416 | 0.1509 → 0.1511 |
| NFL Anytime TD | 2 | 0.1430 → 0.1410 | 0.3021 → 0.2688 | 0.2139 → 0.2108 | 0.0663 → 0.0666 |

NHL points went through the normal curve for smooth stats (with a 1-point floor on the spread), which scored worst of the three; they are a count now (`model.COUNT_IN`). NFL pass TDs came out at shape 50, the same as a Poisson, so they stay Poisson. NHL PP points have no power-play assists in the public box scores, so they stay Poisson too.

### Learning from results (core.learn, adopted)

- **Book weights** compare each book with the other books on the same bets (3+ books priced it), shrink toward 1 under about 300 shared bets, need 150 shared bets per book, and are kept only when the weighted consensus beats equal weights on the newest 30% of bets. Before, each book's Brier was compared on whatever bets it happened to price, in-sample.
- **Stats model vs market mix** is picked per sport on older bets and kept only when the newest 30% agree (`learn.pick_blend`, starting from market only). Before, one mix for every sport was picked on all bets at once. It uses the saved market chance when there is one, not the already-mixed chance.
- **Saved with each pick**: the market chance, the game simulation's chance and its run count, so the sim's own record can be scored on your picks too, not only on whole boards. An older database without those columns still saves the rest.

## Round: market-anchored game script, warehouse-fitted spreads, sharp anchor, Underdog (Dec 17 2026)

### The game script leans on the books (sim.py, adopted)

`sim.game_params` played every game from the pure team-rating margin and total. The full-roster
sim already blended its total 0.8 toward the posted line; the light sim, which prices every
team prop, every NCAAB / NCAAF / MLB prop, the blowout and elasticity effects on NBA / NHL / NFL
props and every same-game parlay, did not. It now reads the market's implied margin and total
off the main lines (line + spread-of-results × z of the no-vig chance, so a -4.5 priced at 60%
counts as more than 4.5) and blends the model toward them with `bsim.engine.market_weight`
(the learned per-sport BLEND from `learn.pick_blend`, prior 0.8). The anchor prefers the sharp
consensus (`prob_sharp`: Pinnacle, the other sharp books, the exchanges) when one priced the
line, then Kalshi's de-vigged quote when it is attached, then the full consensus. SDs are not
changed by the anchor. `sim_game` carries `model_margin`, `mkt_margin`, `w_margin` and the
same for the total, so a saved board shows what moved it.

### Spread of results from three seasons of final scores (game_cal.py, adopted)

`teams.SPORT` carried prior values for the home edge, the margin and total SD and the recency
half-life. `game_cal.py` replays the rating formula over `props_game_results` (2023-24 to the
current season, regular season, NHL shootout goals removed), each game predicted from earlier
games only, and fits per league. The half-life is picked on the older seasons and kept only when
the newest full season agrees; a total level term is adopted only when every season leaned the
same way. Fits are shrunk n / (n + 300) toward the priors. Walk-forward residuals, Dec 17 2026:

| League | Games | hca prior → fit | Margin SD prior → fit (after ratings' se) | Total SD prior → fit | Half-life | Total level |
|---|---|---|---|---|---|---|
| NBA | 3,616 | 2.3 → 1.93 | 12.5 → 13.84 | 19.0 → 18.89 | 20 | 0 (seasons disagree) |
| NCAAB | 15,056 | 3.0 → 3.34 | 11.0 → 11.18 | 17.0 → 17.26 | 15 → 45 | −1.25 (high in all three) |
| NFL | 570 | 1.5 → 2.12 | 13.5 → 12.35 | 13.5 → 13.64 | 6 | 0 |
| NCAAF | 1,394 | 2.5 → 3.27 | 16.0 → 14.70 | 16.0 → 16.05 | 5 → 16 | −0.22 |
| NHL | 3,857 | 0.2 → 0.24 | 2.4 → 2.53 | 2.3 → 2.30 | 25 | 0 |
| MLB | 5,885 | 0.15 → 0.08 | 4.2 → 4.43 | 4.4 → 4.48 | 20 → 45 | 0 |

The shipped fit is applied at import; `core.learn` refits from the warehouse weekly
(`props_settings` key `game_cal_v1`) and falls back to the stored or shipped fit. The NBA margin
SD was the biggest miss: the ratings' misses are 14.3 points raw, 13.9 after their own standard
error, not 12.5, which had every alt spread and derived moneyline too confident. With the market
anchor on, the level terms matter mostly for `teams.evaluate`'s own number; they are small.

### Last season as the regression target (game_cal.py + teams.rating, adopted where it helped)

`teams.rating` shrinks a team's margin toward the league average by n_eff / (n_eff + k). The
warehouse has every team's previous season, so `game_cal` now also measures the carryover of
end-of-season ratings into the next season (slope through the origin over every team in both
seasons) and replays the fit shrinking toward carry × last season's end rating instead. It is
adopted per league only when the judge season's margin MSE improves. NBA carry 0.38 (MSE
211.6 → 210.8), NCAAB 0.83 (188.4 → 169.4 on the current season, where it matters most), NCAAF
0.62 (250.3 → 245.6), NHL 0.27 and MLB 0.52 (ties). NFL (carry 0.22) did not improve the judge
season and stays at the league average. The per-team priors ship with the fit and refresh weekly;
MLB's warehouse ids are statsapi ids, so its priors do not match ESPN ids and read as 0.

### Line-conversion spreads from player logs (core.SIGMA_K, adopted)

`analyze` converts a book's line to the consensus line (27.5 vs 28.5) with sd = k × √line per
market, and the market projection reads off the same k. Five weeks of `props_player_game_logs`
(within-player SD / √mean: 259 NBA players, 639 NHL, 752 NFL) said the priors were off: NBA points
1.3 → 1.6, rebounds 1.3 → 1.1, assists 1.2 → 1.05, combos 1.3 → 1.55, NHL saves 1.1 → 1.5, shots
0.9 → 1.0, NFL pass yards 4.0 → 4.4, rush yards 2.6 → 3.4, receiving yards 3.0 → 3.6 (NFL moved
halfway, five weeks is thin). `scripts/sigma_fit.sql` reruns it. The per-player ladder fit
(`ladder_spread`) still overrides these when a book hangs three or more lines.

### Sharp anchor (core.py / learn.py, adopted at the prior, learnable)

`analyze` now stamps `prob_sharp` and `sharp_books` (Pinnacle, betonline, lowvig, the exchanges;
Justin's rows leave Kalshi out, same rule as the anchor) next to the full consensus, kept as
`prob_consensus`. The market anchor the calibration shrinks toward is now half the consensus and
half the sharp number when a sharp book priced the line (`learn.SHARP_PRIOR_W`). For Standard
profile rows with no exchange in the odds feed, Kalshi's own de-vigged quote
(`kalshi_client.fair_prob`, yes ask over yes + no asks) joins the sharp side. Both numbers are
saved with every graded board bet (`_meta_consensus_prob`, `_meta_sharp_prob`,
`_meta_kalshi_fair`), and `learn.fit_sharp_anchor` picks the tilt per sport with the same
held-out rule as every other blend (80 training groups, newest 30% must beat the prior). As of
this round no graded row has both numbers yet, so the prior is what ships.

### Underdog lines (underdog_feed.py, adopted at weight 0.5)

Underdog's pick'em lines enter `analyze` as a synthetic bookmaker: both sides priced from the
payout multipliers (1×/1× is a coin flip at that line, a 0.8× Higher says Over). It moves the
market projection and the consensus at `BOOK_WEIGHT` 0.5 and is graded by the learned book
weights like any book. It is never the best price, never counts toward the three real books a
market needs, and only players the real books already list on that event are matched. `UD_LINES=0`
turns it off.

### Not changed

The sim's SDs are not tightened for the market blend. Blending two estimates should narrow the
residual a little; without boards that store both the model and the market numbers next to a
final score, the size of that is a guess, so the warehouse-fitted model SDs stay. Boards now save
both numbers, so a later round can fit it.

### What the graded record says so far (Dec 12-17 2026, props_outcomes)

Same-row comparison on 4,944 NBA prop rows that saved every stage: market 0.2397, shipped
number 0.2393, before the market guard 0.2388, raw stats model 0.2405 (Brier). The blend beats
the books by a hair; the guard costs a hair; the learner tunes the guard on exactly these rows.
Pinnacle alone vs the full consensus: a tie on NBA props (0.2369 vs 0.2370), Pinnacle better on
NCAAB / NHL / NFL team markets, worse on NBA team markets -- the half-and-half sharp anchor prior
stays. Where it matters for PLAYs, the app was over-confident: NBA props the app put at 70%+ (n=150)
were 68% at the books and hit 64%; NFL 60-69% hit 53%. Over all 10,308 NBA prop rows the slope of
(result - books) on (app - books) was -0.08, and -0.24 where the app strayed 3+ points, while the raw
stats model's lean carried about 0.18 of real signal -- which is the 20% model share the
calibration starts from. `validation.edge_realization` now reports that slope (with a CI, by sport)
on the Record screen, so a drift back toward over-confidence shows up as a number, not a hunch.
`learn.fit_sharp_anchor` rebuilds the sharp number from saved per-book probabilities on rows graded
before the tilt existed, so it is learning from this record already.

The exchange pull (`PULL_EXCHANGES`) now defaults on in `jobs/pull.py`, so Kalshi and the other
exchanges enter the consensus, the sharp anchor and the game script on every scheduled board.

### Books must clear the price (core.books_clear_price, gates "books", adopted)

The pick record split the same way in every slice: HIGH picks (the books also like the side) hit
what they said (61-65% at ~64%); PLAY picks (app +EV, books not) hit 24-33% while rating ~55%.
Over every graded board prop with a best book price: app +EV and the books' own no-vig chance
at or above the price's break-even -- 55.0% hit vs 54.1% needed (n=149, the only bucket that paid);
books within 3 points under -- 46.5% vs 52.4% (n=564); books further under -- 45.2% vs 48.3%
(n=197). Team props: 37% vs 53% when the books were neutral (n=83). So the Price gate (Standard)
and a blocking "Books clear the price" check (Justin) now require the market's chance -- the
sharp-tilted consensus, without Kalshi on Justin's rows -- to clear what the price needs: the
Kalshi cost after fees for a contract, else the best price's implied chance, push-adjusted.
`_meta_books_clear` / `_meta_books_need` are saved so the rule can be re-scored later.

### Model weights reset

Settings -> Model weights had every check at 1.2-1.6x, which cancels in the weighted average
except where it does not: the sim's share of the stats model's number went from 25% to ~38%, and
the full-roster sim scored worse than both the books and the model on NBA points this week (Brier
0.245 vs 0.239). The stored weights were reset to the defaults; the learned CHECK_W still applies.

### Dispersion shapes left alone

Five weeks of this season's player logs give method-of-moments negative-binomial shapes near the
shipped ones for rebounds (11.1 vs 11.5) and lower for threes / steals / blocks, but a third of
players are under-dispersed on 10-game samples and the estimator runs low at that length. The
shapes fitted on full past seasons (`model.NB_SHAPE`, `bsim.nba.DEFAULTS`) stay; `sim_cal` refits
the full-roster sim's curve once its buckets reach 250 effective rows (ast is at 156 as of Dec 17).

### Training the stats model's curve on this season's props (scripts/prop_curve_fit.py)

5,423 graded NBA Over props (Dec 12-17) scored with `model.model_prob` fed only the player's
earlier games this season (the warehouse logs). The bare projection curve scored 0.251 Brier
against the books' 0.220 at the same lines, and every market kept improving as the curve was
widened (1.0x 0.2485 -> 2.5x 0.2438 on a Dec 15+ holdout), i.e. on its own the projection has
little skill at the market's line -- which is what the 20% model share and the per-market Platt
layer in `learn.fit` already assume. Half-life 30 vs 45 days was a wash. Nothing was changed from
this; the script stays so the check can be rerun as the warehouse fills with past seasons.

### Books you can bet at (core.my_books, adopted)

Bovada was the headline "best price" on 7,000 of ~12,000 graded prop rows; its books-clear picks
ran -4.5% while FanDuel / BetRivers / Coolbet / Circa books-clear picks ran +9% to +13%, and the
losing PLAY list was mostly Bovada plus-money Unders. Offshore outliers you cannot take are
noise in the headline, so only books on your list (Settings -> Books you can bet at; Justin's
default is the Massachusetts books) can headline a price. Every book still feeds the consensus.
A row whose line none of your books price shows the best anywhere with `book_bettable` False,
and the Standard Price gate fails it.

### Checked, not adopted

Book disagreement ("Books disagree" alert) does not predict losses on the whole board: app-+EV
picks lose at every agreement level, and the books-clear rule is what brings them to break-even.
Not made a gate.

### Three archived seasons, player props (scripts/archive_fit.py, Dec 17 2026)

The history archive release (`history-archive-2026-12-17`: the old-season rows the free database
could not hold) has 2023-24 to 2025-26 player box scores. `archive_fit.py` prices lines at each
player's recency-weighted average, two below and two or three above, from his earlier games that
season (10+), with `model.model_prob` fed exactly as the app feeds it, and scores every season.

NBA, 69,226 player-games (12+ minutes), 150,000 priced lines: half-life 20 vs 45 days was a wash
(45 better in 2024-25, 20 better by 0.0004 in the others) and 120 worse in every season; curve
width 1.0 vs 1.2 was a tie and 0.85 worse. The stats model's curve is calibrated as shipped once
a player has a real history; the "widen it" reading from five weeks of this season's logs was thin
histories, not the curve. Full-season method-of-moments shapes came out higher (narrower) than
`model.NB_SHAPE` (rebounds 17.6 vs 11.5, assists 14.3 vs 11.6, threes 14.0 vs 8.6) but narrowing
the curve scored worse at the lines, so the per-player fit plus prior stays.

NHL, 159,765 skater-games, points / assists / goals: half-life 60 -> 120 improved Brier and log
loss in all three seasons (2025-26: 0.0747 -> 0.0737 Brier, 0.249 -> 0.2435 log loss) and was flat
from 120 to 365. `model.RECENCY_HALF_LIFE["nhl"]` is 120. Width was flat. The archive's
`shotsOnGoal` key is now read as Shots on Goal next to the live feed's `shotsTotal`.

### Line shopping at the books you can use (checked, nothing to add)

At the Massachusetts books, prices above the no-vig fair line are rare (218 NBA prop rows at 0-2
points, none at 2+) and ran about break-even; the US consensus is efficient. The realistic edges
left are Kalshi asks under the sharp fair (now pulled every board) and information the stats model
has before the books move, which is what the calibration's model share is for.

NFL, 37,065 priced lines (players with a real role: 20+ receiving / rushing yards a game, 120+
passing, 2+ receptions; 5+ earlier games): half-life 120 holds (365 was a tie); the yards curves
were a shade narrow (1.2x beat 1.0x by 0.0002-0.0004 Brier in each season, peaking there and
worse by 1.4x), receptions flat. Inside season-to-season noise, so nothing was changed. The
nflverse stat names in the archive (`receiving_yards`, `rushing_yards`, `passing_yards`,
`passing_tds`, `rushing_tds`, `receiving_tds`) are now read next to ESPN's.

The weekly warehouse refit of the game script runs only in the scheduled jobs (`PROPS_JOB=1`,
GitHub Actions); the app applies the stored or shipped fit. The "What it learned" card now shows
the sharp-anchor share, the game-script fit and its priors, the edge-realized slope and the
books-must-clear rule.

NCAAB, 250,000 player-games (12+ minutes), 120,000 priced lines: 45-day half-life beat 20 and
120 in every season; width 1.0 vs 1.2 a tie. The NBA settings the college model uses hold.

### Which context checks carry information (graded NBA props, adopted)

Every graded board row saves each check's own probability. On ~10,000 NBA prop rows (Dec 12-17),
the slope of (result - books) on (check - books):

| Check | n | Slope | | Check | n | Slope |
|---|---|---|---|---|---|---|
| Game simulation | 10,230 | +0.35 | | Projection | 10,308 | +0.06 |
| Blowout risk | 990 | +0.27 | | Season hit rate | 10,308 | +0.03 |
| Teammate returning | 312 | +0.24 | | Game environment | 8,460 | +0.01 |
| Defense vs position | 10,308 | +0.18 | | Home / away split | 10,290 | −0.03 |
| Opponent-adjusted (trial) | 5,680 | +0.14 | | vs this opponent | 7,740 | −0.03 |
| Minutes trend | 10,308 | +0.12 | | Last 5 | 9,924 | −0.06 |
| Last 10 | 10,268 | +0.08 | | Rest & travel | 4,716 | −0.12 |
| | | | | Pace | 2,330 | −0.16 |
| | | | | Shooting luck | 3,588 | −0.18 |

The combined context stack read −0.07 with the bottom three in it. The stack is the one place the
learner could not reach (its multipliers skip stack members), so membership is now evidence-driven:
`model.STACK_OFF` starts as {shooting luck, rest, pace} -- computed and shown on the card, no longer
moving the projection or the blend -- and `learn.fit_stack_members` re-measures every key's slope
with a 95% CI on each refit, switching a member off when its CI sits below zero and back on when
it sits above. Last 5, home/away and head-to-head start at half their old blend weight (0.06, 0.08,
0.06); `learn.walk_forward` tunes multipliers on top as before.

Per sport: NFL's first week (538 prop rows) put target share at +0.98 (CI low +0.60, real) and its
defense / environment / weather nudges below zero; NHL was noise apart from game environment
(+0.33). Too thin to switch anything by hand (a week of NFL is ~13 correlated games), so
`fit_stack_members` now decides per sport as well as pooled: a sport gets its own off-set
(`model.STACK_OFF_BY_SPORT`, read by `model.stack_off(sport)`) once one of its checks clears
1,000 rows with a CI on one side of zero; until then it uses the shared set.

### Check weights per sport (adopted)

The sim check's slope was +0.35 on NBA props and about -0.20 on NHL and NFL props in the same
week, and `learn.walk_forward` fitted one multiplier set for every sport. It now also runs per
sport (`model.CHECK_W_SPORT`, read through `model.check_w(sport)`; the sim's mix in
`core.apply_checks` reads the same), adopting a sport's own set only when that sport's held-out
slice improves; the pooled set stays the fallback.

`learn.walk_forward` now tries a second candidate next to its Brier-ranked weights: each check
weighted 1 + 3 x the slope of (result - books) on (check - books) on the training slice, clipped
to 0.4-2.0. The candidate that scores better on the training slice goes to the held-out test;
adoption rules are unchanged.

### Plays wait for the game to get close (core.early_board_note, adopted)

Graded NBA props by how long before tip the board was pulled: inside an hour the app's lean away
from the books was real (slope +0.40; app 0.2404 vs books 0.2402 Brier) and the books-clear picks
hit 64% (n=44); 1-3 hours out the app beat the books (0.2381 vs 0.2388, slope positive); 6-12 hours
out the lean pointed the wrong way (slope -0.41; app 0.2479 vs books 0.2435) and the same picks hit
49% (n=61); 12+ hours out worse again. An early edge is mostly news the market has not priced yet.
A board pulled more than `PLAY_WINDOW_H` (3 h; `play_window_hours` in both profiles) before tip
now cannot make a PLAY: the Lineup gate reads pending with the wait message and Justin's checks
carry a "Close to tip" wait. The scheduled pre-game pull (75 minutes out) is inside the window, so
alerts fire then, with settled lineups and prices.

## Round 13 (Dec 17): the record counts one bet per ladder; price alone is not an edge

### Graded record: one PLAY/HIGH per ladder (adopted)

`grade_boards` wrote every board row's raw verdict, so a player's adjacent alt lines (Over 24.5 and
Over 25.5, both HIGH) sat in `props_outcomes` as two plays. The board and `props_picks` already
headline one line per player/market/side (`combine_cards`); grading now matches: a PLAY/HIGH on a
non-headline line is stored as NO. 23 historical rows (all time) were affected; new grades are
clean. The 23 old rows still carry the duplicate verdict (a one-line UPDATE, listed in the PR).

### Learning keeps rows that saved the books but not the anchor (adopted)

One Dec 12 build shipped the raw model as canonical with no market number (~1,200 graded rows,
42 of them HIGH; those claimed 77% and hit 63%). Every learner needs a market number and skipped
them. `graded_rows` now rebuilds `market_prob` from the saved per-book chances
(`learn.consensus_from_books`: >= 3 real books, Pinnacle x3, Underdog x0.5, meta keys skipped)
and flags the row `market_prob_rebuilt`.

### Edge over the market: a new PLAY rule (adopted)

60 days of graded boards, every row with EV >= 2.5% at the shipped price, bucketed by how far the
shipped chance sat over the no-vig market:

| lean over market | rows | hit | ROI |
|---|---|---|---|
| under 1 pt | 233 | 48.5% | -11% |
| 1 to 2.5 | 116 | 44.8% | -6% |
| 2.5 to 4 | 50 | 66.0% | +26% |
| 4 to 6 | 49 | 55.1% | +16% |
| 6 to 9 | 21 | 33.3% | -27% |
| 9+ | 13 | 53.8% | -9% |

Same shape inside NBA and NHL alone. EV that comes only from a soft book's price (Bovada, Coolbet,
1xBet off-market numbers with the app's chance sitting on the market) loses; EV that comes from
the model disagreeing with the market by 2.5-6 points pays. The 6+ bucket is the big-gap fade's
territory and stays with it. Of the recent PLAYs, 14 of 33 had under 2.5 points of lean and hit 21%.

A PLAY now needs the shipped chance >= 2.5 points over the market anchor: `core.lean_short` in the
core Price gate (Standard PLAY) and the "Edge over the market" check in `gates.evaluate` (Justin).
`min_lean_pp` in both profiles; 0 turns it off. HIGH is untouched on purpose: it is a hit-chance
label, not an edge claim, and the low-lean HIGH rows hit 81% (heavy favourites at -200).

### Longshot scale bug (fixed)

`core._finite_prob` guessed a number's scale by magnitude (over 1 = percent). A board row whose
market chance is under 1% (Alcorn St +9900, books 0.7%) stored `prob 0.7`, which the anchor
resolution in `_stamp_profile` read as 70% and shipped as the market anchor: EV +6900%, and seven
NCAAB moneylines went into the graded record as "a 50-80% chance that lost". Board percent fields
(`prob`, `prob_market`, `market_prob`, `prob_consensus`, `prob_sharp`, `model.prob`) now go
through `_pct_prob`, which always divides by 100. `graded_rows` drops the seven old rows from the
learning sample (every book under 2% while the shipped chance is 10x the best book).

### Pick of the night and the best 5-leg parlay (new, Dec 17)

`core.pick_of_the_night(rows)`: always one answer. A PLAY is the pick when there is one; otherwise
every headline card the sim and the stats model both looked at (model on >= 5 of this season's
games, sim prob present) is scored on this season's record -- lean over the market (capped at 6
pts), model and sim against the price break-even, season and last-10 hit rate against the live
line, checks short -- and the best is shown as a forced pick (badge "PICK · not a play") with its
reasons and the checks it missed. Game view when nothing is a PLAY; Scan across every game.

`core.best_parlay_of_night(rows, n=5)`: the best five-leg slips across every league's saved boards
tonight. One leg per game and per player (independent legs, so the book pays legs multiplied),
PLAYs first, HIGHs next, then the strongest reads; the top 14 legs give 2,002 five-leg slips, each
priced push-correct at one book that offers every leg; ranked by fewest read-only legs, then EV,
then chance. Shown at the top of Parlay with "Load into slip". Both have demo previews
(`?demo=1` for the parlay, `?demo=forced` for the forced pick).

## Round 14 (Dec 17): the sim earns a share of the shipped chance

### Sim CAL residual fit was blind to a one-way lean (fixed)

`sim_cal.samples()` fed the residual fit each row's own side (Over rows p_over, Under rows
p_under). Both sides of every prop are graded, so an Over bias and its Under mirror cancelled and
alpha came out exactly 0.0 every run (the stored report shows `alpha: 0.0`): the fit could only
learn a slope, never a lean. CAL itself is Over-space, so the samples are now Over-space too (an
Under row's probability and result are flipped). Rows with no Over/Under side are skipped.

### The current sim is calibrated and beats the books on NBA props

By whether the row carries the Dec 14 engine stamp (`_meta_cal_bucket`, i.e. the current
full-roster sim), NBA Over/Under rows, last 45 days:

| rows | n | sim said | market | hit | Brier sim | Brier market |
|---|---|---|---|---|---|---|
| old sim (unstamped) | 2,711 x 2 | 45.1 / 54.9 | 49.8 | 50.6 / 49.4 | 0.2552 | 0.2431 |
| current sim (stamped) | 2,662 x 2 | 45.4 / 54.6 | 49.7 | 46.5 / 53.5 | **0.2357** | 0.2395 |

The old sim leaned ~5 points to the Under and was worse than the books; the current one is
calibrated and better than the books. Event-blocked split, oldest 70% / newest 30%, same rows:

| | shipped number | market | model | sim | 50/50 shipped+sim |
|---|---|---|---|---|---|
| train (3,726) | 0.2382 | 0.2388 | 0.2415 | 0.2382 | 0.2363 |
| holdout (1,598) | 0.2405 | 0.2411 | 0.2362 | 0.2298 | 0.2331 |

### Sim share (adopted, learned)

`learn.fit_sim_share`: per sport, `pick_blend` over (shipped number, sim, result) with the prior
all on the shipped number, held out like every other blend; only rows the current sim priced count,
and the shipped number is read from `_meta_p_pre_sim_share` so the fit never trains on its own
output. Applied in `_stamp_profile` after the guard and fade, full-roster sim only:
`p = (1 - w) p + w sim`. On the live rows NBA adopts **w = 0.40** (holdout Brier 0.2324 vs 0.2378,
log-loss 0.657 vs 0.668); NHL does not (its sim is a shade worse than the books there). Cap 0.6.

Per market (same rows, same gate), because the sim's edge is not even: Rebounds 0.2209 vs the
books' 0.2301, Pts+Reb+Ast 0.2392 vs 0.2476, Points level (0.2371 vs 0.2363), Assists and 3PM
nothing. `fit_sim_share` now also fits (sport, market): a market with enough of its own rows uses
its own share -- adopted or an explicit 0 when the sim added nothing -- and only thin markets
inherit the sport's. Live rows: Rebounds 60%, Pts+Reb+Ast 60%, Points 10%, Assists 0, 3PM 0,
other NBA markets the sport's 40%.

### Market guard per market (adopted as machinery; the gate kept the default)

The sim's disagreements with the books are not equal across markets. NBA Over rows, current sim,
by how far the sim sits from the books:

| market | sim 10+ under the books | sim said | books | Over hit |
|---|---|---|---|---|
| Rebounds | 80 | 44.9% | 58.8% | **41.3%** |
| Pts+Reb+Ast | 230 | 43.8% | 58.1% | **43.9%** |
| Points | 280 | 46.1% | 61.4% | 55.0% |

On rebounds and combos the sim's big calls are right and the books are 15 points off; on points
they are half right. So `fit_guard` now also fits (sport, market) with the sport and pooled fits as
fallbacks (`guard_spec(sport, market)`), and the cap grid reaches 15 points. Replayed on the live
rows with the sim share in place, the held-out gate kept the 5-point default on every NBA market:
the shared number inside 5 points scores as well as a wider cap. NHL tightens to 2 points, NHL
assists temper 0.4. The wider cap turns on by itself if the newest games ever say so.

### Sim CAL refit: why it has not moved yet, and why that is right

With `samples()` in Over-space the fit can see a lean. On the live stamped rows the unweighted
logistic fit says the shipped CAL over-shrinks by about 1.5x (post-CAL residual beta 1.52; points
1.70, rebounds 1.61, combos 1.53: a 36% sim call hits 28%, a 64% call hits 72%). But the stamp
covers only two board nights so far -- 14 games, 10 in the training slice and 4 held out -- and
the slices fit beta 0.94 and 1.93: one blowout flips every Under on a slate. The event-blocked gate
is right to wait. Nothing was forced. The sim share adopted above rests on the same 14 games; it
passed its own held-out gate and is re-learned on every learn() run, so it self-corrects as nights
accrue. Worth re-reading in a week.

### AI breakdown gets the app's whole read (adopted)

Gemini used to see only the market side of a pick (consensus %, EV, flags). `core.ai_pick_brief`
now hands it the chance the app ships vs the books, the stats model and how many of this season's
games it rests on, the full-roster sim, this season's and the last-10 hit rate against the live line,
the opponent's defensive rank for the stat, the teammates the app already counts out, and the checks
the pick failed -- plus the pick of the night and the best 5-leg parlay's legs. The prompt tells it
not to re-derive the numbers and to search the last 48 hours for what the sim cannot know, saying
explicitly when a report contradicts the app's lineup assumptions (that is what breaks the sim), to
name the one bet it would take, and which parlay leg it would swap.

### Line moves the books leave on the table (learner adopted; share 0 so far)

30 days of graded NBA props: when the no-vig chance had moved 3+ points toward a side since the
opener, that side hit 53.9% against a 50.3% market (n=245; the mirror 46.1% moved against). The
existing momentum learner predicts further movement from snapshots; this is the direct question,
result against the market plus a share of the move. `learn.fit_move_edge`: per sport, lambda 0..1
chosen on the older 70%, kept only when the newest 30% beats the market; `move_adjust` adds the
share of the move, capped at 3 points, before the guard, with `_meta_p_pre_move` saved. On the live
rows the training slice picks 0.7 but the held-out slice does not beat the market, and 195 of the
245 moved lines are from the last two nights -- the gate holds at 0 and will adopt when the newest
nights confirm it. The sidebar says so.

### Every highlighted card shows how its kind has done

`experience.kind_record`: W-L, hit rate and ROI at the pick's own price per (sport, market, side,
verdict) over the graded picks. On the live record: NBA Points Unders rated HIGH 26-11 (+7% ROI);
NBA Points Overs rated HIGH 24-15 (-7%); NBA Pts+Reb+Ast Overs rated HIGH 14-12 (-17%); NHL Assists
Unders rated HIGH 12-0 (+49%). Shown on the card footer and in the pick of the night's reasons.

## Round 15 (Dec 17): the books' own number, corrected

45 days of graded NBA props, the books' no-vig chance against what hit:

| market | books said | hit | n |
|---|---|---|---|
| Points / PRA / Assists / 3PM | 36.0% | 39.3% | 1,675 |
| Points / PRA / Assists / 3PM | 64.0% | 60.7% | 1,698 |
| Rebounds | 35.4% | 29.4% | 401 |
| Rebounds | 64.6% | 70.4% | 402 |

The books are over-confident on most props and under-confident on rebounds, and the app inherits
both by anchoring to them. `learn.fit_anchor_cal`: an Over-space logit correction a + b*logit(m) per
(sport, market) and per sport, fitted on the oldest 70% (event-blocked, game-weighted), adopted only
when the newest 30% beats the raw books' Brier by max(0.0005, 2 paired SE) without losing log-loss; a
market with enough rows that shows nothing is pinned to identity so it never inherits the sport's.
Applied in `_stamp_profile` to the anchor the model is shrunk toward (`anchor_cal`); "Books say", the
lean rule, the guard and every learner keep the raw books' number.

On the live rows: Rebounds fits a -0.12, b 1.11 (holdout 0.2294 vs 0.2332) but the paired margin is
0.0058 on 114 effective held-out rows, so nothing is adopted yet; the other-props shrink (b 0.89)
does not hold on the newest slice at all. A calibration gain is small in Brier terms (~0.001 for a
1.5x stretch over 30-70% lines) and needs ~1,500 held-out rows to clear 2 SE; NBA grades ~1,000 rows
a night. Sidebar line "Books corrected" reports whatever is in force.

Also this round: the board's hero block is gone (its matchup and counts were the game header and
the strip right under it); the sim's part picker and the market chips swipe in one row on phones;
the Record section shows every highlighted kind with W-L, hit, said and ROI.

### Guard gate judged where the cap bites (adopted)

On the stamped rows 8+ points from the books (the sim's big calls), widening the cap improves
every number: Rebounds (190 rows) Brier 0.2397 / 0.2335 / 0.2303 at caps 5 / 10 / 15 and the bets
at -110 go +9% / +29% / +39% ROI; Pts+Reb+Ast (278 rows) 0.2422 / 0.2324 / 0.2285 and +7% / +32% /
+44%; Points (16 rows) the other way. `fit_guard`'s gate compared mean Brier over all held-out rows,
where the rows inside both caps contribute zeros that bury that gain. It now compares on the rows
where the candidate and the default differ (n_binding, at least 20 effective). On the live rows the
rebounds cap still does not clear on the newest slice (4 games of binding rows: 0.2258 vs 0.2253):
in-sample it is the strongest thing in the record, out of sample there is not enough yet. The gate
now asks the right question and opens on its own.

Pipeline check: on Dec 17 every NBA (13/13) and NHL (4/4) game had a board inside 3 h of tip, so
the play window is being met by the pre-game pull; Dec 15 missed it (1 of 11), a night with no
plays by design.

## Round 16 (Dec 17): check weights per market (adopted)

The slope of (result - books) on (check - books), 45 days of graded NBA props, per market:

| check | Points (n~3,900) | Pts+Reb+Ast (n~2,900) | Rebounds (n~1,850) |
|---|---|---|---|
| sim | +0.26 (t 3.5) | **+0.46 (t 5.1)** | **+0.49 (t 4.0)** |
| per-minute trial | **+0.46 (t 4.7)** | +0.16 | -0.09 |
| defense | +0.27 (t 4.2) | +0.07 | +0.29 (t 3.1) |
| last 10 | +0.22 (t 3.9) | -0.13 (t -2.0) | +0.20 |
| last 5 | +0.06 | **-0.32 (t -5.1)** | +0.03 |
| luck | +0.01 | **-0.44 (t -3.9)** | -- |
| projection | +0.13 | -0.21 (t -2.4) | +0.36 (t 3.2) |

The checks mean different things by stat, and the per-sport walk-forward averaged Points' signal
with PRA's noise. `learn.walk_forward` now also runs per (sport, market) with 80+ rows
(`model.CHECK_W_MKT`, read through `model.check_w(sport, market)`; sport and pooled sets stay the
fallbacks), adopted only when that market's own held-out slice improves. Live rows: Pts+Reb+Ast
adopts (sim x2.0, projection x0.4, last-5 x0.4, last-10 x0.6; held-out Brier 0.2478 vs 0.2536),
Points adopts (last-10 x1.44, season x1.32, sim x1.53, head-to-head x0.4; 0.2424 vs 0.2446),
Assists adopts (projection x1.5, last-10 x1.4, sim x1.7); Rebounds and 3PM keep the sport's set.

## Round 17 (Dec 18): every blocking check has to earn its place

Merged main (#120-#126) first: the base stylesheet moved to app_style.py on main, so this branch's
CSS was three-way merged into app_style.BASE_CSS; one `_pct_prob` (main's); the anchor is the
consensus first, then main's `market_anchor`, then the sharp tilt; the calibration nudge's guard
cap is read per market. 780 tests passed after the merge.

Justin's PLAY needs every blocking check to pass, but nothing ever measured whether passing a
check means a bet does better. Joining saved boards to graded outcomes (NBA props), pass vs fail,
result minus the books:

| check | passes | fails |
|---|---|---|
| Opponent defense | -2.3 pts (n=3,228) | **+4.0 (n=1,803)** |
| Season vs line | -2.6 (n=1,973) | +1.3 (n=4,049) |
| Last 10 | **+2.3** (n=1,923) | -1.1 (n=4,099) |
| Head to head | **+2.4** (n=1,882) | -1.6 (n=2,870) |

So the defense check looked backwards, which would mean it blocks the better bets. But nearly all of
those rows are one night (Dec 17, 13 games), and one game's props move together; by night the
defense gap is -0.6 on Dec 15 and -6.5 on Dec 17. Not proof. So nothing is hard-coded; the
app now tracks it:

- Every graded bet saves its blocking checks' pass/fail (`_meta_checks`, via `prob_meta`).
- `learn.fit_check_value`: per sport and pooled, the pass-minus-fail residual must be below -1 pt
  on the older 70% AND the newest 30% (event-blocked, game-weighted), the held-out gap 2 SE below
  zero, 80+ effective rows each side in training and 40+ held out, across 3+ nights. Safety checks
  (freshness, Kalshi ask, floor, model/sim agree, edge ceiling, timing, books-clear, lean) are
  never demoted.
- `gates.evaluate` marks a demoted check `demoted`, still shown, no longer blocking; the card's
  "why" panel stops listing it as a risk. Sidebar line "Checks demoted" says what is in force.

Cohort tables (market band x lean x sim gap, residual vs the books) were also tested out of
sample: 0.2378-0.2397 held-out Brier vs the app's 0.2385. No gain, not adopted.

## Round 18 (Dec 18): the lowest-loss rule, honestly

Asked for the lowest loss rate. A low loss rate alone is easy (only bet -500 favourites) and
still loses money, so the target is the fewest losses among bets that at least break even at
their own prices. Only six graded nights exist (Dec 13-18, 13,220 Over/Under props). Rule search
on Dec 13-16, judged on Dec 17-18:

| rule | older nights lost | ROI | newest nights lost | ROI |
|---|---|---|---|---|
| 65%+, 4+ pts over the books, model and sim clear the price, last-10 60%+ (NBA) | 25.8% of 66 | +17% | 1 of 3 | 0% |
| 70%+, model and sim clear the price | 28.4% of 67 | +8% | 50% of 12 | -32% |
| 70%+, last-10 60%+ | 29.4% of 109 | +1% | 31.5% of 73 | -6.5% |
| every prop | 50% | -5% | 50% | -5% |

So the in-sample winners don't survive, and the steady one (lose about 3 in 10) is break-even to
slightly losing at the juice those favourites carry. `learn.fit_safest` re-runs that search on
every learn (older 70% of nights by date, newest 30% held out), and a rule is surfaced only when its
held-out bets number 30+ and don't lose money. Then the board gets a "🛡️ Lowest-loss bets" section
with tonight's matches and the rule's held-out record; until then the Record section and sidebar
say what the best candidate did and why it isn't on the board.


## Teammates out: what the data said (Dec 19 2026)

Four NBA seasons of sportsdataverse box scores (2023-24 to 2026-27 to date), walk-forward:
every player-game where a regular teammate (6+ of the team's last 10 games this season at
20+ minutes) did not play, 155,947 player-game-stats. Each was predicted from earlier games
only, then adjusted. Fit on 2023-24 and 2024-25, judged on 2025-26 and 2026-27 to date.
Numbers are the drop in mean squared error against no adjustment, 95% game-blocked bootstrap
interval (`scripts/vacancy_backtest.py`, `scripts/vacancy_eval.py`).

| Points | 2025-26 | 2026-27 |
|---|---|---|
| Old flat +2% per teammate | +0.44 [+0.33, +0.56] | +0.31 [+0.16, +0.50] |
| Per-teammate with/without, shrunk (tau 0.15) | -1.21 [-1.69, -0.77] | -1.93 [-3.03, -0.86] |
| Usage vacancy, full lineup known | +1.32 [+0.93, +1.70] | +0.87 [+0.35, +1.53] |
| Usage vacancy, team-average denominator (shipped) | +0.91 | +0.63 |

Rebounds, assists, threes and points+rebounds+assists line up the same way. The
per-teammate with/without measure, briefly shipped earlier the same night, was worse than
doing nothing on every stat in both held-out seasons (too few games apart; mostly noise),
so it is no longer used for pricing. The stats model now uses the usage vacancy:
scale = 1 + a * s / (1 - s), s = the absent players' last-20 average of the stat over a
team's average total, a = 0.25 (threes 0.15), NBA only. Other sports keep the flat bump.
The returning-teammate check was put back to its original form.

The full-roster sim was checked the same way (`scripts/sim_vacancy_check.py`: sim rebuilt
before each date, real outs given to it; 33 dates of 2025-26 to fit, 26 of 2026-27 held out).
On nights a team lost 12%+ of its production, the sim's error on teammates was already near
zero (points +0.16, rebounds -0.10, assists 0.00, threes +0.03 in 2026-27): its minutes
redistribution and points sharing already handle absences. A usage bump on rebounds,
assists and threes (`vacU`, 0.15 to 0.5) pushed every one of them too high and worsened
CRPS and Brier in both seasons, so `vacU` stays off.


## Accuracy pass (Dec 19 2026, late)

**Long absences were counted twice (fixed).** The vacancy bump merged earlier used everyone the
injury report lists. A player out for weeks is already in his teammates' recent numbers, so
bumping them again overshoots. On everyone a report would list (8+ games for the team this
season at 20+ minutes, not playing; `scripts/vacancy_longterm.py`, fit 2023-25, judged 2025-27):

| Drop in squared error vs no adjustment | Points | Rebounds | Assists | Pts+Reb+Ast |
|---|---|---|---|---|
| Bump as merged (a = 0.25, everyone out) | -0.42 [-0.79, -0.03] | -0.10 | -0.07 | -1.08 |
| Each absent player weighted by the share of the teammate's last 20 games he played in | +0.60 [+0.41, +0.79] | +0.05 | +0.03 | +1.39 |

`model.vacancy` now applies that weight (a refit: rebounds 0.20, assists 0.30, others unchanged).
A teammate out for the whole stretch adds nothing and the card says so.

**Full-roster sims, walk-forward on this season (checked, not changed).** NBA, 128 games /
1,714 player-games: points -0.0%, rebounds -0.8%, assists +1.1%, threes +1.9% against actual;
minutes 27.2 vs 27.4. NHL, 197 games / 6,008 player-games: shots -0.3%, goals -1.0%, assists
-1.5%. By player type (two seasons, 11,700 player-games) the only repeat pattern was assists
about 3-5% low for high-usage players and high for low-usage ones. Two fixes were tried (a
mean-preserving minutes trim; a playmaker assist tilt): neither improved CRPS or Brier in
either season beyond noise, and each over-corrected one of them, so neither was kept.

**NBA sim calibration curve (checked, not changed).** Refit on walk-forward box scores
(`scripts/cal_refit_check.py`), the points-family slopes come out near 0.9 instead of the
shipped 0.62 and beat it on held-out box-score lines (+0.003 Brier). On real book lines
(5,517 graded Overs with the sim's raw chance, Dec 15-18) the shipped curve was better
(0.2419 vs 0.2443): against a sharp line most of the sim's disagreement is noise, and the
stronger pull to 50% is right. Those rows are also from the previous sim generation. The
shipped curve stays; `sim_cal` refits it on real lines once enough current-generation games
are graded.

**Learning on real graded props.** One week of boards (Dec 13-19: 17,842 NBA, 2,032 NHL, 998
NFL rows). No player has more than 4 graded games, so the player and who's-out layers
correctly adopt nothing yet. Over that week the app's chance and the books' no-vig chance
score about the same (NBA Brier 0.2422 vs 0.2413, difference inside the noise).


## More absence checks (Dec 19 2026, later)

**A teammate's first game back (NBA, changed).** 643 games with a regular back after missing 3+
(`scripts/returning_backtest.py`, fit 2023-25, judged 2025-27). The with/all ratio the model
used was harmful at full strength (points -0.76 [-1.32, -0.30]) and neutral at its 12% blend
weight. A reverse vacancy (his projection x (1 - 0.4 x s), s = the returner's last-20 average x
the share of this player's last 20 games the returner missed, over a team's total) beat it
pooled over points, rebounds, assists, threes and PRA: +0.0048 of error variance
[+0.0008, +0.0086], positive in both held-out seasons. NBA uses it; other sports keep the ratio.

**NFL (changed).** nflverse weekly stats 2022-26 (`scripts/nfl_vacancy_backtest.py`, fit 2022-24,
judged 2025-26). The flat +2% per teammate out (always at its +6% cap on an NFL injury report)
made receptions (-0.12 [-0.17, -0.08]) and receiving yards (-14.4 [-21.3, -6.9]) worse, and a
vacancy bump for pass-catchers was not distinguishable from nothing: no bump now. Rush yards
with a runner out: vacancy a = 0.30, +27.6 [+9.4, +48.7] (2025 carried it; 2026 to date flat).
Quarterbacks with 30%+ of a team's receiving yards missing threw for 0.89 (2022-24, n=79) and
0.84 (2025-26, n=29) of their normal yards, so the passing markets are trimmed (up to -12%)
instead of raised.

**NHL (changed).** Skater box scores 2023-27 (`scripts/nhl_vacancy_backtest.py`). The flat bump
made shots on goal worse (-0.0044 [-0.0067, -0.0018]); a vacancy bump was within noise on
shots, points, goals and assists. NHL skaters get no teammates-out bump.

MLB and college keep the old flat bump: not tested here.


## Returns, opponents out, NFL sim (Dec 19 2026, last pass)

**A player's own first game back (changed).** `scripts/return_from_absence.py`, regulars back
after missing 3+ team games, against everyone else that night. NBA (682 first games back):
points -8% after missing 3-5, -16% after 6-10, -24% after 11+ (minutes -11 / -17 / -26%),
the same in the older and newer halves; the second game back -10%, the third -7%. The model's
flat -12% is now -8 / -16 / -24% by games missed. NHL (1,030): no drop in shots on goal
(-1%, +3%, +5%, all inside noise), ice time -3 to -6%; the cut went from 8% to 3%.

**Opponent regulars out (NBA, changed).** `scripts/opp_out_backtest.py`, 52,769 player-games.
With the player's own team at full strength, points ran +2% with one opponent regular
(24+ minutes) out, +3 to +6% with two, +2 to +5% with three or more, in both 2023-25 and
2025-27, whatever the position; one at his own position was the same +2%. The check was +4%
per same-position regular up to +10%; it is now +2% per opponent regular at any position, up
to +4.5%.

**NFL sim, walk-forward on 2025-26 (checked, not changed).** 5,379 player-games: passing yards
+3.0%, completions +2.2%, rush yards +2.3%, receiving yards +1.3%, receptions +1.2% against
actual; anytime touchdown said 29.2%, went 27.3% (the calibration curve's intercept already
pulls that down).


## NBA and NFL prop curves (Dec 19 2026)

**NBA points now price on the lopsided curve (changed).** `scripts/nba_model_diag.py`: every
rotation player-game of 2025-26 and 2026-27 to date, the app's own projection and curve at
lines around it (793,585 lines over 11 markets). Rebounds, assists, threes, steals, blocks and
turnovers were calibrated to within a point across the range. Points were not: the average was
right (+0.2%) but the bell curve said Over 49.7% where 46.1% happened (said 60% went 55%, said
70% went 65%), because a scorer's median night is below his average. On the shifted-gamma
curve (shift 10) it said 46.6%; Brier better in both seasons, +0.0010 [+0.0005, +0.0014] and
+0.0024 [+0.0017, +0.0031] (game-blocked). Points+rebounds+assists, points+rebounds and
points+assists were worse on it in 2025-26 and better in 2026-27, so they stay on the bell
until graded picks decide (`learn.fit_skew`, which can also overrule the points default).

**NFL projections regress toward a normal game (changed).** `scripts/nfl_model_diag.py`:
nflverse 2022-26, 113,623 lines. The recency-weighted projection ran 2.5-4.5% high, 6-7% high
for the top third of projections. `REGRESS_MEAN` (share of the way back, level) fitted on
2022-24: Pass Yds (0.29, 208), Completions (0.26, 18.9), Pass TDs (0.42, 1.4), Rush Yds
(0.14, 43.3), Receptions (0.15, 2.9). Held-out Brier gain, 2025 / 2026: +0.0034 / +0.0011,
+0.0045 / +0.0017, +0.0050 / +0.0022, +0.0017 / +0.0016, +0.0015 / +0.0004. Receiving yards
(+0.0012 / -0.0006) and rush+rec yards (+0.0013 / +0.0001) were not consistent and are left
out. After it, the Over chance at the projection line reads said 0.43 went 0.43 on
receptions and said 0.47 went 0.48 on passing yards.


## Opponent defense, venue and rest (Dec 19 2026)

**Defense vs position was applied about twice too hard for the NBA (changed).**
`scripts/dvp_slope.py` fits actual = base x (1 + b x (factor - 1)) with the factor built as
`model.defense_factor` builds it; the model used b = 0.6. NBA 2023-27, 192,301
player-game-stats, older / newer seasons: points 0.30 / 0.20, threes 0.25 / 0.20, rebounds
0.16 / 0.31, assists 0.48 / 0.30 on a season-to-date factor; 0.07-0.21 on a factor from the
opponent's last 6 games. Now 0.28 (assists 0.40), and 0.12 when the factor comes from the
last-few-games fallback. NFL 2022-26: pass yards 0.54 / 0.34, receiving yards 0.47 / 0.34,
receptions 0.41 / 0.50, rush yards 0.64 / 0.36; now 0.45. Other sports keep 0.6 (not tested).

**Venue and rest (checked, not changed).** `scripts/nba_venue_rest_check.py`. A player's own
home/away split carried almost nothing into his next game (b = 0.00 to 0.08); the league-wide
home edge is +1 to +2.5% on assists and threes, under 1% on points and rebounds. Players who
suit up on a back-to-back did slightly better, not worse (points +1.7% / +3.8%, minutes +2%:
the ones who play get the minutes of the ones who rest), and 3+ days of rest showed no lift.
That agrees with the rest check already being switched off and the venue check's low weight.


## Games are the unit of evidence; NFL shares (Dec 20 2026)

### What the graded record showed

Every graded board bet through Dec 19 (32,539 rows, 305 games) was replayed through the learners
as shipped. On the Dec 20 NFL slate the app was reading almost every NFL player Over 3-5 points
above the books (rushing yards 53.2% against 49.5%, receiving yards 54.0% against 49.6%, 185
lines) while its own sim said 41-42% and its stats model 49%. Three learned layers had each
picked up the same thing: NFL Overs hit in the handful of NFL games graded so far.

- The calibration nudge switched on `NFL +3 points on every Over` from 21 games, checked on 3.
- The line-move rule switched on `NFL: add the whole move again` from 4 games, checked on 2.
- The per-market calibration curves (15 ladders minimum, no hold-out) learned the same lean.

One player's ladder already counted once. But players in one game do not win and lose on their
own. Measured game by game, the spread of the average miss was 1.3x (NBA, NHL and NFL player
props) to 2x (team markets: a game's total, team totals and half lines are one result) what the
ladder count gives, so a "2 standard error" lean was really 1 to 1.5.

### Changed (learn.py)

- `game_se`, `game_gate`, `lean_gate`: the standard error is taken across games (never smaller
  than the ladder figure), and a rule that moves a chance away from the books needs 30 different
  games to learn from, 12 to check on, and 2 game-level standard errors. For a blend or a curve
  the test is whether its moves pointed the right way (move x miss), which needs a quarter of the
  games that testing the Brier gain itself would. For a plain Over/Under lean the lean itself is
  tested on both slices.
- Wired into: stats-model share, sharp-book tilt, sim share, BettingPros share, closing-line
  blend, the books' corrected number, line-move rule, sim lean, calibration nudge, check weights,
  curve shape, trial checks, player and who's-out layers, book weights.
- Rules that only pull a chance back toward the books (a tighter market guard, the big-gap fade,
  more weight on the books) need half the games and no proof.
- A calibration curve for a bucket with fewer than 30 different games is slope only: it can pull
  the stats model toward 50%, it cannot favour Overs or Unders.

On the real record, before / after: the NFL nudge, NFL and NHL line-move rules, two sim leans
(NBA game total +5.8, NHL first-period total -2.7) and the NBA rebounds sim share (60%) are off
until more games agree; the NHL guard (1 point, 60%) and NHL team fade stay on (toward the
books); NBA check weights stay on (they clear the game-level bar).

Replay of the calibrate-and-mix step, each day priced from earlier days only (Brier, lower is
better; old code, then new):

| | Games | Books | Old | New |
|---|---|---|---|---|
| Player props, all | 83 | 0.2363 | 0.2362 | 0.2361 |
| Team lines, all | 105 | 0.2390 | 0.2398 | 0.2395 |
| NBA props | 49 | 0.2410 | 0.2407 | 0.2407 |
| NHL props | 26 | 0.2222 | 0.2227 | 0.2221 |
| NFL props | 6 | 0.2479 | 0.2480 | 0.2485 |

None of those gaps is outside game-to-game noise (largest 1.2 standard errors). The change is
not that the new number scored better on this record; it is that a few games can no longer move
every line in a sport. A stats-model share of 10% was tried against the 20% that ships: the same
within noise, so 20% stays.

Still true: over these 84 games of props and 158 of team lines the app's full move away from the
books cost Brier in NBA, NHL and NFL (-0.0006 props, -0.0014 team lines, each about 1 standard
error). Plays have beaten the closing line 19% of the time (142 with a close, average -1.1
points). There is no measured edge over the books yet; the best price at a book you can use is
the part of a bet's value that does not depend on the model being right.

### NFL sim: lead roles were short (bsim/nfl.py, version 4)

`scripts/nfl_role_walkforward.py`: 2024-25 fitted, 2026 weeks 5-15 held out, players with a
box-score line. The pooled check in `nfl_walkforward.py` was level; split by role it was not.

| Level (sim / actual) | 2024-25 before | after | 2026 before | after |
|---|---|---|---|---|
| RB, 10+ carries: rush yds | -6.2% | -0.9% | -6.6% | -1.5% |
| RB, 10+ carries: carries | -8.7% | -3.5% | -10.6% | -5.6% |
| 7.5+ targets: rec yds | -12.6% | -8.4% | -13.8% | -9.5% |
| 7.5+ targets: catches | -13.8% | -9.6% | -11.8% | -7.3% |
| 5.5-7.5 targets: rec yds | -6.6% | -2.8% | -8.9% | -5.3% |
| 3.5-5.5 targets: rec yds | -6.0% | -2.7% | -5.6% | -2.3% |
| RB, 3-10 carries: rush yds | +1.6% | +4.2% | +0.5% | +2.3% |
| QB: pass yds | +1.1% | +1.2% | +1.7% | +1.8% |

Real results beat the sim's median for lead backs' rushing yards 53.6% / 54.2% of the time
before and 50.5% / 51.1% after; for 7.5+ target receivers 62.7% / 61.5% before and 60.6% / 59.9%
after. CRPS: receiving yards lower in both periods (7.5+ targets 23.24 to 22.89 and 26.81 to
26.51), rushing yards level within run-to-run noise.

Two causes, both fixed:

- `shareFix`: shares are multiplied by run-to-run noise, then scaled to add up to one. The
  scaling takes from big shares and gives to small ones (a 60% back averaged 57.5%). The weights
  are now set so each player's average share across the runs is the share that was asked for.
- `idleVoid`: a listed player is active and gets nothing 3-7% of days. Those days still move his
  touches to other players, but his own line is priced on the days he played, since the bet is
  void when he does not. Each such run takes one of his other games (the same one for every
  stat), so every player keeps one number per run.

Left: top receivers are still 7-10% short and small-role backs 2-4% high. By share of targets the
miss is by position (wide receivers and tight ends in the middle of the range short, pass-catching
backs high), which a single scale cannot fix; not changed.

The four NFL leans in `bsim.dfs.CAL` were refit for the new sim (how often players who played
beat its median: catches 56%, receiving yards 53%, passing yards 53-56%, rushing yards 47-48%,
and 2-3 points lower counting active players with no box-score line): rec 0.028 to 0.15, recyds
-0.035 to 0.06, pyds 0.077 to 0.10, ryds -0.05 to -0.08. Slopes unchanged. `sim_cal.MIN_SIM_V`
NFL is 4, so results graded on the old sim do not train the curve.

Not checked against live lines: the public nflverse files reachable from the build machine carry
a different week-16 schedule from the live board, so today's lines could not be replayed. On the
live board the sim's median sat at 71% of the rushing line and 81% of the receiving line; this
fix closes roughly 5 points of that. The rest is the books pricing roles that changed this week.

### NFL catches and receptions (Dec 20 2026, later; sim version 5)

Split by what goes into a catch, receivers who played (2024-26 walk-forward): the team's total
targets match real games, but the sim gave every target band 2-3 points too low a catch rate
(7.5+ targets 61.9% vs 64.7%, tight ends 69.8% vs 71.4%, backs 76.6% vs 79.3%). `catchScale` 0.96
had been fitted on every listed player, including those who never got into the game.

| Receptions (players who played) | 2024-25 before | after | 2026 before | after |
|---|---|---|---|---|
| 7.5+ targets, level | -9.9% | -6.1% | -9.4% | -5.6% |
| TE 3.5-5.5 targets, level | -9.1% | -5.4% | -0.6% | +3.6% |
| All receivers, CRPS | 1.1079 | 1.1040 | 1.0589 | 1.0541 |
| Receiving yards, CRPS | 14.913 | 14.897 | 14.843 | 14.811 |

`catchScale` is 1.0. With it, quarterback completions ran about 4% high, so `cmpScale` 0.965
holds them where they were (-0.7% / +0.8% after). The catches lean in `dfs.CAL` went 0.15 to 0.08
(players who played beat the new median 53.6% / 53.2%). Pass-catching backs with 3.5+ targets now
run 9% high on catches; that and the top receivers' remaining 5-6% are a matter of how targets are
split by position, and the two ways tried (more weight on the top shares; a no-show's touches to
his teammates) each made the held-out season worse somewhere, so neither ships.

Receptions are a default market on the game screen's NFL pull (the scheduled pull took them from
#177). A saved market list that is exactly the old default picks them up once; a list chosen by
hand is left alone. Graded receptions show in the record's "By market" breakdowns like any other.

### NFL targets by position and recent form (Dec 20 2026, version 6)

Swept on the same walk-forward (2024-25 fitted, 2026 held out, CRPS per stat and role):
usage noise 0.35 / 0.55, rushing noise 5 / 8 and the recent-form weight 0 to 0.6. Only the
recent-form weight helped in both periods: 0.1, 0.2 and 0.3 all beat the shipped 0.4, and 0.2
was best held out (-0.32% average CRPS, lower in 9 of 11 stat groups). It is 0.2.

`tgtPowPos` then leans each position group's targets toward its top wide receivers (power 1.15)
and tight ends (1.1) and away from its top pass-catching backs (0.85), keeping each group's total.
A stronger lean (1.25 / 1.2 / 0.75) was worse held out.

| Players who played, level (sim / actual) | Start of Dec 20, 2024-25 | now | Start of Dec 20, 2026 | now |
|---|---|---|---|---|
| 7.5+ targets: catches | -13.8% | -2.5% | -11.8% | +0.5% |
| 7.5+ targets: rec yds | -12.6% | -5.0% | -13.8% | -5.9% |
| 5.5-7.5 targets: rec yds | -6.6% | -1.1% | -8.9% | -4.0% |
| RB 10+ carries: rush yds | -6.2% | -1.1% | -6.6% | -1.4% |
| QB: pass yds | +1.1% | +1.2% | +1.7% | +1.7% |

CRPS for 7.5+ target receivers' yards 23.24 -> 22.71 (fitted) and 26.81 -> 26.24 (held out). The
NFL leans in `dfs.CAL` were checked against the new sim and sit between the fitted and held-out
values, so they stay. Rerun with `scripts/nfl_role_walkforward.py`.

## Dec 20 2026 correction: NHL shootout goal counts for totals, team totals and puck lines

Earlier sections said that books leave the shootout winner's goal out of game totals, team totals and puck lines. That was wrong. Kalshi's NHL total and team-total contracts (amended Nov 2026), theScore ("all full game markets"), Pinnacle and US house rules all credit the shootout winner with one goal. The final score ESPN shows already includes it. Player goals and points never include the shootout.

What changed:
- grading: every full-game market settles on the final score. `nhl_shootout` only marks shootout games for the record.
- game_cal: NHL history uses the final score.
- bsim/nhl.py: `total` is now the final score. `total_counting` keeps the old count, for the record.
- sim.py: NHL team markets read the final margin and total. Player stats still leave the shootout out.
- teams.score_grid: `counting=False` for every market.

Effect: the full-roster sim's NHL totals rise about 0.09 goals a game, about one game in ten. Live grading had counted shootout games a goal low; for example, VGK–SJ Over 6.5 was graded a loss at 6 when books settled it a win at 7. Past rows are regraded from a backup. The NHL sim VERSION is not bumped, because player stats, which are what sim_cal calibrates, did not change.

## Dec 21 2026: IR status, confirmed goalies, blowout minutes

### NHL injury status (kept)

`bsim/data.py` `_espn_injuries` marked a player out only when ESPN's status was exactly `"out"`. "Injured Reserve", "Suspension", "Out For Season" and "Doubtful" stayed in at a 90% (or 55%, for doubtful) play chance, and an IR goalie could still be drawn as the starter. Statuses now follow `core.OUT_WORDS` / `core.status_kind`: out, doubtful, suspension, injured reserve and IR sit the player, including goalies. Questionable and day-to-day stay in. Not a level change, so NHL `VERSION` stays 6. The walk-forward already passes the box score's outs, so it does not move.

### Confirmed starting goalies (kept)

`prop_checks` and `game_report` left `goalie=` unset, so a confirmed starter was ignored and the mixture ran. ESPN's confirmed or probable starter (`probable_ids`, `probable_status`) is now mapped to the sim goalie id (ESPN id, else the name) and passed in. The Sim tab's default follows the same stamp from the scoreboard. An out, IR or suspended goalie is dropped from `starter_mixture` even if he is still named.

Walk-forward, actual starter from the goalie box vs the mixture, 150 games (12 dates in 2025-26, 6 in 2026-27), 800 runs. The mixture's top goalie was not the starter for about a third of teams.

| | Mixture | Named starter |
|---|---|---|
| Saves CRPS | 3.918 | **3.904** |
| Saves Brier | 0.1060 | **0.1049** |
| Total CRPS | 1.281 | 1.281 |
| Total Brier, Over 5.5 | 0.2428 | 0.2440 |
| Skater goal Brier, Over 0.5 | 0.1280 | 0.1281 |

Saves CRPS improved on 11 of 17 dates and saves Brier on 10 of 17. Totals and skater goals moved by about a thousandth, inside the noise of 800 runs (total CRPS better on 9 of 17, Over 5.5 on 7 of 17). The starter is wired in. NHL `VERSION` stays 6: skater props, which are what the curve fits, did not move.

### NBA blowout minutes (dropped)

The blowout cut is applied and then `f = tm / mm.sum()` rescales the team to ~240, which hands most of the cut back to the starters and adds a little to the deep bench. Reallocating the freed minutes to the 16–26 minute tier before that rescale, so the cut sticks, was swept at `blow` 0.15, 0.25, 0.35, 0.45 and 0.60. Choose set: 13 dates, 2025-11-07 through 2026-12-01, 98 games, 1,330 rotation player-games, 1,000 runs. Blowout games are final margin 15 or more (37 games, 479 player-games).

Points on those blowout games, versus the shipped rescale at `blow` 0.60:

| Setting | Points Brier | Points CRPS | Starter minute bias | Dates Brier better | Dates CRPS better |
|---|---|---|---|---|---|
| Shipped rescale, 0.60 | 0.2391 | 3.750 | +2.71 | — | — |
| Stick, 0.15 | 0.2384 | 3.749 | +2.98 | 7/11 | 5/11 |
| Stick, 0.25 | 0.2392 | 3.762 | +2.85 | 3/11 | 4/11 |
| Stick, 0.35 | 0.2381 | 3.753 | +2.71 | 6/11 | 5/11 |
| Stick, 0.45 | 0.2396 | 3.752 | +2.58 | 6/11 | 5/11 |
| Stick, 0.60 | 0.2401 | 3.757 | +2.37 | 3/11 | 6/11 |

No coefficient beat the shipped path on both Brier and CRPS in most windows. The whole slate's points Brier went 0.2379 to 0.2374–0.2382, a tie. Making the cut stick only moved a starter's average minutes in actual blowouts by a few tenths, because the cut applies on simulated blowouts and those are not every run of a game that finished as one. `blow` stays 0.60 and the rescale stays. NBA `VERSION` stays 3.

### Empty-net vs 6-on-5 on the goalie (kept, saves unchanged)

`empty_net_goals` returns two kinds of extra goal: the leader scoring into an empty net, and the trailer scoring 6-on-5 with the goalie still there. Both were stored as `eng_goals` and subtracted from goals on the goalie, and neither was added to his shots. A 6-on-5 goal is a shot and a goal against him. An empty-net goal is neither.

The save total did not move. Shots and goals against were both short by the same 6-on-5 goals, so saves (shots minus goals) were already right. The split keeps that: the 6-on-5 goal is added back to shots and left in goals against, and only the empty-net goal is removed. On a 4,000-run game the new save vector matches the old formula exactly. Saves CRPS and Brier are unchanged, so NHL `VERSION` stays 6. The unit test locks the split and the save identity.

### Posted lineups (kept, starter lift 0.25)

A confirmed inactive was not in the sim's out map, so a late scratch still played. `engine.lineup_roles` reads `feeds.parse_lineup_summary`: inactive or did-not-play is out, and a player the lineup lists as active overrides a stale out flag. Confirmed starters play (their bench play-rate no longer sits them).

Moving their minutes was swept on 8 dates (58 games, 816 rotation player-games, 700 runs), using the box score's starter flag the way a posted lineup would. Versus no lineup:

| | Minute error | Points Brier | Points CRPS | Dates both better |
|---|---|---|---|---|
| No lineup | 4.423 | 0.2390 | 3.556 | — |
| Starters play, no minute move | 4.421 | 0.2393 | 3.558 | 1/8 |
| Lift 0.25 toward 28 | **4.335** | **0.2375** | **3.542** | **6/8** |
| Lift 0.50 | 4.290 | 0.2375 | 3.529 | 5/8 |
| Lift 1.00 | 4.306 | 0.2373 | 3.537 | 3/8 |

0.25 won the most dates on starter minutes and points together. It is the default when a lineup is posted. NBA `VERSION` stays 3: the shift is small and only on games whose lineup is already in.

## Dec 21 2026, later: four checks that did not earn a change

### Pace-adjusted opponent rebounds, assists, threes (dropped)

Allowed rebounds, assists and threes were per game, so a fast pace looked like a soft defense. Dividing by the possessions the defense faced was tried on 8 dates (58 games, 816 rotation player-games, 700 runs).

| | Per game Brier / CRPS | Per possession | Dates Brier better | Dates CRPS better |
|---|---|---|---|---|
| Rebounds | 0.2457 / 1.398 | 0.2458 / 1.396 | 3/8 | 6/8 |
| Assists | 0.2467 / 1.059 | 0.2463 / 1.061 | 5/8 | 1/8 |
| Threes | 0.2210 / 0.688 | 0.2201 / 0.687 | 6/8 | 4/8 |

Assists got worse on CRPS in 7 of 8 dates. Rebounds' Brier did not improve. The per-game rates stay.

### NFL defense vs position (dropped)

`dvpRush` is 0 and receiving `dvp` is 1. Swept rush 0, 0.2, 0.4, 0.6 and receiving 0.4, 0.6, 0.8, 1.0 on 2025 weeks 8, 12, 16 and held-out 2026 weeks 7, 11, 15 (1,306 player-games, 500 runs). Receiving-yards CRPS on 2026 moved from 17.670 at dvp 1.0 to 17.664 at 0.4. Rushing-yards CRPS moved from 16.036 at dvpRush 0 to 16.029 at 0.6, and the 2025 weeks went the other way (18.513 to 18.533). Both moves are a few thousandths of a yard of CRPS, inside the noise of 500 runs. The shipped weights stay.

### Matchup factors when a line is blended (dropped)

Home/away splits and head-to-head (±8% cap) were turned off and on for NFL weeks 12 and 16 of 2025 and weeks 8 and 12 of 2026, against the closing total and spread, 200 runs. With the line blended at 0.8, dropping the factors lowered total CRPS in 3 of 4 weeks and the Over Brier in 2 of 4. Without a line, total CRPS was better without the factors in 2 of 4 weeks and margin CRPS in 4 of 4, but the gaps were about 0.05 on a 7-point CRPS. Not enough weeks agreed. The factors stay on, including when a line is blended.

### NHL power-play role (dropped)

Live ESPN power-play ice time is not in the public box scores. A player's own share of goals that came on the power play is, and his goal rate already includes those goals. Tilting shooting toward that share (weight 0.4) and putting the team total back made anytime-goal Brier worse on 4 of 5 dates, including the players with a power-play share of 0.25 or more (1 of 5 dates better). Not added. The older opponent-penalty tilt stays dropped too.

### Kalshi ask plus fee (measured, blend unchanged)

`scripts/sim_round2.py` now prices the pregame yes ask plus `pricing.kalshi_fee`, on two strikes per game, for more dates than the original four. NHL totals at 5.5 and 6.5, NBA totals near 220.5 and 230.5.

| Slice | n | Ask + fee Brier | Sim Brier | Ask + fee log loss | Sim log loss |
|---|---|---|---|---|---|
| NHL, one pass | 40 | 0.2256 | 0.2226 | 0.642 | 0.636 |
| NHL, second pass | 24 | 0.2394 | 0.2075 | 0.676 | 0.605 |
| NBA | 24 | 0.1305 | 0.1665 | 0.430 | 0.513 |

The sim beat the ask on the NHL slices and lost to it on the NBA slice. Twenty-four to forty contracts is still short of the graded sample `pick_blend` waits for, and the NBA slice says the market is the one to lean on. The 0.80 weight stays.

## Dec 21 2026: why the NBA total trails a Kalshi ask

The 24-contract NBA slice (sim Brier 0.1665, log loss 0.513, against an ask-plus-fee of 0.1305 / 0.430) is the unblended sim. `score_kalshi` plays the game from team ratings alone. It does not apply the 0.80 lean on a posted total, because a Kalshi strike is not that total.

A wider slice, 14 dates from 5 Nov 2025 to 24 Feb 2026, 46 games, 82 asks at the strikes nearest 220.5 and 230.5, 700 runs:

| | Brier | Log loss |
|---|---|---|
| Ask + fee | 0.1990 | 0.582 |
| Raw sim | 0.2269 | 0.654 |
| 50% market | 0.2081 | 0.606 |
| 80% market | 0.2015 | 0.589 |
| 95% market | 0.1995 | 0.583 |

The raw sim beat the ask on 4 of 12 dates (one of them by a lot: 11 Feb, 0.190 against 0.257). The 80% blend beat the ask on 4 of 12 as well, and sat 0.0025 behind it overall. Moving from 0.80 to 0.95 won 8 of 12 dates but only by that 0.002. Not enough to retune the blend; a day the sim is right would be thrown away.

The level is not the hole. On 131 walk-forward games (10 dates in 2025-26, 6 in 2026-27, 500 runs) the sim's total averaged 0.45 points high, MAE 14.6, RMSE 18.8. On the 46 Kalshi games the bias was +0.37 (sim 230.9, actual 230.5). Back-to-backs were +2.4 (31 games) and slow-pace games +3.8 (43 games); with an 19-point RMSE those are about one standard error.

The spread is not a clear miss either. Shipped noise (`gameSd` 3.9, `sideSd` 6.4) had the best total CRPS on a 64-game sweep, 10.855, with 81% of results inside the sim's middle 80%. Wider settings (game noise 5.0 to 6.6, or both noises scaled up) made CRPS worse and the interval too wide (86–91%). A larger 131-game pass put only 72% inside that band, so the width moves around with the sample. It is not a knob that helps on the dates where it was scored.

What was tried and dropped, 8 dates, about 60 games, 400–450 runs, judged on total CRPS and on points Brier and CRPS for rotation players:

- Stronger pace (slow games slower, fast games faster), contrast 1.15, 1.3, 1.5. Total CRPS improved on 5 of 8 dates by about 0.01. Points CRPS improved on 3, 3 and 1 of 8. The points got worse, so the pace stays as it is.
- Overtime points per team. 2025-26 linescores: 54 overtime games in 1,231 (4.4%), 25.2 points for both teams together (12.6 each; the median game was 11.3 each). The sim adds 10.5. Trying 12.6 improved total CRPS on 5 of 8 dates (10.924 to 10.916) and made points CRPS worse on 6 of 8. 8 and 14 were no better. 10.5 stays.

The gap versus Kalshi is the unblended sim's 15-to-19-point miss against a sharp price, not a totals formula that is systematically high, low, or much too narrow. When a line is up, the app already puts 80% of the weight on it. That is the number that should be compared with the ask, and on this slice it is within 0.003 Brier of the ask.

## Dec 21 2026, evening: where the prop error still is

Walk-forward reliability, several lines per player so some chances land in the 65–90% zone Justin bets. Predicted chance minus how often it happened. A negative gap means the sim was too sure.

NBA, 8 dates, 400 runs, rotation players (18+ minutes):

| Stat | 65–80% pred / hit (n) | 80–90% pred / hit (n) |
|---|---|---|
| Points | 0.730 / 0.732 (1,111) | 0.843 / 0.816 (543) |
| Rebounds | 0.731 / 0.730 (533) | 0.849 / 0.855 (400) |
| Assists | 0.746 / 0.765 (251) | 0.849 / 0.884 (318) |
| Threes | 0.765 / 0.744 (39) | 0.854 / 0.854 (192) |
| Pts+Reb+Ast | 0.718 / 0.725 (1,309) | 0.831 / 0.789 (246) |

Points and the combo are about 3–4 points too sure in the 80–90% band. Assists are about 3 points too shy there, and 4 points too shy at 35–50% (n=624). Rebounds and threes are on the number.

NHL, 5 dates, 500 runs, skaters at 12+ minutes:

| Stat | The band that matters | Pred / hit |
|---|---|---|
| Points, 50–65% (stars clearing 0.5) | n=340 | 0.556 / 0.491 |
| Saves, 65–80% | n=137 | 0.733 / 0.708 |
| Saves, 80–90% | n=117 | 0.843 / 0.821 |
| Shots, 80–90% | n=334 | 0.868 / 0.856 |

Team shots in the sim were 27.22 against 27.54 in the box score. The shot total already matches. The points miss changes sign by date: on 20 Nov 2025 the sim said a point 0.386 and it happened 0.283; on 8 Dec 2026 it said 0.390 and it happened 0.451. That is the season moving, not a knob.

NFL, nine weeks (2025 weeks 8, 11, 13, 16 and 2026 weeks 6, 9, 11, 13, 15), 350 runs. A thinner five-week slice had said lead backs were 10% low; this one does not.

| | 2025 level | 2026 level |
|---|---|---|
| RB, 10+ carries, rush yards | −0.3% (n=112) | +3.9% (n=138) |
| QB pass yards | +2.6% | +2.0% |
| WR/TE, 6+ targets, yards | +9.6% | +2.5% |
| WR/TE catches | +3.3% | +4.9% |

### Tried from that breakdown, not kept

**More bad NBA scoring nights** (`ptsLean` 0.20 to 0.28 and 0.35). Seven dates held out of the first table. Points Brier improved on 4 of 7 at 0.28 and 2 of 7 at 0.35. Points CRPS improved on 1 of 7 and 0 of 7. The 65–90% gap did not get smaller. 0.20 stays.

**A wider NBA points night** (shape 11 to 9 and to 8). Five dates. Brier improved on 2 of 5 either way. CRPS improved on 1 of 5 and 2 of 5. The 80–90% gap moved the wrong way as often as the right way. Shape 11 stays.

**A higher NBA assist mean** (3% and 5%). Eight dates. Assist Brier improved on 2 of 8 at both. Assist CRPS on 3 of 8. Pts+Reb+Ast did not improve enough to pay for that. The mean stays.

**A lower NHL goal level** (`goalLvl` 0.95 to 0.93 and 0.91). Five dates. Goal Brier improved on 1 of 5 and 2 of 5. Point Brier on 2 of 5 both times. Cutting goals made the cold dates worse and barely touched the hot ones. 0.95 stays.

**Extra noise on NHL saves** (1.2 and 2.0 saves). Seven dates. Save CRPS improved on 1 of 7 at both. The 65–90% gap did not tighten. Saves stay as the shot model draws them.

## Dec 21 2026, night: rest, travel, officials, MLB live inputs

New schedule and crew inputs, scored on earlier seasons and checked on later ones. Nothing here beat the shipped sim on the markets it prices, so nothing was wired in. NBA `VERSION` stays 3, NHL stays 6, MLB stays 1. The flat NBA back-to-back (0.75 points) and the NHL shot back-to-back (4%) were left as they are; this round did not retune them.

Team points and goals below are a walk-forward of the box scores, not a Monte Carlo. Each team-game is predicted from that season's games before it (home, the team's own scoring, the opponent's scoring allowed). A fatigue flag is added only when a coefficient fit on older seasons improves Brier and CRPS on a later season. Brier is the chance of going over the baseline prediction, with the training residual as the spread.

### NBA and NHL schedule fatigue (dropped)

What the sim already uses is one number: days since the previous game. `hrest == 1` takes 0.75 points off that NBA team and 4% off that NHL team's shots. It does not know a road back-to-back from a home one, a third game in four days, the miles, or a time-zone change. Those were built from the sportsdataverse schedule (NBA venue city) and each club's home city (NHL). Distance and time zone use the same city coordinates as `feeds.rest_travel`. Houston was added for this check; it is missing from that table.

Seasons are the file years (2024 = 2023-24). Training is 2024 and 2025 unless a row says otherwise.

NBA team points. There is no back-to-back that crosses two time zones in these four seasons (the longest, Phoenix after Minneapolis on 18 Nov 2024, is 1,278 miles and one hour). One-hour trips are about 100 team-games in a full season.

| Holdout | n | Baseline Brier / CRPS | Flat back-to-back | Flat + one-hour trip |
|---|---|---|---|---|
| 2026 | 2,201 | 0.25025 / 6.921 | 0.25067 / 6.926 | 0.25054 / 6.923 |
| 2027 to Dec 21 | 600 | 0.25013 / 6.595 | 0.25073 / 6.598 | 0.25078 / 6.597 |
| 2025, fit on 2024 only | 2,197 | 0.24993 / 6.690 | **0.24916 / 6.677** | 0.24918 / 6.677 |

The one-hour coefficient fit on 2024 was +0.08 points (the wrong way). Fit on 2024-25 it was −0.72, and on the 2026 holdout those games did score 2 points under same-zone back-to-backs (−3.71 residual against −1.77, n=100). That showed up after the fit, so the older seasons could not have priced it. East versus west flipped by season. Home versus road back-to-backs flipped too (2026: home −2.86 residual, road −1.46; 2027: home +2.18, road −3.46, n=40 and 44). A third game in four days, on top of the flat back-to-back, made 2026 worse (Brier 0.25081 against a 0.25028 baseline) and 2027 a little better (0.24981 against 0.25005). Miles of 800 or more on a back-to-back scored higher, not lower, than a short hop in 2026. None of the splits beat the baseline on both later seasons.

NHL goals, same design. One-hour back-to-backs are real (81 team-games in 2026, 86 in 2025) and two-hour ones do not occur. The flat back-to-back, which the shot term already approximates, helped both later seasons (2026 Brier 0.24402 → 0.24363, CRPS 0.9735 → 0.9724; 2027 0.24354 → 0.24240, 0.9885 → 0.9856, coefficient −0.20 goals). Adding the one-hour flag moved the coefficient to 0.00. A third game in four days was −0.005 goals. Shot volume: the one-hour flag on top of the flat term moved Brier by about 0.0002 (2026 0.24908 → 0.24885, 2027 0.24981 → 0.24953, 2025 0.24941 → 0.24930). That is the size of the power-play tilt that was already dropped, and on 2027 shots the flat term itself was worse than no fatigue term (0.24954 → 0.24981). No new schedule flag was added.

### Officials (dropped for the sim)

Pregame, checked the evening of 21 Dec 2026. NBA crews for that night's ten games were on `official.nba.com/referee-assignments` (the page says they post around 9:00am ET). ESPN's scoreboard and summary had no officials for any of those scheduled games, and had the three-referee crew once the game was final (19 and 20 Dec). The sportsdataverse schedule does not carry names. So a same-day NBA crew is available, from the league page, not from the feeds `bsim/data.py` already downloads.

NHL crews were on the ESPN summary for two of five scoreboard games about ninety minutes before puck drop, and missing for the later games and for the next day. The schedule file's `officials` column is `true` or `false`, not a name. That is not a crew for the whole slate before tip.

Historical NBA crews, for the test, came from ESPN's core officials endpoint: 4,107 of 4,126 completed regular-season games, 2023-24 through 21 Dec 2026. A referee's tendency is his prior games' free-throw attempts minus the league, shrunk by 15 games. The crew is the average of the three.

Game free-throw attempts, baseline = each team's season-to-date rate, coefficient fit on 2024 and 2025:

| Holdout | n | Baseline Brier / CRPS | With the crew |
|---|---|---|---|
| 2026 | 1,231 | 0.24962 / 6.689 | **0.24747 / 6.626** |
| 2027 | 425 | 0.24968 / 7.034 | **0.24663 / 6.958** |
| 2025, fit on 2024 | 1,231 | 0.24977 / 5.977 | **0.24819 / 5.951** |

Fouls moved the same way (2026 Brier 0.25367 → 0.24740, 2027 0.25662 → 0.24790, 2025 0.24989 → 0.24555). Game points did not. Correlation of the crew with the points residual was +0.006, +0.019 and +0.013, and the Brier stayed 0.24996 → 0.24995, 0.24984 → 0.24977, 0.25021 → 0.25030.

Player points, rotation (18+ minutes, 12+ earlier games), were checked in case foul-drawers picked up the extra free throws. The interaction of the crew with the player's own free-throw attempts per point did not move the chance of beating his average, or the 65–90% band (a line three points under his average, where the baseline sits in that band):

| Holdout | n in band | Baseline band Brier | With the interaction |
|---|---|---|---|
| 2026 | 16,557 | 0.16773 | 0.16772 |
| 2027 | 5,458 | 0.20084 | 0.20085 |
| 2025 | 16,273 | 0.17545 | 0.17544 |

The sim prices points, rebounds, assists and threes. `stat_from_text_nba` drops free-throw markets, so the free-throw win has nowhere to land. A points adjustment would have been the noise in the table above. NHL crew rates were not fit: the pregame list does not cover the slate, and the NBA result says a whistle tendency does not move the points the sim prices. The power-play goal tilt stays dropped.

### MLB (audited, nothing new kept)

The plate-appearance sim is in `bsim/mlb.py` and prices Hits, Total Bases and Strikeouts through `bsim/mlb_props.py`. Park factors and starter/lineup platoon splits are already on and were the part of the Dec 19 walk-forward that lowered game-total CRPS (2.501 → 2.457 in 2025) and beat the stats model on those props in both seasons. Temperature on home runs (`tempHR`) was already measured and left off: it helped 2025 game totals and hurt 2026. It was not turned back on.

Two inputs that sim does not have were scored on Retrosheet.

Wind, from the event-file `winddir` / `windspeed`, joined to the game log (2,429 games in 2024, 2,430 in 2023 and 2025). "Out" is +1 mph toward center and +0.6 toward a corner. Park fixed effects, so Coors is not counted as wind. Home runs per game improved on both holdouts (2024 Brier 0.24054 → 0.24038, CRPS 0.9050 → 0.9045; 2025 0.24550 → 0.24465, 0.9484 → 0.9454; about +0.022 home runs per mph out). Runs did not: 2024 got worse (Brier 0.24940 → 0.24967, CRPS 2.474 → 2.476) and 2025 was a split (RMSE and CRPS a hair better, Brier 0.24865 → 0.24872). Hits improved in 2024 and got worse in 2025. The props the sim prices follow hits and runs, not the home-run count on its own.

Bullpen fatigue: relievers used yesterday, on days the team played again the next day (game log, 2023-25, about 4,100 team-games a year). One extra reliever was +0.06 to +0.10 runs allowed the next day in the fit. Held out, 2024 improved (Brier 0.25250 → 0.25230, CRPS 1.7226 → 1.7213) and 2025 got worse (0.24997 → 0.25023, 1.7851 → 1.7865). The heavy-workload bucket (4+ relievers) was above the mean in 2024 and below it in 2025. Not added.


## Dec 23 2026 — sim calibration adoption counts games, not just prop rows

The residual and direct simulator-calibration refit gates now require at least 30 distinct
training games and 12 distinct held-out games, in addition to their existing
effective-row minimums. The holdout's paired log-loss improvement uses a
game-clustered standard error (with the weighted row-level SE as a floor), so
multiple players and markets from one game cannot masquerade as independent
evidence. The same event-blocked split remains in place. This changes only the
evidence required to adopt a new curve; it does not change any shipped
probabilities or force a calibration coefficient update. Regression tests cover
large row counts concentrated in too few games and the wider clustered error.

## Sim share, replayed on past seasons (Dec 25 2026)

`scripts/engine_weight_replay.py`: 104,554 player lines from 2,067 games, both engines on earlier games only, Over at
floor(median of his last 20) + 0.5. Squared-error gain per line, game-blocked 95% range. "Before" is a 0.25 sim share with
the old season / venue / opponent weights; "now" is 0.5 with them doubled.

| League | Season | Games | Before to now | 0.5 to 0.75 |
|---|---|---|---|---|
| NBA | 2024-25 | 274 | +0.00180 [0.00137, 0.00219] | +0.00087 |
| NBA | 2025-26 | 275 | +0.00175 [0.00134, 0.00210] | +0.00077 |
| NBA | 2026-27 | 118 | +0.00166 [0.00101, 0.00219] | +0.00100 |
| NHL | 2024-25 | 280 | +0.00151 [0.00119, 0.00182] | +0.00061 |
| NHL | 2025-26 | 260 | +0.00147 [0.00113, 0.00183] | +0.00057 |
| NHL | 2026-27 | 132 | +0.00125 [0.00075, 0.00172] | +0.00044 |
| NFL | 2023 | 194 | +0.00081 [0.00013, 0.00150] | -0.00025 |
| NFL | 2024 | 194 | +0.00156 [0.00087, 0.00228] | +0.00051 |
| NFL | 2025 | 194 | +0.00172 [0.00099, 0.00251] | +0.00064 |
| NFL | 2026 | 146 | +0.00181 [0.00074, 0.00284] | +0.00065 |

Not adopted:
- **0.75.** With the sim not told who sat out (`NO_OUTS=1`), 0.5 to 0.75 lost in the NBA (2025-26 -0.00108
  [-0.00162, -0.00056]) and proved nothing elsewhere; on real graded lines it was flat in the NBA and NFL.
- **A further correction per market** fitted on past seasons: not clear in any league this season (NBA +0.00060
  [-0.00006, 0.00128], NHL +0.00028 [-0.00008, 0.00062], NFL -0.00028).

Not told who is out, the NBA sim is no better than the stats model (2025-26: 0.2414 against 0.2387), so lineup news is
most of its value there. The sim's calibration was fitted on 2022-26 seasons; 2026-27 (NFL 2026) is the clean check.
None of this compares with sportsbook prices. On 151 real graded games the engines' gap from the books was 4% real
(range -12% to 21%), so whether they add anything to the price is still open.

## Do the engines know anything the closing price doesn't? (Dec 26 2026, nothing changed)

Closing and opening DraftKings props for every finished game this season, from ESPN's free feed
(`scripts/espn_props.py`, saved nightly on the `espn-props-data` branch). Replayed in date order on the
oldest 70% of games. **The newest 30% (NBA from Dec 2, NHL from Nov 28) has not been scored: keep it for
one final test of a rule fixed beforehand.** "Share real" is the part of an engine's gap from the closing
price that results backed up (0 = none, 1 = all), with games as the unit. (Scored since: next section.)

| | Games | Lines | Sim share real (95%) | Stats model share real (95%) |
|---|---|---|---|---|
| NBA props | 190 | 11,558 | +0.06 (-0.09 to +0.22) | -0.01 (-0.11 to +0.10) |
| NHL props | 261 | 14,410 | -0.03 (-0.16 to +0.10) | -0.05 (-0.15 to +0.04) |

The sim was told who sat out, so its row is a best case. No market was clear on its own.

**Betting the opener.** Where the stats model was 10+ points above the opening price, the NBA line then
moved its way by 1.4 points (7 standard errors, 190 games). DraftKings' vig is about 6%, so those bets still
lost 3.6% to the close and 4.6% in results. At the best early price across five US books (73 other games,
price movement only) the move was 0.7 points and the bets lost 3.4% to the close. Not adopted.

NFL lines in the feed have no prices, so NFL was not tested.

## The held-back games, scored once (Dec 28 2026, nothing changed)

`scripts/closing_line_test.py`. The rule was committed before these games were scored: the sim has shown it adds to
the closing price only if the low end of its pooled range is above 0. On the games already used it gave the same answer
as before (NBA 190 games, +0.06), so the script measures the same thing.

| | Games | Lines | Sim share real (95%) | Brier close | Brier sim |
|---|---|---|---|---|---|
| NBA props, Dec 2-27 | 155 | 9,520 | +0.12 (-0.09 to +0.32) | 0.2468 | 0.2498 |
| NHL props, Nov 28-Dec 27 | 197 | 10,672 | +0.04 (-0.16 to +0.24) | 0.2279 | 0.2309 |

**Neither league passed, so nothing changes.** The closing price beat the sim in both. The sim was told who sat out,
so this is a best case. These games are now used up: a later test needs games from Dec 28 on.

NBA threes stood out (+0.46, +0.09 to +0.84), but it is one of eight markets, was +0.02 on the 190 earlier games, and
the rule said single markets decide nothing. Worth one fresh test on games from Dec 28 on, not a change today.

## Do streaks beat the price? (Dec 28 2026, display only)

`scripts/streak_check.py`: every closing NBA and NHL prop this season with 10+ earlier games, his streak at that night's
line, and what happened. Games are the unit; "won minus priced" is against the no-vig close.

| | Props | Won | Priced | Won minus priced (95%) | At the posted price |
|---|---|---|---|---|---|
| NBA Over, 5+ in a row | 532 | 51.5% | 52.7% | -1.2% (-5.7 to +3.3) | -8.4% |
| NBA Under, 5+ in a row | 724 | 54.6% | 54.0% | +0.6% (-3.1 to +4.3) | -4.5% |
| NBA Over, 8+ of last 10 | 729 | 51.4% | 53.4% | -1.9% (-5.6 to +1.7) | -10.0% |
| NHL Over, 5+ in a row | 646 | 55.9% | 54.5% | +1.4% (-2.8 to +5.5) | -4.6% |
| NHL Under, 5+ in a row | 2,176 | 68.8% | 67.3% | +1.5% (-0.8 to +3.8) | -4.1% |
| NHL Under, 8+ of last 10 | 3,938 | 68.7% | 67.9% | +0.7% (-1.1 to +2.6) | -5.5% |

Books already price the streak in: every group lost at the posted odds. The Streaks page shows them because they are asked
for, always next to what the price needs, and nothing on that page feeds a pick or the sim.

**Live total.** Stored games Nov 11 to Dec 28 (324 NBA, 103 NFL, 333 NHL), the two teams' averages standing in for the
line, one standard deviation of the miss:

| | "On pace for" | Line for what's left |
|---|---|---|
| NBA after Q1 / half / Q3 | 29.1 / 16.5 / 10.7 | 16.3 / 13.1 / 9.6 |
| NFL after Q1 / half / Q3 | 21.3 / 13.0 / 7.7 | 13.2 / 10.2 / 7.2 |
| NHL after P1 / P2 | 4.4 / 2.5 | 2.0 / 1.5 |

So `live_scores.project_total` keeps the points scored, gives the rest to the pre-game line, and lets 12% of a hot or cold
start carry on (measured 0.10 to 0.14 through an NBA half). The carry-over was fitted on these same games and not tested
on others. It has not been compared with live lines.

## Is any version of a streak worth betting? (Dec 28 2026, one NHL trial started, nothing else changed)

`scripts/streak_signal.py`, 18,052 NBA and 23,762 NHL props. Ten ideas listed beforehand: runs of 4+, runs with minutes
behind them, fading runs without, every window agreeing, a big cushion over the line, line moves with and against, soft or
tough matchup, fading a hot last five, buying a cold one. Found on the first 60% of nights, confirmed on the last 40%, at
the closing price and again at the opener using only what was known then. **None held up in either league at either price.**

A ridge fit on all of it, refit weekly on earlier nights, betting its strongest tenth:

| | Picks | Won minus priced (95%) | At the posted price |
|---|---|---|---|
| NBA close, last 40% of nights | 1,178 | +1.0% (-2.2 to +4.2) | -4.2% |
| NBA opener, last 40% | 1,204 | +1.2% (-1.8 to +4.2) | -3.8% |
| NHL close, last 40% | 945 | +5.8% (+1.8 to +9.8) | +3.5% |
| NHL opener, last 40% | 988 | +4.8% (+0.8 to +8.8) | +1.4% |
| NHL close, last 60% | 1,419 | +2.5% (-0.6 to +5.6) | -2.8% |

NHL is the only one worth a second look, and it isn't proven: it is the best of several tries, and it lost money when the
test started earlier. So it is frozen and on trial (`scripts/streak_trial.py`, weights in `streak_trial_model.json`), scored
by the morning ESPN job on games from Dec 28 on. One look at 1,000 picks; it passes only if the low end of its edge is above
0 and it made money at the posted odds. No page shows its picks until then.

A first version of this test measured form against the closing line while betting the opener, which leaks the line move. It
made "line moved with it" look like +7%. The script now keeps the two apart, and a test checks it.

## Full-roster SGP, ladders, and what-if (Dec 29 2026)

Pricing APIs on top of the shipped full-roster trials. No change to the default
sim path: `keep_full` is off unless a caller asks for aligned arrays. Dropped
ideas from earlier rounds (NBA minutes-by-role, blowout-minute stick, pace-
adjusted opponent rates, power-play tilts, schedule-fatigue splits, officials)
were not reopened. The 0.80 market blend stays the prior.

**SGP.** `bsim.sgp.price_sgp` counts joints on one game's trial arrays
(`keep_full=True` so a part-time player's night stays on the same run index).
A 1-leg ticket equals that leg's single-leg chance. On the synthetic NBA
roster, teammate points + assists have `corr_multiplier > 1`. On the NFL
fixture, QB pass yards + WR receiving yards are positively correlated, and
more so than two WRs sharing targets.

Walk-forward, NBA 2025-26 box scores, sim built from games before each date,
8 dates 1–8 Mar 2026, 63 games, 700 runs, outs from the box score (same rule
as `scripts/sim_walkforward.py`). Lines at floor(season average)+0.5.

| Ticket | n | Joint pred | Independent | Actual | Brier joint | Brier independent | Mean corr |
|---|---|---|---|---|---|---|---|
| Teammate pts + ast (24+ min) | 124 | 0.266 | 0.249 | 0.258 | 0.1754 | 0.1740 | 1.089 |
| Same player pts + ast (28+ min) | 122 | 0.286 | 0.255 | 0.262 | 0.1768 | 0.1769 | 1.172 |

The joint is close on the mean (teammate gap −0.008). Independent Brier is a
thousandth better on the teammate tickets and a tie on the same-player tickets.
That is not a reason to drop the joint: books already shade SGP prices for
correlation, and the multiplier is the number a same-game ticket needs. No
sim coefficient was changed from this slice.

**Ladders.** `bsim.ladders` prices Double-Double / Triple-Double, NFL 100+
rush/rec, 300+ pass, 2+ TD, Anytime TD, NHL 2+ points, 3+ SOG, Anytime Goal,
and alt ladders off the same arrays. PTS+REB+AST equals PRA on every trial.
`P(TD) <= P(DD)` holds. Alt rungs are non-increasing. 1st Basket is not
priced: the NBA sim has no jump ball or first-possession sequence.

**What-if.** `bsim.whatif.resim` clones the cached context, applies minutes /
TOI overrides and IN/OUT/Q availability (the existing out map, fill_minutes,
and starter lift), and takes `market_blend_weight` from 0 to 1 (default 0.80).
The input dicts are left unchanged.

## Live re-sim, NFL weather holdout, and futures (Dec 29 2026)

Dropped ideas from earlier rounds were not reopened: NBA referee crews,
MLB wind / bullpen workload, and road / travel / timezone schedule fatigue
stay off. No UI files were touched.

**Live / halftime re-sim.** `bsim.live.resim` starts from the live score,
period and clock, the live box, NBA foul trouble, and in-game outs, then
draws the remaining portion of the game. Counting stats only go up. A
player already over the line prices at 1.0. A game with 0:00 left returns
the realized result. A large halftime lead raises live win probability and
cuts starter remaining minutes. Live ML / spread / total and player props
return fair American, decimal, and Kalshi cents, plus optional Kalshi
ask+fee edge. Inputs are not mutated. Historical NBA/NFL/NHL box files in
the repo have no period or play-by-play split, so the check is the
monotonicity and sanity tests in `tests/test_bsim_live_futures_weather.py`,
not a walk-forward on stored halftime scores.

**NFL weather (default sim unchanged).** nflverse `games.csv` already has
`roof`, `temp`, and `wind`. It has no precipitation; rain and snow stay on
the live Open-Meteo path. `nfl.weather_fx` was already in the default NFL
sim (scoring and passing multipliers, plus a pass-rate tilt). Walk-forward
on weeks 4+ of each season, each prediction from that season's earlier
weeks only. Baseline is a trailing team / opponent blend. Weather applies
the shipped `weather_fx` multipliers. Brier is P(over floor(baseline)+0.5).

Team markets, all games:

| Holdout | n | Pass Brier / CRPS | Rush Brier / CRPS | Points Brier / CRPS |
|---|---|---|---|---|
| 2024 | 448 | 0.25008 / 40.230 → **0.24847 / 40.063** | 0.25004 / 26.965 → 0.25012 / 26.960 | 0.24988 / 5.382 → **0.24848 / 5.370** |
| 2025 | 448 | 0.24997 / 38.832 → **0.24736 / 38.480** | 0.25004 / 27.408 → 0.25073 / 27.468 | 0.24922 / 5.328 → 0.24928 / 5.322 |
| 2026 | 382 | 0.24989 / 40.559 → 0.25009 / 40.577 | 0.25006 / 26.526 → 0.25006 / 26.525 | 0.24954 / 5.349 → 0.24965 / 5.350 |

Player props:

| Holdout | QB pass Brier / CRPS | WR/TE rec Brier / CRPS | RB rush Brier / CRPS |
|---|---|---|---|
| 2024 | 0.24993 / 46.010 → **0.24821 / 45.880** (n=464) | 0.25004 / 18.294 → 0.25020 / 18.310 (n=1,391) | 0.25017 / 19.978 → 0.25028 / 19.995 (n=576) |
| 2025 | 0.25016 / 46.748 → **0.24680 / 46.279** (n=463) | 0.24992 / 18.141 → **0.24940 / 18.134** (n=1,354) | 0.24983 / 20.167 → 0.25059 / 20.207 (n=593) |
| 2026 | 0.25009 / 44.624 → 0.25029 / 44.643 (n=386) | 0.25004 / 18.873 → 0.25009 / 18.876 (n=1,139) | 0.25006 / 19.688 → 0.25005 / 19.688 (n=497) |

High wind (15+ mph) cut outdoor passing in 2024–25 and the pass adjustment
helped those games (2025 QB pass Brier 0.25012 → 0.19822, n=41). Rushing
did not improve. 2026 `games.csv` has wind/temp on only 45 of 239 played
games, so that season cannot confirm the earlier holdouts. The strict bar
was a clear beat on held-out weeks across the markets the sim prices.
Passing improved; rushing got worse; 2025 points Brier ticked the wrong
way; 2026 is a tie. **No new weather script was wired in. The default NFL
sim is unchanged**, including the weather_fx path that was already there.

**Futures.** `bsim.futures.simulate` runs 10,000 rest-of-season trials for
NBA, NHL, NFL, and MLB from current standings, the remaining schedule, and
bsim team ratings. Each team gets a wins (NHL: points) distribution
(mean, p10/p50/p90), playoff probability, division / conference seed odds,
and title probability from a seeded bracket. Win-total over/under uses the
same trial counts, with Kalshi cents and optional ask+fee edge. Seeds are
deterministic. Playoff probabilities sum to the league playoff count and
title probabilities sum to 1. Clinched and eliminated clubs are forced to
1 and 0. 10,000 trials finish in a few seconds.

## NFL moneyline engine (Dec 28 2026)

`nfl_engine/` starts from the books' no-vig closing price and learns only a correction, one day of
games at a time. Checks: team ratings, form, record against the spread, rest, QB change, division.
Settings were chosen on seasons through 2018 and scored on 2019 to now (2,191 games):

| | Picks right | Log loss |
|---|---|---|
| Books | 66.5% | 0.6080 |
| Engine | 66.7% | 0.6077 |
| Team ratings alone | 63.4% | 0.6337 |

Engine minus books is +0.30 ± 0.60 per 1,000, so **it does not beat the books**. Spreads
(+0.16 ± 0.76) and totals (-0.09 ± 1.02) showed nothing either. The books' price is what gets
published until the engine's running proof reaches 20x; it stands at 1.9x.

`.github/workflows/nfl-engine.yml` locks picks before kickoff and grades them on the
`nfl-engine-data` branch. The live app does not read it.
Rerun: `python scripts/nfl_engine_backtest.py`.

## Best prices at books he can bet at, and a Kalshi version (Dec 29 2026)

BetRivers and Hard Rock have no Massachusetts license but were in the default book list, and BetRivers was the headline on
half the price-first picks. The default is now the seven licensed books. Graded lines Dec 25-28, one per bet, 95% range by game:

| Where the price was | Bets | Games | Return per bet |
|---|---|---|---|
| All books in the old list | 190 | 56 | +17.6% (+3.8% to +31.4%) |
| Massachusetts books | 99 | 47 | +11.3% (-5.9% to +28.5%) |
| BetRivers | 97 | 38 | +26.1% (+4.9% to +47.2%) |

The two lower rows are picked separately, so they add to more than 190. At the books he can use it is still inside luck.

**Kalshi (not built).** The same rule on the last saved Kalshi ask within an hour of the start (29-71 cents, 7% fee, 2.5-10%
better than four or more books, Kalshi left out): 53 bets in 33 games, -8.5% (-36% to +19%), and negative in both halves of
Dec 14-28. Every contract bought blind lost 5.0% (4,186). Faster free Kalshi polling has nothing to act on yet.

## Pre-merge pass (Dec 29 2026): parlays and ladders used the raw sim

Graded props Dec 16-28 (Overs; NBA 101 games, NHL 63, NFL 32), log loss per 1,000 against the books' consensus.

| | NBA | NHL | NFL |
|---|---|---|---|
| Shipped chance | -0.3 ± 0.9 | -1.0 ± 2.3 | +0.1 ± 4.1 |
| Raw sim | -8.1 ± 7.0 | -5.8 ± 5.9 | -14.3 ± 13.9 |
| Stats model | -10.5 ± 5.2 | -11.9 ± 7.9 | -25.0 ± 14.1 |

Where the raw sim was 10+ points over the books (5,062 lines, both sides) it said 55.9%, the books said 41.1%, and 44.4% hit.

**Fixed.** Full-roster same-game parlays (since PR #358) used those raw chances for every leg, and read every moneyline as
the away team and a home spread with the wrong sign. Legs now keep their shipped chance and the trials supply only how they
move together. The ladder is moved to meet the card at the posted line: on 16,061 graded alt lines that beat the sim alone
by 6.5 ± 5.9. A Kalshi quote is compared with the side it buys, a moved line replays the game, and a board's props all
read off one set of runs.

**Tried, nothing changed.** Ten other ways to weight the books (no Novig/ProphetX, no BetRivers, no Underdog, equal,
Pinnacle x2 or x0.5, FanDuel x2, median...): none cleared its own error. A slope and lean refit on one week and scored on the
other lost or tied in every league. NBA rebound Overs ran 3.4 ± 2.5 points under price here, but 0.5 ± 1.4 on 5,054
DraftKings closes from Oct 20 to Dec 15, so no lean was added.

**Time.** 100,000 runs of a game take about 1.5 s, so the sim isn't the slow part. Scheduled pulls get their first price
about 2.5 minutes after starting; the job log now prints how long reading and learning from graded rows takes.

## The stats model's own settings, searched and put on trial (Dec 29 2026, nothing changed yet)

`scripts/settings_tuner.py`, every Tuesday (`settings-tuner.yml`). `learn.py` refits how the numbers are mixed; nothing
revisited the settings inside the stats model. Now a fixed list of 14 is tried on three finished seasons and this one, the
best is frozen, and it is scored once on new games at DraftKings' lines. A pass opens a pull request; `tuned_settings.json`
is empty until one is merged, which is today's model exactly.

First search, error saved per 1,000 lines (opening weeks left out):

| | Best setting | 3 finished seasons | This season | Mixed 20/80 with the close |
|---|---|---|---|---|
| NHL | last 60 games, half-life 360 days (now 20 and 120) | +1.23 / +2.24 / +2.94 | +4.36 | +0.33 |
| NBA | results spread x1.08 | +0.36 / +0.34 / +0.36 | +0.56 | +0.02 |
| NFL | results spread x1.08 | +0.42 / +0.30 / +0.46 | +0.81 | no prices saved |

On 23,186 real NHL lines this season the stats model's Brier goes 0.2365 to 0.2321; the closing price is 0.2288. So it gets
closer to the books, not past them. `archive_fit.py` had found the NHL "flat past 120 days" because it read the whole log;
the app only reads 20 games, so that limit was never tested.

Three things that would have fooled it, and what stops them:
- `model.evaluate` looked up today's defense tables while pricing old games. `quiet()` blocks every live lookup.
- Remembering last season longer looked great for the NBA (+1.56), nearly all from October (+6.83; December +0.18).
  Opening weeks are left out (`SETTLE_DAYS`).
- Stand-in lines built from the same 20 games the model reads misjudged the spread setting (+0.10, real lines +0.76).
  They now come from the games either side (+0.45).

## Every final score this season (Dec 29 2026)

The nightly saving of finals works: all 3,233 finished games in the database have a score and box score. But the history began
five weeks before it was switched on, so opening day to Nov 10 was never saved: 285 NHL, 154 NBA, 136 NFL games. The score
model's last fit had 221 NBA and 230 NHL games from this season and none from this NFL season. `finals_audit.py` (from
`jobs/grade.py`, twice a day) fills that in once, then compares the last 10 days with ESPN every day. Effect on accuracy: not
measured yet; the refit after the fill keeps game_cal's own rule that a new half-life has to beat the shipped one.

## Faster open, shared downloads, app watch, and the record of flagged bets (Dec 30 2026)
Four changes from the Dec 30 review. None changes a chance, a verdict or a saved EV.

**Saved learning.** Every time the app's server restarted it read about 36,000 graded rows and refit everything the jobs had
already fit: about 3 minutes and 37 pages of rows on Dec 30, and the likely cause of the Dec 29 crash. Now each scheduled
job that learns saves the result (`learned_state.py`, 64 values, about 70 KB packed) and the app loads it. Measured on 27,598
realistic rows: learn in the app 18 s and about 360 MB at peak; load 0.006 s after one small download. Checks: a real learning
run changed 59 module values and every learned one is in the save (the rest are memos and unrelated settings); wiping the
stores and loading gives back exactly what was saved; a save from different code (hash of nine files) or over a day old is
ignored and the app learns for itself as before. Fitted curves are saved as their steps and rebuilt by the same function.

**Shared downloads.** `core.cache` let every thread that missed together fetch the same thing: 110 game-log requests for 55
players on Dec 30. Now one thread fetches and the rest wait for it (up to 90 s, then fetch for themselves; the same if the
first one fails).

**Player lookup index.** The app's one-player lookup (league, player_id, newest first) had no matching index and walked the
league's whole primary key: 558 pages, 0.8 s for a 14-game player. `supabase/fast_open.sql` adds that index and drops two
others: the player_key index (4 reads ever) and `props_snapshots_lookup` (19 MB, a copy of `props_snapshots_event_idx`
without the line; every query filters by event, at most market). Not run until approved.

**App watch.** `jobs/app_watch.py` runs with every odds pull, asks Streamlit for the app's status, and after two "down"
answers in a row opens a GitHub issue (and a push when NTFY_TOPIC is set). Known from one observation only: status 5 means
running. Not yet run on GitHub.

**Record of flagged bets.** `learn.flagged_record` scores every graded line that showed +2% EV or better at his books,
games as the unit. All graded history to Dec 30 (unweighted count from the database): 1,913 lines, 240 games, shown +6.2%,
returned +0.4% per $1, standard error 2.9. The shown figure sits at the top edge of the 95% range (-5.4 to +6.1 against 6.2), so
the markdown is 2% and tells nothing yet; the line on the Results page states the record either way. The rule: the top of
the range over the shown EV, between 0 and 1, and only after 60 games. It marks the display only. Not established: that
these bets lose. The earlier -4% figure included Bovada, which is no longer among his books.

**Sim calibration refit only when grades change (Dec 30 2026, same PR).** `sim_cal.refit_from_core` read the whole graded
table on every pull, grade and live run: 17,830 page reads at 220 ms, the largest load on the database, three times the
learning read. It now compares the newest grade time with the one it last refit on and skips the read when they match
(refits anyway after 12 hours, or when the time can't be read). Same rows give the same fit, so no result changes.

**Checked, nothing to build.** NBA rebound unders hit 2.1 points above the books' chance (two halves: +2.1 ± 1.7 and
+2.1 ± 1.3, 122 games) but returned +0.3% and +1.3% per $1 at the posted prices: inside the vig, and one of 16 groups looked
at. The sim's own calibration refit is working as built: no sport or bucket beat the current curve on held-out games by more
than 0.0004 log-loss against the 0.002 it needs.

**Lead that did not hold.** NBA overs since Dec 14, sim against books (Brier x1000, games as the unit) looked worse with a
teammate out (6.8 +/- 1.8, 69 games) than with the full team (1.9 +/- 2.6, 46 games). Split by market it is not about
absences: with the full team the sim is behind on Points (4.6 +/- 2.6) and Assists (7.3 +/- 4.1) and level on Rebounds
(-3.4 +/- 2.9) and PRA (-0.2 +/- 4.0); with teammates out it is behind by 3.5 to 13.7 in every market. The sim's average
chance matches the books' within 2 points everywhere; it differs from them by about 6 points line by line, and where they
differ the books are closer. That is spread, not a lean, and the 80/20 book/sim mix and the calibration fit (NBA slope
0.85, not adopted: +0.0004 held-out against 0.002 needed) already answer it. Nothing to build from this.
## Second odds feed and rushing Unders, both paper only (Dec 29 2026)

**PropLine trial** (`propline.py`). Prices on the main feed are pulled every 30 minutes; most good ones are gone by the last
board. PropLine's free plan returns a whole sport in one request, so it can be asked every 2 minutes in the last 45. Its answer
goes through the same `core.analyze` and `price_first.edge`, so both feeds are judged by one rule. Question to answer: do the
lines the main feed never showed make money? It has no BetMGM or Pinnacle props, so fewer lines will have four other books.
Finds are graded from `props_outcomes`; a player who isn't there after 4 days is void. Not yet run against the live service.

**Rushing yards Unders** (`rush_under.py`). Overs won 45.4% of 1,450 DraftKings lines this season, saved without prices. Before
fixing the rule, the priced record we do have was checked: Dec 7-28, 201 picks at his books, 104-97, -3.6 units (-1.8% a bet).
So the lean has not paid yet. Those games are left out; the test counts from Dec 30.
## Statcast in the MLB sim (Dec 30 2026, nothing changed)

`scripts/statcast_trial.py`, data through pybaseball. The sim got the same box-score lines with luck taken out: hits by
type blended with what each batted ball's exit speed and angle usually become, strikeouts blended with what the
player's swinging strikes, called strikes and fouls usually become. Tables fitted on 2024, blend picked on 2025 (971
games: 0.3 for both), then 2026 scored once. The rule was committed before any data was downloaded: the average gain
over the three markets the app prices needs a 95% range above 0.

| 2026, 1,961 games from May | Lines | Brier now | With Statcast | Gain (95%) |
|---|---|---|---|---|
| Hits | 70,592 | 0.20080 | 0.20078 | +0.00003 (-0.00008 to +0.00014) |
| Total Bases | 35,296 | 0.22454 | 0.22442 | +0.00012 (-0.00003 to +0.00027) |
| Strikeouts | 11,766 | 0.22792 | 0.22794 | -0.00002 (-0.00059 to +0.00055) |
| **All three** | | | | **+0.00004 (-0.00017 to +0.00025)** |

**Did not pass, so nothing changes.** The strikeout gain seen on 2025 (0.22736 to 0.22610) did not repeat. Home runs,
which the app does not price from this sim and the rule left out, gained +0.00011 (+0.00003 to +0.00018): real-looking
but about 0.1% of the Brier score. Worth testing on 2027 games only if home run props are added. 2026 is now used up
for this question.
## Highest chance of hitting without giving up price (Dec 30 2026, display only)

He asked for every way to get props and moneylines hitting as often as possible without giving up anything major. The list
(calibration by sport and market, alt lines, steadier stats, sim and books agreeing, minutes, small-sample shrink, officials,
rest, weather, closing price as the yardstick, short parlays) was checked against this file first. All of it is built or was
tested and dropped above, and the closing price still beats the sim, so nothing there was reopened. What was missing is a
way to read the one list that is chosen on price by chance of hitting.

**Built.** Best prices has a second order, "Most likely to hit" (`price_first.likeliest_per_bet`). Every line still pays
2.5-10% more than the other books say it is worth; the order only puts the ones those books rate likeliest first and shows
that chance. Where one bet qualifies at two lines it keeps the likelier one, not the bigger edge. No chance, verdict, stake,
alert or saved value changes.

Graded picks at his seven books, Dec 25-29, last saved price, one per bet, split by the other books' chance:

| | Picks | Games | Books said | Hit | Needed | Return per bet (95%, by game) |
|---|---|---|---|---|---|---|
| Likeliest third | 40 | 32 | 61.5% | 65.0% | 59.1% | +9.5% (-16% to +35%) |
| Middle | 40 | 29 | 56.5% | 55.0% | 54.2% | +1.2% (-21% to +23%) |
| Least likely third | 40 | 27 | 50.5% | 42.5% | 48.8% | -5.6% (-45% to +33%) |
| All | 120 | 59 | 56.1% | 54.2% | 54.0% | +1.7% (-17% to +20%) |

The likeliest third hits more often, which is all the order promises. Whether it also pays more is not shown: every range
covers zero and the thirds were cut after the results were in. No bet in the record had two qualifying lines, so the two
orders hold the same 120 picks and share one record; a separate one would add nothing. The whole record is +1.7% now
against +11.3% on 99 picks a day earlier, still inside luck.

Not tested: alt lines as their own list. They rarely have four other books, so almost none qualify.


## Who gets an absent player's minutes (Dec 30 2026)

Checked on 823 real games (public box scores, sim rebuilt from what was known that morning, the
real absences given to it): 261 from 2024-25, 374 from 2025-26, 188 from 2026-27. NBA only.

**What was already right.** Regulars' points, rebounds, assists and threes were close to zero error
on nights a big rebounder or passer sat, so no extra per-minute bump was added (same finding as `vacU`).

**1. Position (changed, `posTilt` 0.4, `posPad` 30).** Minutes were handed out by role only. In all three
seasons a 12-22 minute man at the absent player's own position played 1.4 to 2.1 minutes more than the
sim said, while the other positions got a little too much. Strength was picked on 2024-25 and 2025-26;
2026-27 was scored once. CRPS improvement, 12+ minute players, z by game in brackets:

| Players | Minutes | Points | Rebounds | Assists | Pts+Reb+Ast |
|---|---|---|---|---|---|
| 2026-27 (held out), same position as a 20+ minute man out | +1.00% (2.4) | +0.24% (1.4) | +0.20% (0.8) | +0.09% (0.5) | +0.31% (1.4) |
| 2026-27 (held out), any 20+ minute man out | +0.63% (2.5) | +0.24% (2.2) | +0.17% (1.2) | +0.09% (0.8) | +0.28% (2.1) |
| 2026-27 (held out), every game | +0.27% (2.3) | +0.12% (2.0) | +0.03% (0.4) | -0.01% (-0.1) | +0.11% (1.6) |

Stronger settings (0.8 and up with no pad) made minutes and points worse in both fitting seasons.

**2. Questionable players (fixed, `qPlan`).** On the runs where a questionable player sat, everyone's
minutes were stretched by the same percentage, which gave starters about 3 minutes and 1 point too many
and the bench about 2 minutes too few. Those runs now use the same plan as a player listed out. Real
sitters (26+ minutes) handed to the sim as questionable, teammates scored on the runs he sat:

| Season | Minutes CRPS | Points | Rebounds | Assists | Pts+Reb+Ast | 26+ min teammates, actual minus sim minutes |
|---|---|---|---|---|---|---|
| 2024-25 | +7.1% | +0.8% | +1.8% | +0.9% | +1.6% | -2.77 -> +0.02 |
| 2025-26 | +8.0% | +1.2% | +1.5% | +0.4% | +1.9% | -2.84 -> -0.33 |
| 2026-27 | +11.2% | +1.8% | +3.4% | -0.5% | +2.5% | -3.60 -> -0.69 |

This covers only the runs where he sits, about 1 in 4, so the effect on a posted price is about a quarter of that.

**3. Confirmed active (fixed, NBA and NHL).** Once the posted lineup had a questionable player active, the
sim still sat him in about a quarter of its runs and cut his minutes. The lineup now settles it. A
what-if marked Q still keeps him questionable (`force_q`).

Not changed: the NHL gives teammates no extra shots on the runs a questionable skater sits. The NFL
already leans an absent player's targets and carries toward his position (`vacPos`).

## NFL prices kept outside the database; code check (Dec 30 2026, nothing in the sim changed)

`scripts/nfl_closes.py`, every morning (`nfl-closes.yml`), file on the `nfl-closes-data` branch. For each finished NFL
game it copies what the board pulls already saved: the books' no-vig chance on the last board before kickoff, the last
saved look at the line with its age, the best price, the stats model's and the sim's chance, and the result. No odds
credits. A saved game is never replaced by a thinner copy, so games stay after the database is trimmed.

First file: 35 games (Dec 13-28), 7,909 graded sides, 4,306 of them on a board pulled inside 90 minutes of kickoff.
ESPN's free feed has no NFL prices, which is why NFL had not been set against the books before.

First read, Overs on yardage and reception props, pushes left out. This is the sim's number as saved before the game
(before its learned Over/Under lean), on every posted line, so one player's ladder counts several times:

| | Games | Lines | Brier books | Brier sim | Sim share real (95%) | Over hit | Books said | Sim said |
|---|---|---|---|---|---|---|---|---|
| Board inside 90 min | 20 | 2,021 | 0.2455 | 0.2538 | +0.20 (-0.28 to +0.68) | 0.510 | 0.500 | 0.454 |
| Any board | 35 | 3,557 | 0.2460 | 0.2551 | +0.25 (-0.09 to +0.59) | 0.505 | 0.499 | 0.445 |

The books beat the sim, as in the NBA and NHL. The sim sits about 5 points low on Overs (rushing yards 8 points:
0.417 said, 0.507 hit, 1,015 lines). Graded rows are players who played, and the sim prices a questionable player's
chance of sitting, so part of that gap is expected; the learned Over/Under lean is the piece meant to take up the
rest. 35 games is too few to change the sim on. Read it again at about 80 games.

Code check the same day: every file compiles; every module imports, and the scheduled jobs' modules import with only
`jobs/requirements.txt` installed; every name `app.py` takes from `from core import *` exists; every script a workflow
runs exists; the two injury-status word lists match. Lint (pyflakes, ruff bug rules) found no errors. Two harmless
leftovers were tidied: a local named `same_team` that hid the imported function inside `leg_corr_kind`, and a
`client = client` line in `kalshi_portfolio.clv_for_bets`.

## Similar players against this opponent (Dec 31 2026, nothing changed)

Prop apps show how players like him did against tonight's team. `scripts/similar_players.py` asked whether that beats the
price: same position group, similar average (within 25%) and minutes (within 6), 5+ of their earlier games against this
opponent. 491 NBA games since Oct 20, 19,493 closing props, 15,885 with enough similar games. The rule was written before
looking; first 60% of nights to find, the rest (from Dec 9) to confirm. "Edge" is won minus the no-vig close.

| Bet the way it points | First nights: bets, edge | Last nights: bets, edge | Last nights at the posted price |
|---|---|---|---|
| They ran 8%+ over or under their averages | 5,110, 0.0% (+/-1.5) | 4,730, -0.2% (+/-1.4) | -5.8% |
| 15%+ | 3,245, +0.3% (+/-1.8) | 2,661, -0.6% (+/-2.0) | -7.1% |
| 70%+ or 30%- of them cleared the line | 2,584, +1.1% (+/-2.0) | 2,331, -1.0% (+/-2.3) | -7.8% |

Correlation with the result the price missed: +0.004 at the close, +0.005 at the opener. The books already have it. Not
added to the sim, the grade or the picks.

**Display changes the same day, no pick changed.** The hit rate's color is now judged against what the price needs, and is
green only when the app's own chance clears the price too. On a saved Spurs-Hornets board (442 props) 175 showed green
under the old 55% rule; 12 do now. Research has a "Both sides" panel built only from facts already on the card.

## Which checks earn their place, and does the app's EV pay? (Dec 31 2026, no pick changed)

**Explore hid most of the night.** It kept 80 props per league and stopped, so on five NBA games from Dec 30 it showed 80 props
of one game and none of the other four (444 of 524 hidden). The limit is gone.

**App's EV against results**, every graded two-sided line Dec 14-30 with a price, 65,700 lines:

| App's EV | Lines | Return at the posted price |
|---|---|---|
| Zero or less | 55,711 | -5.9% |
| Above zero | 10,014 | -2.8% |

A positive EV loses about half as much, but it still loses. At 5%+ EV and a 55%+ chance, Dec 14-23, the app said 61.7%, the
books 57.5%, and 54.5% won. So the PLAY rules were not loosened.

**The blocking checks**, NBA Dec 18-30, 98 games, won minus the books' chance in points (95%):

| Check | Passed | Failed |
|---|---|---|
| Last 5 | -0.8 (1.7) | +0.6 (1.2) |
| Last 10 | +0.1 (1.9) | 0.0 (0.9) |
| Season | 0.0 (2.0) | 0.0 (1.1) |
| Head to head | -0.5 (1.9) | +0.3 (1.2) |
| Teammates out | -0.7 (1.9) | +0.4 (1.0) |
| Opponent defense | +0.5 (1.0) | -0.9 (1.9) |

None separates winners from losers. No PLAY has been graded since Dec 16. On seven Dec 30 boards (2,234 lines) no line came within one
check of passing; with the five hit-rate checks shown but not blocking, one would have (Warriors +4.5 at +100). Left as is.

**Unders at the close.** On DraftKings closes since Oct 20 NBA PRA Unders won 2.5 and 1.6 points more than priced (first 60%, last
40% of nights), rebounds 1.0 and 2.2, NHL assists 1.2 and 2.5. Every one still lost at the posted price (-1.7% to -5.2%), and the
app's blend of books showed no such lean on NHL assists or NBA points, so no lean was added.
