# Engine intelligence and validation

## Existing point-in-time archive

The app already persists the core evidence needed for honest evaluation:

- `props_picks`: highlighted pre-game picks, their model probability, calibration fields, simulation probability, component checks, price, and board timestamp.
- `props_outcomes`: whole-board graded outcomes, including the shipped model probability, market probability, simulation probability, component checks, actual result, and grading timestamp.
- `props_snapshots`: timestamped sportsbook market snapshots with line, no-vig fair probability, best price/book, and book count.

The Engine Health page reads these existing tables. It does not duplicate them into another growing archive or add a new odds API call. Reads are sport-filtered, cached for five minutes, capped at 5,000 outcome rows and 10,000 market snapshots, and limited to the most recent 120 days.

## Metrics and guardrails

- Brier score, log loss, and expected calibration error use the saved model probability and graded result.
- Hit rate is shown beside its 95% Wilson interval scaled to distinct games (not raw prop rows) and the average predicted probability; it is not treated as proof of value.
- Stored model-check component probabilities are scored independently so weak components can be identified without changing the live blend.
- ROI uses a one-unit flat stake only where American odds are present. Pushes and unpriced rows are excluded from the denominator.
- Effective sample status counts distinct games, not alternate lines: fewer than 50 games is thin, 50–199 is early, and at least 200 games plus 200 predictions is meaningful.
- Same-line CLV compares the saved market probability with the latest matching no-vig market snapshot strictly before tip.
- Pre-game line movement compares the first and last timestamped line for the same event/player/market/side contract. It is reported in stat points and never treated as a probability adjustment. It requires the same sport, event, market, player/team, side, and line. Missing closes are omitted, never imputed.
- Low/middle/high line bands are quantiles within each sport-market; unlike stat units are never mixed.
- Miss review reports observed over/under misses and missing probabilities. It does not invent injury, matchup, or role explanations.

## Shadow Trainer policy

The existing Shadow Trainer remains isolated from live probabilities. Market-specific reports are diagnostics; no market, line band, or challenger is promoted based on hit rate alone. Continue using event-blocked / time-ordered out-of-sample comparisons against both the current model and the market. Require adequate distinct-game samples, calibration guardrails, and explicit approval before changing production probabilities.

## Role-Shift Radar

Role-Shift Radar remains a research signal. It uses already cached game logs and is not applied as a live probability multiplier. A future role-shift challenger should persist a point-in-time feature snapshot at prediction time, then be tested on later outcomes only. Never reconstruct a pregame role signal from postgame stats.


## Role-Shift Shadow experiment

At board-pricing time, player props receive a compact `_meta_role_shift`
snapshot in the existing `props_outcomes.book_probs` metadata. The snapshot
uses the already-cached `props_player_game_logs` rows, includes only games
whose calendar date is strictly before the target event date, and records
whether the player had a sustained opportunity increase/decrease, mixed
signals, or adequate history without a detected shift. The signal direction is
market-specific (for example, NFL receiving yards follow targets, not carries). Same-day games are excluded conservatively, timestamps are normalized to UTC,
and date-only log rows are rejected because they cannot prove final-before-tip ordering.

The scheduled Shadow Trainer reads only graded rows with these saved features
from a bounded 120-day window, with the report cached for six hours to avoid repeatedly scanning the archive. It groups by sport, market, and role direction,
holds out all events on each calendar day together, and learns a shrunk,
maximum-three-percentage-point residual correction from earlier days only.
It then compares the adjusted challenger with the unadjusted challenger, live
model, and market on identical later test rows. A role-direction group needs
at least 50 prior distinct games to begin testing and at least 200 distinct
test games to be meaningful. The no-shift group is a control and cannot pass
the promotion gate.

This is a research experiment, not an automatic model change. No live
probability, rating, recommendation, stake, or alert reads the role snapshot
or adjusted shadow probability. A passing report is only evidence for a
separate review; explicit approval and independent validation are still
required before any production change.


## Price-aware value and long-shot discovery

The pure `value_discovery.py` helper evaluates a candidate only when its model
probability and executable American price are valid. It reports the price's
break-even probability and expected net return per one-unit stake. A market
edge is reported only when the caller supplies a same-contract, no-vig market
probability; candidates without that comparison are not admitted to the value
ranking. Long-shot value is a separate label for positive-odds candidates with
model probability at or below 35%, positive expected value, and positive
no-vig market edge. It is not a hit-rate ranking or a promise of profitability.

