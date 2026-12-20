-- Props-ai schema chunk 15 (BettingPros projections). OPTIONAL. Phone instructions:
-- CLEAR the SQL editor completely before pasting, paste, delete any
-- stray extra ')' at the very end, run.
--
-- Holds BettingPros' projection for each prop, saved by jobs/bp_pull.py a
-- few times a day, so scripts/bp_eval.py can test them against graded props.
-- Collection only: the app's numbers do not read this table.
-- Idempotent: safe to re-run.

create table if not exists public.props_bp_projections (
  id bigint generated always as identity primary key,
  sport text not null,
  market_id integer not null,
  player text not null,
  pkey text not null,
  line numeric not null,
  over_odds real,
  under_odds real,
  proj_value real,
  proj_diff real,
  rec_side text,
  prob real,
  ev real,
  bet_rating real,
  slot text not null,
  fetched_at timestamptz not null,
  created_at timestamptz not null default now(),
  unique (sport, market_id, pkey, line, slot)
);

create index if not exists props_bp_projections_fetched on public.props_bp_projections (sport, fetched_at);

alter table public.props_bp_projections enable row level security;
revoke all on public.props_bp_projections from anon, authenticated;
grant all on public.props_bp_projections to service_role;
