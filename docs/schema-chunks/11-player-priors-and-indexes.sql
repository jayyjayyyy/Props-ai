-- Props-ai schema chunk 11 of 12 (player-priors-and-indexes) -- lines 488-526 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

alter table public.props_player_priors add column if not exists league text;
alter table public.props_player_priors add column if not exists season integer;
alter table public.props_player_priors add column if not exists player_key text;
alter table public.props_player_priors add column if not exists player_name text not null default '';
alter table public.props_player_priors add column if not exists team text not null default '';
alter table public.props_player_priors add column if not exists position text not null default '';
alter table public.props_player_priors add column if not exists games integer;
alter table public.props_player_priors add column if not exists per_game jsonb not null default '{}'::jsonb;
alter table public.props_player_priors add column if not exists shooting jsonb not null default '{}'::jsonb;
alter table public.props_player_priors add column if not exists totals jsonb not null default '{}'::jsonb;
alter table public.props_player_priors add column if not exists player_ranking real;
alter table public.props_player_priors add column if not exists rank_per_game real;
alter table public.props_player_priors add column if not exists source text not null default '';
alter table public.props_player_priors add column if not exists fetched_at timestamptz not null default now();


-- Unique keys the app's on_conflict upserts rely on.
create unique index if not exists props_picks_pick_key_uidx on public.props_picks (pick_key);
create unique index if not exists props_outcomes_pick_key_uidx on public.props_outcomes (pick_key);
create unique index if not exists props_hist_lines_uidx
  on public.props_hist_lines (sport, player, market, game_id);

-- Query indexes (grading, CLV/snapshot history, tonight boards, DvP logs).
create index if not exists props_picks_result_time_idx on public.props_picks (result, commence_time desc);
create index if not exists props_picks_event_idx on public.props_picks (event_id);
create index if not exists props_outcomes_result_time_idx on public.props_outcomes (result, commence_time desc);
create index if not exists props_board_sport_time_idx on public.props_board (sport, commence_time);
create index if not exists props_board_ungraded_idx on public.props_board (commence_time) where graded_at is null;
create index if not exists props_snapshots_event_idx
  on public.props_snapshots (event_id, market, selection, side, point, taken_at);
create index if not exists props_bets_result_idx on public.props_bets (result, created_at desc);
create index if not exists props_tickets_result_idx on public.props_tickets (result, created_at desc);
create index if not exists props_watchlist_event_idx on public.props_watchlist (event_id) where active;
create index if not exists props_game_results_league_date_idx on public.props_game_results (league, game_date desc);
create index if not exists props_game_results_home_idx on public.props_game_results (league, home_team_id, game_date desc);
create index if not exists props_game_results_away_idx on public.props_game_results (league, away_team_id, game_date desc);
create index if not exists props_player_game_logs_player_idx on public.props_player_game_logs (league, player_key, game_date desc);
create index if not exists props_player_game_logs_team_idx on public.props_player_game_logs (league, team_id, game_date desc);
create index if not exists props_player_game_logs_date_idx on public.props_player_game_logs (league, game_date desc);
