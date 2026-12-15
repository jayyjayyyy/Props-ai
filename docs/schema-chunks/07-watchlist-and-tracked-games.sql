-- Props-ai schema chunk 7 of 12 (watchlist-and-tracked-games) -- lines 305-338 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

alter table public.props_watchlist add column if not exists id bigint generated always as identity;
alter table public.props_watchlist add column if not exists sport text;
alter table public.props_watchlist add column if not exists event_id text;
alter table public.props_watchlist add column if not exists game text;
alter table public.props_watchlist add column if not exists commence_time timestamptz;
alter table public.props_watchlist add column if not exists market text;
alter table public.props_watchlist add column if not exists selection text;
alter table public.props_watchlist add column if not exists side text;
alter table public.props_watchlist add column if not exists point numeric;
alter table public.props_watchlist add column if not exists target_type text not null default 'american';
alter table public.props_watchlist add column if not exists target_price numeric;
alter table public.props_watchlist add column if not exists book text;
alter table public.props_watchlist add column if not exists active boolean not null default true;
alter table public.props_watchlist add column if not exists last_alert_at timestamptz;
alter table public.props_watchlist add column if not exists last_alert_price numeric;
alter table public.props_watchlist add column if not exists created_at timestamptz not null default now();

create table if not exists public.props_tracked_games (
  event_id text primary key,
  sport text,
  game text,
  commence_time timestamptz,
  clicked_at timestamptz not null default now(),
  opening_captured_at timestamptz,
  closing_captured_at timestamptz
);

alter table public.props_tracked_games add column if not exists event_id text;
alter table public.props_tracked_games add column if not exists sport text;
alter table public.props_tracked_games add column if not exists game text;
alter table public.props_tracked_games add column if not exists commence_time timestamptz;
alter table public.props_tracked_games add column if not exists clicked_at timestamptz not null default now();
alter table public.props_tracked_games add column if not exists opening_captured_at timestamptz;
alter table public.props_tracked_games add column if not exists closing_captured_at timestamptz;
