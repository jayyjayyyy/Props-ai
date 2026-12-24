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
