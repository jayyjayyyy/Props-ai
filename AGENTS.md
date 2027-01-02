# Better Bets AI — agent workflow

Before making a material change, load the relevant reusable skill under `.claude/skills/`. For cross-cutting changes, apply all six review lenses:

- `sports-modeling`: projection and sport-specific assumptions.
- `sharp-market-analysis`: odds, fair probability, break-even and EV.
- `machine-learning`: leakage-safe training, calibration and held-out adoption.
- `code-auditor`: correctness, security, performance and CI.
- `ui-ux`: mobile-first clarity, accessibility and progressive detail.
- `data-quality`: source provenance, missingness, grading and persistence.

Prefer a feature branch and pull request. Run `python tests/run_all.py` and the compile check. Do not merge until required checks pass. Preserve the existing market baseline, five-gate safeguards, shadow-training rules, and honest sample-size labels.
