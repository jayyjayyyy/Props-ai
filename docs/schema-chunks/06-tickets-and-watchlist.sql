-- Props-ai schema chunk 6 of 12 (tickets-and-watchlist) -- lines 254-303 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

create table if not exists public.props_tickets (
  id bigint generated always as identity primary key,
  sport text,
  source text,
  legs jsonb,
  price integer,
  stake numeric,
  book text,
  seen_price integer,
  seen_book text,
  executed_at timestamptz,
  first_start timestamptz,
  last_start timestamptz,
  img_hash text,
  result text,
  leg_results jsonb,
  graded_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.props_tickets add column if not exists id bigint generated always as identity;
alter table public.props_tickets add column if not exists sport text;
alter table public.props_tickets add column if not exists source text;
alter table public.props_tickets add column if not exists legs jsonb;
alter table public.props_tickets add column if not exists price integer;
alter table public.props_tickets add column if not exists stake numeric;
alter table public.props_tickets add column if not exists book text;
alter table public.props_tickets add column if not exists seen_price integer;
alter table public.props_tickets add column if not exists seen_book text;
alter table public.props_tickets add column if not exists executed_at timestamptz;
alter table public.props_tickets add column if not exists first_start timestamptz;
alter table public.props_tickets add column if not exists last_start timestamptz;
alter table public.props_tickets add column if not exists img_hash text;
alter table public.props_tickets add column if not exists result text;
alter table public.props_tickets add column if not exists leg_results jsonb;
alter table public.props_tickets add column if not exists graded_at timestamptz;
alter table public.props_tickets add column if not exists created_at timestamptz not null default now();

create table if not exists public.props_watchlist (
  id bigint generated always as identity primary key,
  sport text,
  event_id text not null,
  game text,
  commence_time timestamptz,
  market text not null,
  selection text not null,
  side text not null,
  point numeric,
  target_type text not null default 'american',
  target_price numeric not null,
  book text,
  active boolean not null default true,
  last_alert_at timestamptz,
  last_alert_price numeric,
  created_at timestamptz not null default now()
);
