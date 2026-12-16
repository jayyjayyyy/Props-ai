# CI paste-in: run every test, compile every module

`.github/workflows/tests.yml` currently runs only 3 of the 42 test files
(`test_models.py`, `test_checks.py`, `test_sim_fixes.py`) and byte-compiles
only 13 source files. The other 39 test files -- accuracy, bankroll,
backfill, experience, sim calibration/distribution, watchlist, the
honest-adoption/phone bundle, and more -- never run in CI, so a regression
in them merges green.

Muse cannot fix this directly: GitHub returns **403** when the Muse
GitHub App tries to create or edit workflow files, so this one edit has to
be pasted in by Justin (GitHub web or phone app: repo -> `.github/workflows/tests.yml`
-> pencil/edit).

## The exact edit

In `tests.yml`, replace the last two lines:

```yaml
      - run: python tests/test_models.py && python tests/test_checks.py && python tests/test_sim_fixes.py
      - run: python -m py_compile app.py core.py model.py sim.py pricing.py gates.py grading.py kalshi_client.py learn.py profiles.py demo_board.py jobs/pull.py jobs/grade.py
```

with this consolidated block (the original test line, 5 added test lines
covering the other 39 test files, and one expanded compile line covering
every root source module, the jobs, `bsim/`, and all tests):

```yaml
      - run: python tests/test_models.py && python tests/test_checks.py && python tests/test_sim_fixes.py
      - run: python tests/test_accuracy_correctness.py && python tests/test_accuracy_model.py && python tests/test_accuracy_validation.py && python tests/test_audit_fixes.py && python tests/test_auto_backfill.py && python tests/test_backfill_5wk.py
      - run: python tests/test_bankroll.py && python tests/test_bundle.py && python tests/test_dvp_learning_validation.py && python tests/test_experience.py && python tests/test_feeds.py && python tests/test_full_pass.py
      - run: python tests/test_league_priors.py && python tests/test_nba_prior.py && python tests/test_nfl_team_stats.py && python tests/test_round10.py && python tests/test_round6.py && python tests/test_round7.py
      - run: python tests/test_round8.py && python tests/test_round9.py && python tests/test_screenshot_fixes.py && python tests/test_second_pass.py && python tests/test_sim_cal_backtest.py && python tests/test_sim_dist_corr.py
      - run: python tests/test_third_pass.py && python tests/test_watchlist.py && python tests/test_honest_adoption_phone.py && python tests/test_unified_prob.py && python tests/test_refresh_board.py && python tests/test_signal_cal_direct.py && python tests/test_record_honesty.py && python tests/test_silent_killers.py && python tests/test_credit_health.py && python tests/test_ease_bundle.py && python tests/test_quickadd.py && python tests/test_appearance_resilience.py && python tests/test_usage_feeds.py && python tests/test_perf_reliability.py && python tests/test_finals_memory.py
      - run: python -m py_compile app.py appearance.py auto_backfill.py backfill_5wk.py backtest.py bankroll.py core.py demo_board.py ease.py experience.py feeds.py freshen.py gates.py grading.py kalshi_client.py league_priors.py learn.py logutil.py model.py moneypuck.py names.py nba_prior.py nfl_team_stats.py pricing.py profiles.py quickadd.py share.py signals.py sim.py sim_cal.py sim_dist.py slip.py teams.py ui_auth.py ui_panels.py usage_feeds.py validation.py watchlist.py jobs/backfill.py jobs/backtest.py jobs/grade.py jobs/pull.py bsim/*.py tests/*.py
```

That is all 42 test files exactly once each, plus a compile check over
every source module in the repo root listing. `tests/test_honest_adoption_phone.py`
verifies this document stays in sync: it fails if a test file or root
module exists that is not named above, so adding a test without updating
this paste-in (and the workflow) gets caught.

Notes:

- Keep the 6-space indent (`      - run:`) exactly as shown; YAML is
  indentation-sensitive and a misaligned line fails the whole workflow.
- Each line is one step with `&&` chaining, same style as the current
  workflow: the first failing test fails that step and names itself in
  the log.
- The job already has `timeout-minutes: 15`; the full suite is offline
  and runs in a few minutes, so no timeout change is needed.
- Until this is pasted in, CI green means only the original 3 test files
  passed -- not the other 34.
