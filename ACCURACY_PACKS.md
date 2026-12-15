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
