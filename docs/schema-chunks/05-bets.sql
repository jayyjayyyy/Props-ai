-- Props-ai schema chunk 5 of 12 (bets) -- lines 218-252 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

create table if not exists public.props_bets (
  id bigint generated always as identity primary key,
  pick_key text,
  sport text,
  event_id text,
  game text,
  commence_time timestamptz,
  market text,
  selection text,
  side text,
  point numeric,
  price integer,
  book text,
  stake numeric,
  seen_price integer,
  seen_book text,
  executed_at timestamptz,
  result text,
  graded_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.props_bets add column if not exists id bigint generated always as identity;
alter table public.props_bets add column if not exists pick_key text;
alter table public.props_bets add column if not exists sport text;
alter table public.props_bets add column if not exists event_id text;
alter table public.props_bets add column if not exists game text;
alter table public.props_bets add column if not exists commence_time timestamptz;
alter table public.props_bets add column if not exists market text;
alter table public.props_bets add column if not exists selection text;
alter table public.props_bets add column if not exists side text;
alter table public.props_bets add column if not exists point numeric;
alter table public.props_bets add column if not exists price integer;
alter table public.props_bets add column if not exists book text;
alter table public.props_bets add column if not exists stake numeric;
alter table public.props_bets add column if not exists seen_price integer;
alter table public.props_bets add column if not exists seen_book text;
alter table public.props_bets add column if not exists executed_at timestamptz;
alter table public.props_bets add column if not exists result text;
alter table public.props_bets add column if not exists graded_at timestamptz;
alter table public.props_bets add column if not exists created_at timestamptz not null default now();
alter table public.props_bets add column if not exists kalshi_fill_id text;
alter table public.props_bets add column if not exists kalshi_order_id text;
alter table public.props_bets add column if not exists kalshi_ticker text;
alter table public.props_bets add column if not exists fill_cents numeric;
alter table public.props_bets add column if not exists fill_fee numeric;
alter table public.props_bets add column if not exists is_taker boolean;
