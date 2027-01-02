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
rows with saved pregame probabilities, results, and timestamps. The latter
produces standardized Bernoulli residuals `(win/loss - model_prob) /
sqrt(model_prob * (1-model_prob))`; repeated snapshots are collapsed to the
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

`sim_joint_validation.py` adds an event-blocked two-pick evaluation for the saved pregame probability archive. It fits point-in-time standardized Bernoulli outcome-residual dependence on earlier games, maps that residual correlation to a Gaussian-copula parameter for each pair's actual marginal probabilities, and scores the four joint outcomes against the independence baseline. It reports held-out game-level log-loss and multiclass Brier-score gains with game-block bootstrap intervals.

Each game is averaged to one score before aggregation/bootstrap, so games with many eligible player pairs do not dominate the nominal sample size. Only different-market pairs are evaluated; marginal probabilities are held fixed to isolate dependence. The implementation uses deterministic quadrature and bisection rather than treating Bernoulli residual correlation as latent Gaussian correlation.

This is a challenger diagnostic, not a production SGP model. It evaluates two-pick combinations only, assumes a Gaussian copula, and does not evaluate higher-order joint distributions, bookmaker prices/vig, ROI, or marginal calibration. Require several untouched rolling folds, stable game-block confidence intervals, marginal calibration, market-price benchmarks, and separate higher-order validation before any live use.


## Discrete joint-probability validation (shadow only)

The rolling event-blocked evaluator compares two ways to turn the same
train-only standardized Bernoulli-residual correlation into a two-pick joint
distribution: the existing Gaussian-copula mapping and an exact
Frechet-bounded Bernoulli table. The direct table preserves both supplied
marginal probabilities and clips correlations only to the feasible range for
those marginals.

Both challengers are scored against independence on identical held-out pairs.
Pair scores are averaged within each game before aggregation and game-block
bootstrap intervals, so games with more eligible props do not masquerade as
independent samples. Training uses only earlier graded events; the evaluator
does not select pairs or touch production probabilities. A positive score
gain is a research signal only, not a promotion decision.


## Archive replay: discrete joint challenger (2027-01-02)

A read-only replay against the connected `props_outcomes` archive was run after
the synthetic tests. Training rows were restricted to pregame snapshots whose
events had settled strictly before each fold cutoff. Repeated snapshots were
collapsed to the latest pregame snapshot, with one representative line per
player/market/side (the saved model probability closest to 0.50). Game totals,
team totals, moneylines, spreads, pushes, voids, and invalid probabilities were
excluded. Residual correlations were fit only on earlier games, shrunk with
`k=40`, capped at 0.85, and required at least 40 shared training events.
Held-out pair scores were averaged within each game before 2,000 game-block
bootstrap draws.

The exact Frechet-bounded Bernoulli challenger was **worse than independence
in every sufficiently covered NBA and NHL fold**. Values below are
log-loss-gain and multiclass Brier-gain versus independence; negative is worse.

| Sport / test window | Training games / fitted market pairs | Held-out games / pairs | Log-loss gain (95% game-block CI) | Brier gain (95% game-block CI) |
|---|---:|---:|---:|---:|
| NBA, Dec 20–24 | 48 / 24 | 26 / 90,032 | -0.0311 [-0.0348, -0.0265] | -0.0130 [-0.0149, -0.0108] |
| NBA, Dec 24–28 | 75 / 24 | 34 / 122,288 | -0.0335 [-0.0385, -0.0273] | -0.0146 [-0.0169, -0.0119] |
| NBA, Dec 28–Jan 2 | 104 / 24 | 40 / 148,428 | -0.0486 [-0.0604, -0.0402] | -0.0177 [-0.0197, -0.0151] |
| NHL, Dec 24–28 | 67 / 4 | 14 / 24,920 | -0.6182 [-0.7972, -0.4462] | -0.0446 [-0.0579, -0.0306] |
| NHL, Dec 28–Jan 2 | 79 / 4 | 40 / 61,604 | -0.9796 [-1.1656, -0.8087] | -0.0560 [-0.0649, -0.0461] |

The earliest NHL fold had no market pair with 40 shared training games.
Available NFL history did not meet the 40-game minimum, and NCAAB/NCAAF did
not have enough eligible player-prop coverage for this test. As a sensitivity
check, lowering the shared-event threshold to 30 did not rescue the NBA or NHL
results: NBA log-loss/Brier gains remained negative in all three windows
(-0.0311/-0.0130, -0.0332/-0.0145, and -0.0486/-0.0177), while NHL remained
strongly negative in its two measurable windows. The lower threshold exposed
four NFL market pairs only in the final fold, but that test window contained
just three games (984 pairs), far too few independent events for a useful
confidence interval or a cross-sport conclusion. This is therefore not a
cross-sport validation.

**Decision: do not promote the exact Bernoulli challenger.** Its held-out
scores are materially worse than independence in the NBA folds, with all
game-block intervals below zero; NHL is also negative where measurable. A
small deterministic sample of Gaussian-copula pairs was also inconclusive
and does not justify production use. Both methods remain shadow-only. Revisit
only after diagnosing the dependence signal, collecting broader point-in-time
coverage, and rerunning untouched rolling folds with market-price and
calibration benchmarks.


## Market-filter audit for discrete joint validation (2027-01-02)

The first version of the pick-outcome fitter and held-out evaluator excluded only
exact labels such as `Game Total` and `Team Total`. Period aliases including
`1H Total`, `1Q Total`, and `1P Total` could therefore enter as if they were
player markets. The shadow helpers now exclude these period/half/quarter totals
while retaining genuine player-stat markets such as `Total Bases`.

A read-only replay using the corrected market exclusion reproduced the
40-shared-event NBA/NHL results. Those period-total columns had only 30
historical events and therefore could not enter the original 40-event fit.
The lower-threshold replay (30 shared events), also with period totals
excluded, remained negative across every adequately covered NBA and NHL fold:
NBA log-loss gains were -0.0311, -0.0332, and -0.0486; NHL gains were -0.6182
and -0.9796. Brier gains were also negative in every measurable fold.

This confirms that the market-filter gap was a real robustness issue in the
code, but it was **not the cause** of the observed accuracy degradation.
The exact Bernoulli challenger remains research-only and must not be promoted.
