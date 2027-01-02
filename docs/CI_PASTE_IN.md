# CI paste-in: run every test, compile every module

`.github/workflows/tests.yml` already runs `python tests/run_all.py`
(every `tests/test_*.py`, picked up automatically), but its hand-written
`py_compile` line is missing `history_backtest.py`,
`history_warehouse.py`, `shadow_trainer.py` and `ui_guard.py`, so a
syntax error in those files would merge green.

That gap is now covered in code: `tests/run_all.py` byte-compiles every
Python module in the repo itself (root, `jobs/`, `bsim/`, `scripts/`,
`tools/`, `tests/`) and fails the run if any file does not compile, so
the workflow list can never go stale again. **No paste is required for
CI to be correct.**

GitHub returns **403** when the Claude GitHub App tries to edit workflow
files, so the one optional cleanup below is yours to paste if you want
the workflow's own list complete too (GitHub web or phone app: repo ->
`.github/workflows/tests.yml` -> pencil/edit). It can wait for a
computer; nothing is degraded until then.

## The exact edit (optional)

In `tests.yml`, replace the last two lines:

```yaml
      - run: python tests/run_all.py
      - run: python -m py_compile app.py role_shift.py role_shift_shadow.py appearance.py auto_backfill.py backfill_5wk.py backtest.py bankroll.py close_shots.py core.py credit_pace.py demo_board.py diamond_finder.py ease.py experience.py feeds.py freshen.py gates.py grading.py judge.py kalshi_client.py league_priors.py learn.py logutil.py model.py moneypuck.py names.py nba_prior.py nfl_team_stats.py pricing.py profiles.py quickadd.py share.py signals.py sim.py sim_cal.py sim_dist.py slip.py streaks.py teams.py team_colors.py ui_auth.py ui_panels.py usage_feeds.py validation.py watchlist.py jobs/*.py bsim/*.py scripts/*.py tests/*.py
```

with this consolidated block (one line runs every test and compiles
every module; the second line is the complete explicit list):

```yaml
      - run: python tests/run_all.py
      - run: python -m py_compile app.py app_style.py value_discovery.py appearance.py auto_backfill.py backfill_5wk.py backtest.py bankroll.py pull_progress.py bettingpros.py warehouse_store.py board_pack.py bsim/*.py bsim_wire.py close_shots.py core.py credit_pace.py demo_board.py diamond_finder.py ease.py experience.py feeds.py freshen.py engine_intelligence.py price_first.py bg_refresh.py game_cal.py game_rules.py gates.py grading.py history_backtest.py history_warehouse.py jobs/*.py judge.py kalshi_client.py kalshi_portfolio.py kalshi_scanner.py league_priors.py learn.py lineup_auto.py lineup_check.py live_scores.py live_pbp.py logutil.py model.py prop_insights.py moneypuck.py names.py nba_prior.py nfl_team_stats.py page_text.py polymarket_combos.py pricing.py profiles.py prop_chat.py prop_lab.py prop_slider.py quickadd.py role_shift.py role_shift_shadow.py scripts/*.py shadow_trainer.py system_builder.py scoreboard.py share.py signals.py sim.py sim_cal.py sim_dist.py slip.py streaks.py slate_ui.py teams.py team_colors.py tests/*.py tools/*.py ui_auth.py ui_board.py ui_bsim.py ui_guard.py ui_panels.py ui_propsmadness.py ui_wave1.py underdog_feed.py usage_feeds.py validation.py watchlist.py news_repull.py finals_audit.py propline.py rush_under.py learned_state.py wave1.py alert_engine.py sim_dependence.py sim_dependence_validation.py sim_joint_validation.py sim_relation_dependence.py api/*.py
```

Notes:

- Keep the 6-space indent (`      - run:`) exactly as shown; YAML is
  indentation-sensitive and a misaligned line fails the whole workflow.
- A failing test prints `FAIL file::test` and its traceback, and the
  summary at the end lists every failure, including compile failures.
- `tests/test_honest_adoption_phone.py` checks that this block names
  `run_all.py` and compiles every root module, and that the workflow
  either has the complete list or relies on `run_all.py` compiling
  every module itself.
