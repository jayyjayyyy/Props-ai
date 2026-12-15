# NBA prior-season aggregates (2025)

`nba_prior_2025.csv` is a cleaned copy (headers normalised, values unchanged)
of the CSV Justin uploaded on 2026-12-15 (`NBA_Player_Ranking_2026...csv`).

- **What it is:** 591 players' 2025 season aggregates — games, total
  points/assists/rebounds/steals/turnovers, shooting makes/attempts
  (2P/3P/FT/FG), and the source's own ranking columns.
- **What it is not:** per-game logs. There are no dates, opponents, minutes,
  or blocks in the source, and none are derived or invented. `nba_prior.py`
  only computes per-game rates (total ÷ games) and shooting splits
  (makes ÷ attempts) from these aggregates.
- **Limits:** the team column appears to be the player's current team, not
  necessarily where the 2025 totals were accumulated; the ranking formula is
  the source's and undocumented (preserved, never used in projections);
  81 of 591 rows have ≤10 games and are thin samples, so the prior's
  shrinkage weight scales down with prior games. Checked on import:
  points = 2·2FGM + 3·3FGM + FTM and FGM/FGA splits are internally
  consistent for all 591 rows; no duplicate player names, no zero-game rows.
- **Use:** prior-season baseline/prior for NBA projections via `nba_prior.py`
  (importer + optional Supabase upsert to `props_player_priors`). It is not
  wired into `model.py` probabilities yet: the model already blends last
  season's ESPN game logs, so adding this on top now would double-count.
  See the `nba_prior.py` docstring for the shrinkage hook and rationale.
