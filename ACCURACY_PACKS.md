# Accuracy packs

Stack: merge order is **#20 (watchlist-alerts) → #21 (bankroll-exposure) → this PR**.
This branch is stacked on `bankroll-exposure`; do not merge it into `main` directly.

## Pack 1 — Correctness
- `graded_rows` globally time-sorted (newest first); `learn()` refit note in
  `LEARN_REPORT["refit"]` (refits every `process_game`, graded picks/line history cached 6h).
- Absolute staleness caps for Justin PLAY: Kalshi ask 45m, board/odds/injury 60m
  (`profiles.JUSTIN`, `gates.evaluate`); live `core.analyze` drops uniformly old quotes
  (historical huge `stale_min` bypasses).
- Calibration: zero-sample shrink 20% model / 80% pure `prob_market` anchor;
  Justin consensus excludes Kalshi; one canonical probability
  (`p_canonical`/`prob_canonical`/`true_prob`) used by gates, Kelly, edge, parlays.
- NHL shootout excluded from totals/spreads/team totals in `bsim.nhl`
  (`score_count`/`margin_counting`), `teams.score_grid(counting=True)`, and light `sim`;
  moneyline keeps shootout winner. Grading already did this and was verified.
- Alt-tail calibration taper in `bsim.dfs.calibrate`; monotone ladders now include
  `p_cal`/sim; per-game seeds (`bsim.common.game_seed`, `sim.game_seed`).
- Sequential empty-net model (margin state updates, pull re-evaluated).
- Close snapshot must be within 90m of start; CLV reports eligible + coverage.
- Kalshi: event-date matching (ET), NO-only asks kept, surname-collision guard,
  fetch timestamp on quotes/orders.
- `side == "No"` grading/hit rates; tied NFL moneyline pushes (verified + tested);
  pushes excluded from hit rates.
- Defense rank denominator/percentile, pace-normalized allowed, shrinkage;
  symmetric Under-vs-leaky-defense gate.
- Questionable mixture `qMix` wired in engine for NBA/NHL/NFL (on/off + reduced
  minutes/TOI/usage, conditional played masks; NFL QB no longer forced to play).
- Smaller cluster: season split (current season), as-of cutoff, Kalshi fee at
  stake/contract count, depth-unknown cap, Justin EV margin (2pp), NB volume,
  injury delta at context-adjusted mu, NHL saves ENG/OT + questionable starter,
  NFL OT TD scorer, dead `CALIBRATION` removed, README example PIN removed
  (value not reproduced here).

## Pack 2 — Validation
- New `validation.py`: expanding-window multi-fold walk-forward scoring final
  `p_cal`/canonical, frozen newest 15% slice, reliability/ECE/log-loss/Brier
  overall and by sport/market/price bucket. Minimal Record UI surface in `app.py`.
- Hierarchical calibration pooling: (sport, market) → sport → global parents in
  `learn.fit`/`learn.calibrated`.
- Platt L2 regularization toward identity; isotonic Beta/neighbour smoothing +
  re-monotonization.

## Pack 3 — Model
- Intermediate single-mu step (not a full refactor): all multiplicative context
  scales (env, pace, defense, weather, role, blowout, rest, return, mateback,
  luck, NHL role, targets, defout, mates, starter) are applied **once** to form
  `mu_adj`; individual scaled checks are removed from the blend and replaced by
  the single adjusted projection. Hit-rate slices remain evidence. Deferred:
  full refactor where every check (including hit-rate slices and volume) is
  derived from one generative mu — too risky without live graded data to
  re-tune blend weights; `mu`, `mu_adj`, `context_scale` are returned for audit.
- Minutes uncertainty widens SD / NB phi (`minutes_cv`).
- SGP combos from component stat/score events at posted lines, canonical leg
  probabilities, 100k runs for small-p/small-joint tails.
- Exclude Kalshi from Justin consensus (above); date recency half-life;
  H2H/defense gate symmetry; pace feature; weather gusts continuous
  (model, teams, bsim NFL + Open-Meteo gusts fetch).
- NHL skater-injury shot impact (team shots fall by 35% of lost share);
  NFL starter sitting in blowouts (usage cut for high-share players).
- Sim `CAL` refit: **deferred — no local graded/sim backtest dataset in the
  workspace** to refit honestly. Existing CAL kept; alt-tail taper fixes the
  floor artifact without inventing coefficients. Refit once graded rows with
  sim probabilities are exported.

## Deferred / caveats
- Full single-generative-mu refactor (see above).
- Sim CAL refit (no data locally).
- Injury timestamp is board-pull time; injury list itself is cached ≤15m, so
  age may be understated by up to that cache window (cap is 60m).
- Validation recalibrates only rows saving both model and market probabilities;
  other rows are scored as saved (reported in `validation.walk_forward` note).

