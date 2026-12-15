-- Props-ai schema chunk 3 of 12 (outcomes) -- lines 102-160 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

create table if not exists public.props_outcomes (
  id bigint generated always as identity primary key,
  pick_key text not null,
  sport text,
  event_id text,
  game text,
  commence_time timestamptz,
  market text,
  selection text,
  side text,
  point numeric,
  prob real,
  ev real,
  market_prob real,
  true_prob real,
  edge_pp real,
  price integer,
  book text,
  book_probs jsonb,
  model_prob real,
  model_checks jsonb,
  sim_prob real,
  sim_runs integer,
  verdict text,
  actual real,
  result text,
  board_pulled_at timestamptz,
  graded_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.props_outcomes add column if not exists id bigint generated always as identity;
alter table public.props_outcomes add column if not exists pick_key text;
alter table public.props_outcomes add column if not exists sport text;
alter table public.props_outcomes add column if not exists event_id text;
alter table public.props_outcomes add column if not exists game text;
alter table public.props_outcomes add column if not exists commence_time timestamptz;
alter table public.props_outcomes add column if not exists market text;
alter table public.props_outcomes add column if not exists selection text;
alter table public.props_outcomes add column if not exists side text;
alter table public.props_outcomes add column if not exists point numeric;
alter table public.props_outcomes add column if not exists prob real;
alter table public.props_outcomes add column if not exists ev real;
alter table public.props_outcomes add column if not exists market_prob real;
alter table public.props_outcomes add column if not exists true_prob real;
alter table public.props_outcomes add column if not exists edge_pp real;
alter table public.props_outcomes add column if not exists price integer;
alter table public.props_outcomes add column if not exists book text;
alter table public.props_outcomes add column if not exists book_probs jsonb;
alter table public.props_outcomes add column if not exists model_prob real;
alter table public.props_outcomes add column if not exists model_checks jsonb;
alter table public.props_outcomes add column if not exists sim_prob real;
alter table public.props_outcomes add column if not exists sim_runs integer;
alter table public.props_outcomes add column if not exists verdict text;
alter table public.props_outcomes add column if not exists actual real;
alter table public.props_outcomes add column if not exists result text;
alter table public.props_outcomes add column if not exists board_pulled_at timestamptz;
alter table public.props_outcomes add column if not exists graded_at timestamptz;
alter table public.props_outcomes add column if not exists created_at timestamptz not null default now();
