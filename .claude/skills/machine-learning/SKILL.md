---
name: machine-learning
description: Train, calibrate, backtest, and validate Better Bets AI models with leakage-safe time splits and held-out evidence.
---
# Machine Learning and Validation

Use when changing learned weights, probability calibration, simulation blending, shadow training, model selection, or retraining jobs.

## Workflow
1. Inspect `learn.py`, `sim_cal.py`, `shadow_trainer.py`, `judge.py`, `grading.py`, `backtest.py`, and the relevant tests.
2. Split by game/event and time; never let the same game leak across training and holdout.
3. Score Brier, log loss, calibration, coverage, and ROI at real prices where available.
4. Compare to market-only and current-production baselines.
5. Require minimum sample sizes, uncertainty checks, and a meaningful held-out improvement before adopting a change.
6. Keep experiments in shadow/paper mode until evidence passes the adoption rule.

## Guardrails
- More simulations or more model complexity do not guarantee better predictions.
- Do not tune on the final holdout or use future information.
- Record experiment scope, sample size, baseline, and reason for adoption/rejection.
