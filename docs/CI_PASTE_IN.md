# CI paste-in: run every test, compile every module

`.github/workflows/tests.yml` runs only 3 of the test files
(`test_models.py`, `test_checks.py`, `test_sim_fixes.py`) and byte-compiles
only 13 source files, so a regression in the other test files merges green.
On Dec 16 2026 the full suite had 3 failing tests that CI never saw.

`tests/run_all.py` runs every `tests/test_*.py` file (it picks up new files by
itself, and also runs the files that have no `__main__` block, which
`python tests/test_x.py` silently skips). It needs no extra packages.

GitHub returns **403** when the Claude GitHub App tries to edit workflow
files, so if `tests.yml` still shows the old lines, paste this one edit in
yourself (GitHub web or phone app: repo -> `.github/workflows/tests.yml` ->
pencil/edit).

## The exact edit

In `tests.yml`, replace the last two lines:

```yaml
      - run: python tests/test_models.py && python tests/test_checks.py && python tests/test_sim_fixes.py
      - run: python -m py_compile app.py core.py model.py sim.py pricing.py gates.py grading.py kalshi_client.py learn.py profiles.py demo_board.py jobs/pull.py jobs/grade.py
```

with this consolidated block (one line runs every test, one compiles every
source module, the jobs, `bsim/`, `scripts/` and all tests):

```yaml
      - run: python tests/run_all.py
      - run: python -m py_compile app.py appearance.py auto_backfill.py backfill_5wk.py backtest.py bankroll.py core.py demo_board.py ease.py experience.py feeds.py freshen.py gates.py grading.py kalshi_client.py league_priors.py learn.py history_backtest.py history_warehouse.py logutil.py model.py shadow_trainer.py moneypuck.py names.py nba_prior.py nfl_team_stats.py pricing.py profiles.py quickadd.py share.py signals.py sim.py sim_cal.py sim_dist.py slip.py teams.py ui_auth.py ui_panels.py usage_feeds.py validation.py watchlist.py jobs/*.py bsim/*.py scripts/*.py tests/*.py
```

Notes:

- Keep the 6-space indent (`      - run:`) exactly as shown; YAML is
  indentation-sensitive and a misaligned line fails the whole workflow.
- A failing test prints `FAIL file::test` and its traceback, and the summary
  at the end lists every failure.
- `tests/test_honest_adoption_phone.py` checks that this block and the
  workflow (once pasted in) name `run_all.py` and compile every root module.
