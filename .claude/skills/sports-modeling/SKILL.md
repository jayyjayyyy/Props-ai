---
name: sports-modeling
description: Build and review player/team prop projections, matchup context, usage, minutes, injuries, and sport-specific statistical assumptions in Better Bets AI.
---
# Sports Modeling

Use when changing projections, distributions, player usage, role, matchup, injuries, or sport-specific features.

## Workflow
1. Trace the full path from raw feed and game log to feature, projection, probability, and displayed explanation.
2. Inspect `model.py`, `sim.py`, `sim_dist.py`, `bsim/`, `usage_feeds.py`, `role_shift.py`, and `core.py` as relevant.
3. Keep sport/market-specific behavior explicit. Do not transfer an NBA assumption to NFL/NHL/MLB without evidence.
4. Handle missing players, inactive status, low minutes, changed roles, overtime, pushes, and small samples explicitly.
5. Compare changes against the existing model and market anchor; do not treat a higher projection as an accuracy improvement.
6. Add deterministic tests for each changed feature and run the full test suite.

## Guardrails
- Never fabricate game logs, injuries, lineups, or player availability.
- Keep uncertainty and sample size visible.
- A feature may inform analysis without becoming a hard gate.
- Do not change live pick probabilities merely to make more picks pass.