A caller may supply a conservative lower probability bound from a validated
uncertainty model; the helper reports its implied conservative expected value
without manufacturing a confidence interval. Missing, stale, malformed, or
non-comparable prices/probabilities are omitted rather than guessed. This
helper is research/presentation-only and does not alter production probabilities,
existing five gates, verdicts, stakes, or parlay selection.


The Tonight board now exposes these diagnostics in a collapsed **Value Finder &
Longshot Radar** panel. Its adapter calls the engine's canonical probability
resolver and no-vig market-anchor resolver for each saved board row, then
uses the row's executable best American price. Rows missing any of those
inputs are excluded. The panel is read-only: it cannot add a pick, bypass a
gate, alter ranking, or enter a parlay automatically.

## Opportunity-first challenger

The history-trained Shadow Trainer already models player opportunity before
per-opportunity production (minutes, time on ice, targets/carries/attempts,
plate appearances or batters faced), with league-prior shrinkage and
walk-forward grading. This is the preferred research path for opportunity
intelligence. Keep it shadow-only until it beats the shipped model and
same-contract market on identical, time-ordered, event-blocked test rows.

## Model tournament and promotion

Compare the production model, history-trained challenger, role-shift challenger,
and market baseline on identical held-out events. Report Brier score, log loss,
calibration error, distinct-game sample size, and market-relative performance.
Do not promote on hit rate or ROI alone, and do not tune thresholds on the test
fold. A challenger remains research-only until the existing promotion criteria
and explicit approval are satisfied. Paid feeds are optional inputs, not a
substitute for point-in-time timestamps, source reconciliation, and validation.


## Shadow-only learned game dependence

`sim_dependence.py` provides a conservative Fisher-z-shrunk estimator for
pairwise correlations between point-in-time player-stat residuals and a
separate fitter for line-conditioned pick-outcome residuals.

`scripts/export_sim_dependence.py` is a read-only adapter for the existing
Supabase archive. It rehydrates completed pregame boards and joins saved model
means to same-day player-game logs by league/date/player key when the match is
unique and the player actually played. It also reads settled `props_outcomes`
rows with saved pregame shipped probabilities, results, and timestamps. The
latter uses `prob` (the canonical probability actually used by the app), not
`model_prob` (the raw stats-model output), to produce standardized Bernoulli
residuals `(win/loss - prob) / sqrt(prob * (1-prob))`; repeated snapshots are collapsed to the
latest pregame snapshot per event/player/market/side. Exact same-market
Over/Under pairs are excluded because their outcome residuals can be
mechanically opposite at the same line. This is an outcome-dependence signal,
not a raw-stat correlation.

The event fitters reject post-start predictions and events at or after the
training cutoff, require a minimum number of distinct shared events, shrink
toward a prior, and cap correlations. Misaligned columns and malformed
timestamps are rejected rather than silently truncated or accepted.

### First chronological archive diagnostic

The connected archive currently covers 317 games across five sports from
December 12, 2026 through January 2, 2027. A first chronological diagnostic
used December 12–25 for fitting and December 26–January 2 as the untouched
holdout. The holdout contained 2,276 NBA and 648 NHL event/market-pair
observations across 76 and 12 eligible market pairs respectively. On
train-standardized event-level residuals, a shrunk bivariate Gaussian
dependence diagnostic reduced mean joint Gaussian NLL by 0.0586 for NBA and
0.1976 for NHL versus the independence baseline; 63.4% and 79.6% of the
event-pair observations improved.

A second, shorter rolling split trained on December 12–19 and held out
December 20–January 2. It produced 4,036 NBA event/market-pair observations
across 76 market pairs, with mean Gaussian NLL gain of 0.0528 and 63.9% of
event-pair observations improved. NHL did not meet the 30-game training
minimum in this earlier fold. The two folds are overlapping in their
holdout windows, so they are directional robustness checks, not independent
replications.

This is encouraging evidence that the archive contains repeatable
cross-market residual structure, but it is not a discrete prop-probability
log-loss, Brier, ROI, or parlay-calibration result. Event-pair observations
within the same game are correlated, the holdouts are short, and the current
export has limited retained raw-stat board payloads. These results justify
continued shadow evaluation only; they do not justify applying the
correlations to live picks.

