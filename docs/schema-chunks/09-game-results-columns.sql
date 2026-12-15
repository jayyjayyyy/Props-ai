-- Props-ai schema chunk 9 of 12 (game-results-columns) -- lines 400-447 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

alter table public.props_game_results add column if not exists league text;
alter table public.props_game_results add column if not exists espn_event_id text;
alter table public.props_game_results add column if not exists game_date timestamptz;
alter table public.props_game_results add column if not exists season_year integer;
alter table public.props_game_results add column if not exists season_type integer;
alter table public.props_game_results add column if not exists status text not null default '';
alter table public.props_game_results add column if not exists completed boolean not null default false;
alter table public.props_game_results add column if not exists home_team_id text not null default '';
alter table public.props_game_results add column if not exists home_team text not null default '';
alter table public.props_game_results add column if not exists home_abbr text not null default '';
alter table public.props_game_results add column if not exists home_score real;
alter table public.props_game_results add column if not exists home_record text not null default '';
alter table public.props_game_results add column if not exists away_team_id text not null default '';
alter table public.props_game_results add column if not exists away_team text not null default '';
alter table public.props_game_results add column if not exists away_abbr text not null default '';
alter table public.props_game_results add column if not exists away_score real;
alter table public.props_game_results add column if not exists away_record text not null default '';
alter table public.props_game_results add column if not exists neutral_site boolean not null default false;
alter table public.props_game_results add column if not exists conference_game boolean not null default false;
alter table public.props_game_results add column if not exists venue text not null default '';
alter table public.props_game_results add column if not exists linescores jsonb not null default '{}'::jsonb;
alter table public.props_game_results add column if not exists team_stats jsonb not null default '{}'::jsonb;
alter table public.props_game_results add column if not exists source text not null default 'espn_scoreboard';
alter table public.props_game_results add column if not exists fetched_at timestamptz not null default now();

create table if not exists public.props_player_game_logs (
  league text not null,
  espn_event_id text not null,
  game_date timestamptz not null,
  player_id text not null,
  player_name text not null default '',
  player_key text not null default '',
  position text not null default '',
  team_id text not null default '',
  team text not null default '',
  team_abbr text not null default '',
  opponent_id text not null default '',
  opponent text not null default '',
  opponent_abbr text not null default '',
  home_away text not null default '',
  starter boolean not null default false,
  did_not_play boolean not null default false,
  played boolean not null default false,
  stats jsonb not null default '{}'::jsonb,
  source text not null default 'espn_summary',
  fetched_at timestamptz not null default now(),
  primary key (league, espn_event_id, player_id)
);
