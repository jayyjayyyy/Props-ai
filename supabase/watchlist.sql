-- Watchlist + clicked-game line tracking. Run once in Supabase SQL editor.
-- The app talks to Supabase with the secret key server-side only, so RLS is
-- enabled with no public policies (secret key bypasses RLS).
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
  target_type text not null default 'american' check (target_type in ('american','cents')),
  target_price numeric not null,
  book text,
  active boolean not null default true,
  last_alert_at timestamptz,
  last_alert_price numeric,
  created_at timestamptz not null default now()
);
create index if not exists props_watchlist_event_idx
  on public.props_watchlist (event_id) where active;
alter table public.props_watchlist enable row level security;

create table if not exists public.props_tracked_games (
  event_id text primary key,
  sport text,
  game text,
  commence_time timestamptz,
  clicked_at timestamptz not null default now(),
  opening_captured_at timestamptz,
  closing_captured_at timestamptz
);
alter table public.props_tracked_games enable row level security;
