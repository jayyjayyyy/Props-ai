-- Props-ai schema chunk 4 of 12 (board-and-snapshots) -- lines 162-216 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

create table if not exists public.props_board (
  event_id text primary key,
  sport text,
  game text,
  home_team text,
  away_team text,
  commence_time timestamptz,
  pulled_at timestamptz,
  rows jsonb,
  ctx jsonb,
  raw jsonb,
  graded_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.props_board add column if not exists event_id text;
alter table public.props_board add column if not exists sport text;
alter table public.props_board add column if not exists game text;
alter table public.props_board add column if not exists home_team text;
alter table public.props_board add column if not exists away_team text;
alter table public.props_board add column if not exists commence_time timestamptz;
alter table public.props_board add column if not exists pulled_at timestamptz;
alter table public.props_board add column if not exists rows jsonb;
alter table public.props_board add column if not exists ctx jsonb;
alter table public.props_board add column if not exists raw jsonb;
alter table public.props_board add column if not exists graded_at timestamptz;
alter table public.props_board add column if not exists created_at timestamptz not null default now();

create table if not exists public.props_snapshots (
  id bigint generated always as identity primary key,
  sport text,
  event_id text,
  market text,
  selection text,
  side text,
  point numeric,
  fair_prob real,
  best_price numeric,
  best_book text,
  n_books integer,
  taken_at timestamptz not null default now()
);

alter table public.props_snapshots add column if not exists id bigint generated always as identity;
alter table public.props_snapshots add column if not exists sport text;
alter table public.props_snapshots add column if not exists event_id text;
alter table public.props_snapshots add column if not exists market text;
alter table public.props_snapshots add column if not exists selection text;
alter table public.props_snapshots add column if not exists side text;
alter table public.props_snapshots add column if not exists point numeric;
alter table public.props_snapshots add column if not exists fair_prob real;
alter table public.props_snapshots add column if not exists best_price numeric;
alter table public.props_snapshots add column if not exists best_book text;
alter table public.props_snapshots add column if not exists n_books integer;
alter table public.props_snapshots add column if not exists taken_at timestamptz not null default now();
