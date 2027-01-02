---
name: sharp-market-analysis
description: Analyze sportsbook and exchange prices, no-vig consensus, stale or off-market feeds, line movement, break-even, and expected value.
---
# Sharp Market Analysis

Use when changing odds ingestion, market consensus, book weighting, EV, pricing, line movement, or value discovery.

## Workflow
1. Trace raw quotes through normalization, stale-price filtering, line matching, devigging, consensus, and final price selection.
2. Inspect `core.py`, `pricing.py`, `feeds.py`, `kalshi_client.py`, `price_first.py`, and `value_discovery.py`.
3. Compare against multiple books and exchange quotes; identify thin, stale, or off-market markets.
4. Evaluate probability against the actual price and fee-adjusted break-even, not raw hit rate alone.
5. Preserve quote timestamps and source attribution; do not silently mix different lines.
6. Test American odds, plus/minus prices, pushes, fees, missing quotes, stale quotes, and outlier books.

## Guardrails
- Market consensus is a strong baseline; model disagreement is not automatically an edge.
- Do not claim positive EV without a valid probability and executable price.
- Keep Kalshi fees and contract settlement rules in the calculation.
