-- Props-ai schema chunk 1 of 12 (settings-and-picks) -- lines 18-64 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

create table if not exists public.props_settings (
  key text primary key,
  value jsonb,
  updated_at timestamptz not null default now()
);

alter table public.props_settings add column if not exists key text;
alter table public.props_settings add column if not exists value jsonb;
alter table public.props_settings add column if not exists updated_at timestamptz not null default now();

create table if not exists public.props_picks (
  id bigint generated always as identity primary key,
  pick_key text not null,
  sport text,
  event_id text,
  game text,
  home_team text,
  away_team text,
  commence_time timestamptz,
  market text,
  selection text,
  side text,
  point numeric,
  prob real,
  price integer,
  book text,
  ev real,
  alerts text,
  book_probs jsonb,
  verdict text,
  model_prob real,
  model_checks jsonb,
  units real,
  team text,
  market_prob real,
  sim_prob real,
  sim_runs integer,
  p_canonical real,
  p_cal real,
  raw_sim_prob real,
  cal_key text,
  board_pulled_at timestamptz,
  result text,
  actual real,
  graded_at timestamptz,
  created_at timestamptz not null default now()
);
