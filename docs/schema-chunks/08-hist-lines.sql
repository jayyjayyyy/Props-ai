-- Props-ai schema chunk 8 of 12 (hist-lines) -- lines 340-398 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

create table if not exists public.props_hist_lines (
  id bigint generated always as identity primary key,
  sport text not null,
  player text not null,
  market text not null,
  game_id text not null,
  game_date timestamptz,
  opp text,
  actual real,
  line numeric,
  fair_over real,
  best_over integer,
  best_under integer,
  books integer,
  created_at timestamptz not null default now()
);

alter table public.props_hist_lines add column if not exists id bigint generated always as identity;
alter table public.props_hist_lines add column if not exists sport text;
alter table public.props_hist_lines add column if not exists player text;
alter table public.props_hist_lines add column if not exists market text;
alter table public.props_hist_lines add column if not exists game_id text;
alter table public.props_hist_lines add column if not exists game_date timestamptz;
alter table public.props_hist_lines add column if not exists opp text;
alter table public.props_hist_lines add column if not exists actual real;
alter table public.props_hist_lines add column if not exists line numeric;
alter table public.props_hist_lines add column if not exists fair_over real;
alter table public.props_hist_lines add column if not exists best_over integer;
alter table public.props_hist_lines add column if not exists best_under integer;
alter table public.props_hist_lines add column if not exists books integer;
alter table public.props_hist_lines add column if not exists created_at timestamptz not null default now();

create table if not exists public.props_game_results (
  league text not null,
  espn_event_id text not null,
  game_date timestamptz not null,
  season_year integer,
  season_type integer,
  status text not null default '',
  completed boolean not null default false,
  home_team_id text not null default '',
  home_team text not null default '',
  home_abbr text not null default '',
  home_score real,
  home_record text not null default '',
  away_team_id text not null default '',
  away_team text not null default '',
  away_abbr text not null default '',
  away_score real,
  away_record text not null default '',
  neutral_site boolean not null default false,
  conference_game boolean not null default false,
  venue text not null default '',
  linescores jsonb not null default '{}'::jsonb,
  team_stats jsonb not null default '{}'::jsonb,
  source text not null default 'espn_scoreboard',
  fetched_at timestamptz not null default now(),
  primary key (league, espn_event_id)
);