The reproducible read-only diagnostic is
`scripts/walkforward_sim_dependence.sql`. Run it against the Supabase
archive to regenerate the first split. Next validation should use multiple
rolling temporal folds, block-bootstrap confidence intervals by game, and
discrete joint-probability scoring on held-out picks before any production
promotion.

Run `python scripts/export_sim_dependence.py --cutoff 2027-01-01T00:00:00Z`
in an environment with the repository's Supabase credentials to produce raw
stat and pick-outcome reports. Neither report is imported by `sim.py`,
changes live simulation draws, or writes to Supabase.

## Reusable rolling dependence validation

`sim_dependence_validation.py` adds a reusable event-blocked rolling-fold
evaluator for the raw-stat residual experiment. Each fold fits only events
strictly before `train_end`, then scores a later disjoint interval
`[train_end, test_end)`. It reports train/test game counts, eligible
market/side pairs, held-out event observations, Gaussian NLL gain versus
independence, and the fraction of held-out event-pairs improved. Events are
aggregated before scoring, so multiple player rows do not masquerade as
independent games.

This makes repeated chronological checks reproducible without hand-editing
the SQL split. Folds can still overlap across runs; pair observations within
one game are correlated. The metric remains a Gaussian residual diagnostic,
not discrete joint prop probabilities, Brier/log loss, ROI, or parlay
calibration. Keep it shadow-only. Before any SGP use, validate discrete joint
probabilities against an independence baseline on untouched event blocks,
with game-block uncertainty intervals and marginal calibration checks.

## Discrete joint-probability validation (shadow)

`sim_joint_validation.py` adds an event-blocked two-pick evaluation for the saved pregame probability archive. It fits point-in-time standardized Bernoulli outcome-residual dependence on earlier games, maps that shipped-probability residual correlation to a valid Bernoulli joint table for each pair's actual shipped marginals, and scores the four joint outcomes against the independence baseline. It reports held-out game-level log-loss and multiclass Brier-score gains with game-block bootstrap intervals.

Each game is averaged to one score before aggregation/bootstrap, so games with many eligible player pairs do not dominate the nominal sample size. Only different-market pairs are evaluated; marginal probabilities are held fixed to isolate dependence. The implementation uses deterministic quadrature and bisection rather than treating Bernoulli residual correlation as latent Gaussian correlation.

This is a challenger diagnostic, not a production SGP model. It evaluates two-pick combinations only, uses exact two-pick Bernoulli joint tables, and does not evaluate higher-order joint distributions, bookmaker prices/vig, ROI, or marginal calibration. Require several untouched rolling folds, stable game-block confidence intervals, marginal calibration, market-price benchmarks, and separate higher-order validation before any live use.


## Shadow player-model variance decomposition

The shadow history challenger now treats conditional production variance and
opportunity variance as separate terms under the law of total variance:
`Var(Y) = E[Var(Y|O)] + Var(E[Y|O])`. Previously it took the maximum of
the two terms, discarding whichever was smaller and narrowing player
probability distributions. The corrected calculation adds the opportunity
component to the conditional residual variance (after the Poisson-like
floor). This changes only the shadow challenger; it does not change live
probabilities, simulation outputs, gates, or recommendations. The next
chronological whole-board shadow evaluations must determine whether the
wider distributions improve log loss, Brier score, and calibration against
both the current model and the no-vig market. No promotion is implied by the
mathematical correction alone.


### Shadow model version invalidation

The shadow player-model fit version is stored with each current-season fit and
included in historical season fingerprints. When the opportunity/variance
formula changes, old cached parameters are marked stale and refit from the
available point-in-time history on subsequent scheduled pulls. This prevents
the corrected formula from sitting unused behind a 24-hour cache. The change
is limited to the research challenger.


### Latest shadow player calibration audit

See [the Jan 2, 2027 shadow player calibration audit](SHADOW_PLAYER_CALIBRATION_2027-01-02.md) for main-line chronological holdout scores against the no-vig market and the shipped probability. The current history-trained player challenger remains shadow-only.


## Relation-aware same-game prop dependence (shadow research)

The first discrete joint challenger used one correlation for each market/side
pair and applied it to every player combination in a game. That pools
materially different relationships: two props for the same player, props for
teammates, and props for opponents. The separate
`sim_relation_dependence.py` challenger estimates these three relationship
classes independently. It weights games equally when fitting correlation
moments, uses the saved shipped marginal probability (`prob`), selects the
main line using the saved market probability (`market_prob`), and requires
unique same-day player-game-log context.

