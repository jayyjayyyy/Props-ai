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
pairwise correlations between point-in-time player-stat residuals.
`scripts/export_sim_dependence.py` is a read-only adapter for the existing
Supabase archive: it rehydrates completed pregame boards, joins saved model
means to same-day player-game logs by league/date/player key, and emits
residual rows only when the player match is unique and the player actually
played. It does not write to Supabase.

The event fitter rejects post-start predictions and events at or after the
training cutoff, keeps the latest valid pregame prediction per player/market/
game, and averages player residuals within each event/market/home-away side.
A game therefore contributes at most one observation to a given column.
Correlations require a minimum number of distinct shared events, are shrunk
toward a prior, and are capped. Misaligned columns and malformed timestamps
are rejected rather than silently truncated or accepted.

Run `python scripts/export_sim_dependence.py --cutoff 2027-01-01T00:00:00Z`
in an environment with the repository's Supabase credentials to produce a
shadow report. This is research-only: it is not imported by `sim.py`, does
not change live simulation draws, and must not be trained on raw player
totals. Fit on earlier events and grade on later event-blocked folds against
the current shared-factor engine. Compare proper scoring and calibration
while checking marginal distributions; never promote on correlation fit or
hit rate alone.
