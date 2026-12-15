-- Props-ai schema chunk 10 of 12 (player-game-logs-columns) -- lines 449-486 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

alter table public.props_player_game_logs add column if not exists league text;
alter table public.props_player_game_logs add column if not exists espn_event_id text;
alter table public.props_player_game_logs add column if not exists game_date timestamptz;
alter table public.props_player_game_logs add column if not exists player_id text;
alter table public.props_player_game_logs add column if not exists player_name text not null default '';
alter table public.props_player_game_logs add column if not exists player_key text not null default '';
alter table public.props_player_game_logs add column if not exists position text not null default '';
alter table public.props_player_game_logs add column if not exists team_id text not null default '';
alter table public.props_player_game_logs add column if not exists team text not null default '';
alter table public.props_player_game_logs add column if not exists team_abbr text not null default '';
alter table public.props_player_game_logs add column if not exists opponent_id text not null default '';
alter table public.props_player_game_logs add column if not exists opponent text not null default '';
alter table public.props_player_game_logs add column if not exists opponent_abbr text not null default '';
alter table public.props_player_game_logs add column if not exists home_away text not null default '';
alter table public.props_player_game_logs add column if not exists starter boolean not null default false;
alter table public.props_player_game_logs add column if not exists did_not_play boolean not null default false;
alter table public.props_player_game_logs add column if not exists played boolean not null default false;
alter table public.props_player_game_logs add column if not exists stats jsonb not null default '{}'::jsonb;
alter table public.props_player_game_logs add column if not exists source text not null default 'espn_summary';
alter table public.props_player_game_logs add column if not exists fetched_at timestamptz not null default now();

create table if not exists public.props_player_priors (
  league text not null,
  season integer not null,
  player_key text not null,
  player_name text not null default '',
  team text not null default '',
  position text not null default '',
  games integer not null,
  per_game jsonb not null default '{}'::jsonb,
  shooting jsonb not null default '{}'::jsonb,
  totals jsonb not null default '{}'::jsonb,
  player_ranking real,
  rank_per_game real,
  source text not null default '',
  fetched_at timestamptz not null default now(),
  primary key (league, season, player_key)
);