The read-only exporter now enriches outcome rows with `player_id`,
`team_id`, and `opponent_id` only when a unique played-log match exists.
Ambiguous or missing context is omitted from relation-specific fitting and
scoring; it is not guessed. The exporter reports match, missing, and ambiguous
counts. `scripts/validate_relation_dependence.py` runs rolling event-blocked
comparisons of the relation-aware model against the generic market-pair
correlation on the same held-out pick pairs. Both challengers hold marginal
probabilities fixed and remain shadow-only.

### Preliminary NBA Points–Assists diagnostic (2027-01-02)

A read-only SQL replay used the saved shipped probability and market main-line
anchor, unique player/team log matches, three chronological folds, and the
same held-out pair set for both challengers. It covered only NBA Points–
Assists combinations; it is not a full-engine or cross-sport validation.

| Test window | Games | Pick pairs | Generic log-loss gain | Relation-aware log-loss gain | Generic Brier gain | Relation-aware Brier gain |
|---|---:|---:|---:|---:|---:|---:|
| Dec 20–24 | 26 | 14,828 | -0.01466 | +0.000329 | -0.00671 | +0.000168 |
| Dec 24–28 | 29 | 17,420 | -0.01222 | +0.000215 | -0.00604 | +0.000119 |
| Dec 28–Jan 2 | 40 | 23,980 | -0.01082 | +0.000418 | -0.00531 | +0.000213 |

The relation-aware point estimates were positive in all three folds while the
generic estimates were negative. However, the normal-approximation 95%
intervals for the small relation-aware gains crossed zero (or touched it) in
each fold. This is a promising hypothesis, not proof of a net accuracy gain.
The next gate is to run the committed Python evaluator with game-block
bootstrap intervals, extend to more market pairs and sports, and compare
against the market baseline. Do not promote this experiment based on one
market pair or point estimates alone.

Example replay command:

```bash
python scripts/validate_relation_dependence.py \
  --cutoff 2027-01-03T00:00:00Z \
  --fold 2026-12-20T00:00:00Z/2026-12-24T00:00:00Z \
  --fold 2026-12-24T00:00:00Z/2026-12-28T00:00:00Z \
  --fold 2026-12-28T00:00:00Z/2027-01-03T00:00:00Z
```

This is a separate research branch and has no imports into production
simulation, live probabilities, pick ratings, or parlay pricing.


### Broader market-pair diagnostic (2027-01-02)

A second read-only NBA replay tested Points–Rebounds on the Dec 28–Jan 2
holdout, with training through Dec 28, the same saved marginal probabilities,
unique same-day player context, and identical held-out pair sets:

| Challenger | Held-out games | Pick pairs | Log-loss gain vs independence | Approx. 95% CI half-width | Brier gain | Approx. 95% CI half-width |
|---|---:|---:|---:|---:|---:|---:|
| Generic market-pair | 40 | 22,364 | -0.0000695 | 0.0001704 | -0.0000340 | 0.0000845 |
| Relation-aware | 40 | 22,364 | effectively 0 | effectively 0 | effectively 0 | effectively 0 |

The fitted pre-holdout Points–Rebounds residual correlations were also
effectively zero: same-player 109 events (about +0.000005), same-team 109
(about -0.0000001), and opponents 106 (about -0.0000002). This is evidence
that the current outcome-residual estimator has no useful signal for this
market pair in this archive window. It is not evidence that the true physical
or simulated player-stat relationship is zero.

The archive does have raw outcome coverage across additional markets, but
coverage alone is not a validation result. Dec 20–Jan 2 raw rows included
NBA Points/Assists/Rebounds/PRA across 100 games, NHL Points/Assists across
79 games, and NFL Rec Yds/Rush Yds/Receptions across 31 games (Pass Yds
appeared in 12 games). A unique same-day player-log context was present for
many rows, but several NFL market-pair training samples will remain too small
for a 30-event minimum.

**Decision remains unchanged: no promotion.** Points–Assists produced tiny
positive point estimates in the first replay, but its uncertainty crossed
zero; Points–Rebounds produced no useful relation signal. More market pairs
must independently show repeatable, out-of-sample gains with game-block
bootstrap intervals before this approach can be considered a net positive.
