# Shadow player-probability calibration audit — 2027-01-02

## Decision

**Keep the history-trained player challenger shadow-only.** The saved challenger probabilities are materially overconfident on the recent main-line holdout. A simple Platt calibration reduces the damage, but does not reliably beat the no-vig market or the probability currently shipped by Better Bets. One apparent NFL receiving-yards improvement is far too small-sample to act on.

The variance-decomposition correction is a statistically motivated challenger fix, not proof of improved predictive accuracy. Refit the model with the new fit version, collect fresh predictions, and repeat this chronological evaluation before considering promotion.

## Data and protocol

- Read-only source: `props_outcomes`, using the saved `book_probs._meta_shadow_prob` challenger value, `prob` shipped by the app, and `market_prob` fair-market probability.
- Only settled Over picks with valid challenger, shipped, and market probabilities were used.
- For each event/player/market, keep the latest snapshot of each exact line and choose the main line whose fair market probability is closest to 50%.
- Train: Dec 12–25, 2026. Test: Dec 26, 2026–Jan 2, 2027.
- Fit a simple Platt transform `sigmoid(alpha + beta * logit(challenger_prob))` by minimizing training log loss. Search grid: alpha -1.50 to 1.50 and beta 0.20 to 2.00 in 0.05 increments.
- Score on the later test window by averaging pick losses within each game. This reduces over-weighting games with many player props, but the test window remains short.

## Holdout results

Log loss (lower is better):

| League / market | Train games | Test games | Raw shadow | Platt-calibrated shadow | No-vig market | Shipped current |
|---|---:|---:|---:|---:|---:|---:|
| NBA Assists | 60 | 56 | 0.7298 | 0.6933 | 0.6802 | 0.6800 |
| NBA Game Total | 60 | 56 | 0.7023 | 0.6983 | 0.6935 | 0.6945 |
| NBA Points | 60 | 56 | 0.7526 | 0.6961 | 0.6938 | 0.6931 |
| NBA Pts+Reb+Ast | 60 | 56 | 0.7873 | 0.6998 | 0.6918 | 0.6918 |
| NBA Rebounds | 60 | 56 | 0.7485 | 0.6933 | 0.6844 | 0.6858 |
| NHL Assists | 35 | 54 | 0.6406 | 0.6222 | 0.6214 | 0.6212 |
| NHL Game Total | 46 | 54 | 0.6836 | 0.6981 | 0.6875 | 0.6889 |
| NHL Points | 35 | 54 | 0.6761 | 0.6596 | 0.6571 | 0.6564 |
| NFL Game Total | 19 | 14 | 0.6581 | 0.7034 | 0.6917 | 0.6929 |
| NFL Rec Yds | 19 | 14 | 0.7429 | 0.6922 | 0.6965 | 0.6949 |
| NFL Receptions | 4 | 14 | 0.7385 | 0.7068 | 0.6677 | 0.6709 |
| NFL Rush Yds | 19 | 14 | 0.9108 | 0.7259 | 0.6927 | 0.6931 |

Brier scores show the same broad pattern: calibration substantially improves the raw shadow challenger, but generally remains worse than the market/current probabilities. For example, NBA Points Brier is 0.2731 raw, 0.2514 calibrated, 0.2503 market, and 0.2500 shipped current. NHL Points is 0.2418 raw, 0.2340 calibrated, 0.2324 market, and 0.2321 shipped current.

The NFL Rec Yds calibrated result is 0.6922 log loss / 0.2495 Brier versus 0.6965 / 0.2517 for market, but it has only 19 training games and 14 test games. Its game-level 95% interval for log-loss gain versus market is [-0.0200, 0.0285], which includes zero. Do not treat it as an edge.

## Interpretation

1. The raw shadow challenger is overconfident on these main-line picks. The selected Platt slopes are often near the lower grid bound, indicating aggressive probability compression.
2. The shipped `prob` is already close to the no-vig market baseline in the better-covered NBA/NHL markets. It is not appropriate to replace it with the raw history challenger.
3. Calibration alone cannot create predictive information. It can correct reliability, but the challenger still needs better role, minutes/opportunity, matchup, and distribution modeling to beat the market.
4. The variance correction in the player model adds conditional and opportunity variance according to the law of total variance. The version bump forces cached shadow fits to be rebuilt so the new formula actually takes effect.
5. Do not tune this Platt grid against the test window, and do not promote on a small apparent market win.

## Next gates

- Refit the shadow challenger under the new fit version.
- Collect a fresh post-change shadow sample; do not mix old-version predictions with new-version predictions.
- Repeat the same chronological main-line evaluation with at least 200 distinct games per market before promotion discussion.
- Require improvement over both shipped `prob` and no-vig market in log loss and Brier, stable calibration, and price-aware EV/ROI after vig.
- Keep production probability, live pick ranking, and staking logic unchanged until those gates pass.