## CI paste-in (workflow files return 403 for GitHub Apps)
Add to `.github/workflows/tests.yml` test list / compile list:
```yaml
          python tests/test_accuracy_correctness.py
          python tests/test_accuracy_validation.py
          python tests/test_accuracy_model.py
```
And add `validation.py` to any explicit `py_compile` file list, e.g.:
```yaml
          python -m py_compile validation.py core.py learn.py gates.py kalshi_client.py model.py teams.py sim.py app.py
```
(Plus the earlier stacked PRs' paste-ins: #20 watchlist/signals, #21 bankroll.)

## Dec 18 2026 — review of the graded boards

Data: every graded board row in `props_outcomes`, Dec 12-17 2026: 17,127 graded rows, 73 games
with a market number (NBA 35, NHL 30, NFL 4, plus a few college games). Scores below count one
(game, player, stat) once, as `learn.group_weights` does, and intervals resample whole games.
Six days is a small sample. Nothing here was tuned to it; each change is either a fault in how
a number was built or a rule the data rejects by a wide margin.

### What the record says
- **The books' no-vig number is the best single forecast and it is well calibrated.** NBA lines
  the books made 67% favourites hit 65%, 62% hit 61%, 57.5% hit 59%. NHL was the same or better.
- **The app's own number matched the books from the Dec 16 code on** (Brier 0.2411 vs 0.2412 on
  16 NBA games). Over all six days it was worse than the books in every sport (NBA props
  +0.0013, NBA team lines +0.0057, NHL props +0.0025, NFL props +0.0054), nearly all of that
  from boards pulled before Dec 16.
- **The stats model's disagreement with the books carried no measurable information.** Given the
  books' number, the model's deviation earned a weight of 0.02 (standard error 0.12) across all
  sports. The 47% share it was getting on a well-graded bucket is about four standard errors
  above that; 20% is inside the range. No single check (projection, last 5, last 10, season,
  head-to-head, home/away) did better: each was between -0.15 and 0.00. The sim and the stacked
  projection were the only positive ones (+0.12 and +0.07, neither clear of zero).
- **Ranking by the app's edge picked the worst bets.** NBA, top 10 a day by EV on the app's
  number: 33% hit, -14% return. Top 10 by the books' chance: 75% hit, +7%. Sixty bets each,
  mostly from boards pulled before Dec 16. Change 2 below shrinks the model-driven part of
  that edge; the ranking rule itself was not changed.

### Changed
1. **Off-market feeds** (`core.off_market_books`, `core.drop_off_market`, in `analyze`).
   Polymarket's player props on two NBA boards sat 20 points under every other book on the Over
   (0.28 vs 0.49, 291 lines), pulling those fair chances down 1.7 points on average and up to 10.
   Its team lines on the same boards matched. A book whose median distance from the middle book
   is 8+ points over 6+ lines of a board is now left out for that kind of line. Across 2,451
   book x board x kind groups this flags three: the two Polymarket boards and one stale
   sportsbook board; the 99.5th percentile is 4.2 points.
   Honest note: on those two games the bad feed happened to point the right way (Unders hit),
   so this does not show as a scoring gain in the six days. Polymarket's own number scored
   0.2415 against 0.2345 for the other books on the same lines.
2. **Model share** (`learn._shrink`, `learn.fit`). The model's share of the shipped number no
   longer climbs from 20% to 50% as graded bets accumulate. It is 20% at any sample size, and
   `pick_blend` is judged against that 80/20, not 50/50. Replaying the saved pre-guard numbers,
   keeping 40% of the app's move away from the books (what 20% instead of ~47% amounts to)
   scored better than keeping all of it in every sport: NBA 0.24296 vs 0.24322, NHL 0.23112 vs
   0.23184, NFL 0.24872 vs 0.25130.
3. **Sim calibration refit in Over space** (`sim_cal.samples`). A board saves both sides of each
   line; in the bet's own space those rows are mirror images and the intercept came out exactly
   0.0 on every refit, so the sim could never learn that it leans to one side. Replayed on the
   real rows: before, alpha 0.000 / beta 0.893, holdout log-loss 0.67546 vs 0.67552 (no gain);
   after, alpha +0.060 / beta 0.911, 0.67440 vs 0.67552. That is still under the adoption
   margin (0.0044), so nothing is adopted yet. The gate was not loosened.

### Checked and left alone
- **Trimming single odd quotes from the consensus** (median, drop books 6-10 points from the
  median, winsorize): each scored worse than the plain weighted average, 0.24136-0.24141 vs
  0.24128, the 8-point trim worse in 99.8% of resamples.
- **Re-weighting books.** No book's deviation from the others predicted results (all |z| < 2
  apart from one small European book, negative). Pinnacle at 1x, 3x and 5x scored the same.
- **Sim CAL slopes.** Per-bucket fits on raw sim numbers (0.42-1.05) are in line with the shipped
  slopes; a leave-one-game-out refit scored worse than current CAL (0.2427 vs 0.2410).
- **Grading.** 15,904 Over/Under rows agree with their saved result. The props graded at zero
  (Keegan Murray, Reed Sheppard, Brook Lopez and others) were real: 12-27 minutes, no points.
- **Guard temper.** Pulling halfway to the books was best on the Dec 16-17 boards (0.24094 vs
  0.24103 at full strength, 0.24120 at the books); too close to call, left to the learner.
- **Unders.** NBA Overs hit 48.7% against a 49.6% market; Novig and ProphetX priced Overs 1.1
  points under the sportsbooks. Not clear of noise yet. The nudge learner is the place for it.
