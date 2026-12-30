-- Index tidy-up, Dec 30 2026. Safe to run more than once.
--
-- 1. The app looks up one player's games by (league, player_id), newest first, about 55 times
--    per board. No index started with those columns, so each lookup walked every row of the
--    league in the primary key: 558 pages and 0.8 s for a 14-game player.
create index if not exists props_player_game_logs_pid_idx
    on public.props_player_game_logs (league, player_id, game_date desc);

-- 2. The index on player_key was read 4 times since the database started. Nothing queries by it.
drop index if exists public.props_player_game_logs_player_idx;

-- 3. props_snapshots_lookup (19 MB) is props_snapshots_event_idx without the line number.
--    Every query on the table filters by event_id, and at most market, which both serve.
drop index if exists public.props_snapshots_lookup;
