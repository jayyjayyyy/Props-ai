# Shadow joint-probability validation — 2027-01-02

> **Data-source correction (Jan 2):** The original exploratory SQL results below used `model_prob`, which is the raw stats-model output, not `prob`, the canonical probability actually shipped by Better Bets. Those numbers are valid only as a raw-model dependence diagnostic; they are **not** a valid evaluation of production marginals or SGP probabilities. The exporter and reusable evaluator are being corrected to use `prob`. Re-run the chronological evaluation before drawing any production conclusion.

## Decision

**Keep the dependence challenger shadow-only. Do not use its joint probabilities for live picks or SGP recommendations.** The corrected evaluation using the actual shipped probability (`prob`) and main-line contracts also made joint log loss and multiclass Brier score worse than independence on NBA and NHL. All reported game-level normal-approximation confidence intervals were below zero. The earlier `model_prob` results below are retained only as raw-model diagnostics, not production evidence.

## Data and method

- Source: read-only `props_outcomes` archive in the Better Bets Supabase project.
- Corrected production evaluation: settled `win`/`loss` outcomes with the canonical shipped probability (`prob`), no-vig `market_prob`, `point`, `Over`/`Under` side, a pregame board timestamp strictly before event start, and grading timestamp at/after event start.
- For each event/player/market/side, the latest snapshot of each exact line is retained, then the main line is selected as the contract whose fair market probability is closest to 50%. This avoids arbitrary selection among alternate lines.
- Training uses standardized Bernoulli outcome residuals `(result - prob) / sqrt(prob * (1-prob))`, aggregated to event × market × side, with pairwise Pearson correlations shrunk in Fisher-z space (`shrink_k=40`, minimum 40 overlapping training events).
- Test scoring used different-market pick pairs only. For each pair, the dependence estimate was translated into a valid 2×2 Bernoulli joint table while holding both saved raw-model marginal probabilities fixed. Scores were averaged within each game before computing the reported means and intervals.
- Positive gain means dependence is better: independence log loss minus dependence log loss; independence Brier minus dependence Brier. Negative values mean independence is better.

## Corrected production-probability holdouts

These are the results that matter for the app's shipped marginals. They use
`props_outcomes.prob`, not the raw `model_prob` field, and one main-line
contract per event/player/market/side.

| Fold | Sport | Test games | Pick pairs | Log-loss gain (95% game-level CI) | Brier gain (95% game-level CI) |
|---|---|---:|---:|---:|---:|
| Train Dec 12–25; test Dec 26–Jan 2 | NBA | 56 | 212,416 | -0.0343 [-0.0376, -0.0309] | -0.0153 [-0.0169, -0.0137] |
| Train Dec 12–25; test Dec 26–Jan 2 | NHL | 54 | 95,076 | -0.3191 [-0.3783, -0.2599] | -0.0435 [-0.0515, -0.0356] |
| Train Dec 12–19; test Dec 20–Jan 2 | NBA | 100 | 380,284 | -0.0225 [-0.0246, -0.0205] | -0.0105 [-0.0115, -0.0094] |
| Train Dec 12–19; test Dec 20–Jan 2 | NHL | 0 | 0 | Not estimable | Not estimable |

Positive gain means the dependence adjustment beats independence. All scored
NBA/NHL results are negative. The intervals exclude zero in favor of
independence. NHL did not meet the 40-event training threshold in the second
fold. The two test windows overlap and are not independent replications.

## Chronological holdouts

### Train 2026-12-12 through 2026-12-25; test 2026-12-26 through 2027-01-02

| Sport | Test games scored | Pick pairs | Log-loss gain (95% game-level CI) | Brier gain (95% game-level CI) |
|---|---:|---:|---:|---:|
| NBA | 56 | 212,416 | -0.1387 [-0.1609, -0.1164] | -0.0210 [-0.0226, -0.0193] |
| NHL | 54 | 95,076 | -0.5974 [-0.7019, -0.4929] | -0.0430 [-0.0505, -0.0356] |

### Train 2026-12-12 through 2026-12-19; test 2026-12-20 through 2027-01-02

| Sport | Test games scored | Pick pairs | Log-loss gain (95% game-level CI) | Brier gain (95% game-level CI) |
|---|---:|---:|---:|---:|
| NBA | 100 | 380,284 | -0.0222 [-0.0250, -0.0194] | -0.0079 [-0.0086, -0.0071] |
| NHL | 0 | 0 | Not estimable | Not estimable |

The second fold had no NHL market-pair correlations meeting the 40-overlapping-training-event minimum. NFL, NCAAB, and NCAAF did not have enough training-event coverage for this configuration.

## Interpretation and limitations

1. **The result is consistently unfavorable to the learned dependence adjustment** in the scored NBA and NHL holdouts. This is not a small win for independence: all game-level normal-approximation intervals are negative.
2. This does not prove all cross-market dependence is zero. It says this particular pooled, shrunk residual-correlation estimate did not generalize well enough to improve joint probabilities on these dates.
3. Pair counts are raw eligible pick pairs, not independent observations. Games, not pairs, are the units used for the means and confidence intervals.
4. Intervals here are normal-approximation intervals over game-level scores, not the bootstrap intervals produced by the Python evaluator.
5. Marginals were held fixed, and this experiment does not measure odds/vig, expected value, ROI, calibration by market, or three-plus-pick SGP performance.
6. The archive window is short and market coverage is uneven. Re-evaluate after more games accumulate and after investigating market/side-specific stability.

## Correlation-stability diagnostic

A separate market-pair correlation comparison helps narrow the failure mode:

- Comparing the shorter training window (Dec 12–19) with the longer one (Dec 12–25), 40 NBA market pairs met the 40-event threshold in both; 39/40 retained the same sign.
- Comparing the Dec 12–25 training fit with the Dec 26–Jan 2 holdout correlations, 37/40 eligible NBA pairs retained the same sign (mean absolute correlation shift 0.138; mean absolute correlation 0.280 in train and 0.279 in holdout). NHL had 12 eligible pairs and all 12 retained the same sign, although the mean absolute correlations were unusually large (0.702 train, 0.625 holdout).
- Thus, simple sign instability alone does not explain the poor joint scores. A plausible issue to investigate is transferring correlations between event-level market averages to every individual pick pair. This is a hypothesis, not a proven cause; the production decision remains unchanged.

The two scored chronological holdouts overlap on Dec 26–Jan 2, so they are not independent replications. Their agreement is useful as a warning signal, not a claim of independent confirmation.

## Next research steps

- Keep independence as the production baseline.
- Diagnose why learned cross-market residual correlations reverse or fail out of sample; inspect pair-specific training counts, sign stability, and market-family splits.
- Require repeated chronological holdouts with positive game-level log-loss and Brier gains, calibration checks, and price-aware EV/ROI before any production integration.
- Do not tune on the holdout dates or promote a challenger based on hit rate alone.


## Probability-field semantics

The archive has two different probability fields. `model_prob` is the raw
stats-model output used by calibration/learning; `prob` is the canonical
probability actually shipped after the app's probability resolution and
market/model blending. Joint validation of production picks must train and
score on `prob`. The original exploratory results in this report used
`model_prob`, so they must not be used to claim that the production joint
probabilities lose to independence. PR #404 updates the read-only exporter
and reusable evaluator to prefer `prob`, with a fallback only for synthetic
legacy fixtures that do not contain the field.
