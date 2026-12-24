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
