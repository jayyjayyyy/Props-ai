-- Props-ai full Supabase schema (all 13 tables). Idempotent: safe to run
-- on a fresh project or re-run on the live one. Run in the Supabase SQL
-- editor. The app/jobs use the secret/service key server-side only, so RLS
-- is enabled with NO public policies and anon/authenticated are revoked.
--
-- PREFLIGHT (run these first on an existing database; each must return
-- zero rows before the unique indexes below can be created — if a query
-- returns rows, dedupe keeping the newest/graded row, then re-run):
--   select pick_key, count(*) from public.props_picks group by 1 having count(*) > 1;
--   select pick_key, count(*) from public.props_outcomes group by 1 having count(*) > 1;
--   select sport, player, market, game_id, count(*) from public.props_hist_lines
--     group by 1,2,3,4 having count(*) > 1;
--   select event_id, count(*) from public.props_board group by 1 having count(*) > 1;
--   select key, count(*) from public.props_settings group by 1 having count(*) > 1;
-- (Tables that don't exist yet will error in preflight — that's fine.)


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

alter table public.props_picks add column if not exists id bigint generated always as identity;
alter table public.props_picks add column if not exists pick_key text;
alter table public.props_picks add column if not exists sport text;
alter table public.props_picks add column if not exists event_id text;
alter table public.props_picks add column if not exists game text;
alter table public.props_picks add column if not exists home_team text;
alter table public.props_picks add column if not exists away_team text;
alter table public.props_picks add column if not exists commence_time timestamptz;
alter table public.props_picks add column if not exists market text;
alter table public.props_picks add column if not exists selection text;
alter table public.props_picks add column if not exists side text;
alter table public.props_picks add column if not exists point numeric;
alter table public.props_picks add column if not exists prob real;
-- A bet you add at a line the app never priced has no chance of its own.
alter table public.props_picks alter column prob drop not null;
alter table public.props_picks add column if not exists price integer;
alter table public.props_picks add column if not exists book text;
alter table public.props_picks add column if not exists ev real;
alter table public.props_picks add column if not exists alerts text;
alter table public.props_picks add column if not exists book_probs jsonb;
alter table public.props_picks add column if not exists verdict text;
alter table public.props_picks add column if not exists model_prob real;
alter table public.props_picks add column if not exists model_checks jsonb;
alter table public.props_picks add column if not exists units real;
alter table public.props_picks add column if not exists team text;
alter table public.props_picks add column if not exists market_prob real;
alter table public.props_picks add column if not exists sim_prob real;
alter table public.props_picks add column if not exists sim_runs integer;
alter table public.props_picks add column if not exists p_canonical real;
alter table public.props_picks add column if not exists p_cal real;
alter table public.props_picks add column if not exists raw_sim_prob real;
alter table public.props_picks add column if not exists cal_key text;
alter table public.props_picks add column if not exists board_pulled_at timestamptz;
alter table public.props_picks add column if not exists result text;
alter table public.props_picks add column if not exists actual real;
alter table public.props_picks add column if not exists graded_at timestamptz;
alter table public.props_picks add column if not exists created_at timestamptz not null default now();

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

alter table public.props_player_game_logs add column if not exists league text;
alter table public.props_player_game_logs add column if not exists espn_event_id text;
alter table public.props_player_game_logs add column if not exists game_date timestamptz;
alter table public.props_player_game_logs add column if not exists player_id text;
alter table public.props_player_game_logs add column if not exists player_name text not null default '';
alter table public.props_player_game_logs add column if not exists player_key text not null default '';
alter table public.props_player_game_logs add column if not exists position text not null default '';
alter table public.props_player_game_logs add column if not exists team_id text not null default '';
alter table public.props_player_game_logs add column if not exists team text not null default '';
alter table public.props_player_game_logs add column if not exists team_abbr text not null default '';
alter table public.props_player_game_logs add column if not exists opponent_id text not null default '';
alter table public.props_player_game_logs add column if not exists opponent text not null default '';
alter table public.props_player_game_logs add column if not exists opponent_abbr text not null default '';
alter table public.props_player_game_logs add column if not exists home_away text not null default '';
alter table public.props_player_game_logs add column if not exists starter boolean not null default false;
alter table public.props_player_game_logs add column if not exists did_not_play boolean not null default false;
alter table public.props_player_game_logs add column if not exists played boolean not null default false;
alter table public.props_player_game_logs add column if not exists stats jsonb not null default '{}'::jsonb;
alter table public.props_player_game_logs add column if not exists source text not null default 'espn_summary';
alter table public.props_player_game_logs add column if not exists fetched_at timestamptz not null default now();

create table if not exists public.props_player_priors (
  league text not null,
  season integer not null,
  player_key text not null,
  player_name text not null default '',
  team text not null default '',
  position text not null default '',
  games integer not null,
  per_game jsonb not null default '{}'::jsonb,
  shooting jsonb not null default '{}'::jsonb,
  totals jsonb not null default '{}'::jsonb,
  player_ranking real,
  rank_per_game real,
  source text not null default '',
  fetched_at timestamptz not null default now(),
  primary key (league, season, player_key)
);

alter table public.props_player_priors add column if not exists league text;
alter table public.props_player_priors add column if not exists season integer;
alter table public.props_player_priors add column if not exists player_key text;
alter table public.props_player_priors add column if not exists player_name text not null default '';
alter table public.props_player_priors add column if not exists team text not null default '';
alter table public.props_player_priors add column if not exists position text not null default '';
alter table public.props_player_priors add column if not exists games integer;
alter table public.props_player_priors add column if not exists per_game jsonb not null default '{}'::jsonb;
alter table public.props_player_priors add column if not exists shooting jsonb not null default '{}'::jsonb;
alter table public.props_player_priors add column if not exists totals jsonb not null default '{}'::jsonb;
alter table public.props_player_priors add column if not exists player_ranking real;
alter table public.props_player_priors add column if not exists rank_per_game real;
alter table public.props_player_priors add column if not exists source text not null default '';
alter table public.props_player_priors add column if not exists fetched_at timestamptz not null default now();


-- Unique keys the app's on_conflict upserts rely on. Each is made only when
-- the table has no unique index on those columns yet: tables created by this
-- file already get one from their primary key or unique constraint, and a
-- second copy only slows every write (Supabase advisor: duplicate index).
do $$
declare k record;
begin
  for k in select * from (values
      ('props_picks', 'props_picks_pick_key_uidx', 'pick_key'),
      ('props_outcomes', 'props_outcomes_pick_key_uidx', 'pick_key'),
      ('props_hist_lines', 'props_hist_lines_uidx', 'sport, player, market, game_id')) v(t, n, cols)
  loop
    if not exists (
        select 1 from pg_index i
        where i.indrelid = ('public.' || k.t)::regclass and i.indisunique and i.indpred is null
          and (select string_agg(a.attname, ', ' order by x.ord)
               from unnest(i.indkey) with ordinality x(attnum, ord)
               join pg_attribute a on a.attrelid = i.indrelid and a.attnum = x.attnum) = k.cols) then
      execute format('create unique index if not exists %I on public.%I (%s)', k.n, k.t, k.cols);
    end if;
  end loop;
end $$;

-- Query indexes (grading, CLV/snapshot history, tonight boards, DvP logs).
create index if not exists props_picks_result_time_idx on public.props_picks (result, commence_time desc);
create index if not exists props_picks_event_idx on public.props_picks (event_id);
create index if not exists props_outcomes_result_time_idx on public.props_outcomes (result, commence_time desc);
create index if not exists props_board_sport_time_idx on public.props_board (sport, commence_time);
create index if not exists props_board_ungraded_idx on public.props_board (commence_time) where graded_at is null;
create index if not exists props_snapshots_event_idx
  on public.props_snapshots (event_id, market, selection, side, point, taken_at);
create index if not exists props_bets_result_idx on public.props_bets (result, created_at desc);
-- One row per Kalshi fill. An older sync could save the same fill twice, so the copies go first (the oldest stays).
delete from public.props_bets a using public.props_bets b
  where a.kalshi_fill_id = b.kalshi_fill_id and a.id > b.id;
create unique index if not exists props_bets_kalshi_fill_idx on public.props_bets (kalshi_fill_id);
create index if not exists props_tickets_result_idx on public.props_tickets (result, created_at desc);
create index if not exists props_watchlist_event_idx on public.props_watchlist (event_id) where active;
create index if not exists props_game_results_league_date_idx on public.props_game_results (league, game_date desc);
create index if not exists props_game_results_home_idx on public.props_game_results (league, home_team_id, game_date desc);
create index if not exists props_game_results_away_idx on public.props_game_results (league, away_team_id, game_date desc);
create index if not exists props_player_game_logs_pid_idx on public.props_player_game_logs (league, player_id, game_date desc);
create index if not exists props_player_game_logs_team_idx on public.props_player_game_logs (league, team_id, game_date desc);
create index if not exists props_player_game_logs_date_idx on public.props_player_game_logs (league, game_date desc);


alter table public.props_settings enable row level security;
revoke all on public.props_settings from anon, authenticated;
grant all on public.props_settings to service_role;

alter table public.props_picks enable row level security;
revoke all on public.props_picks from anon, authenticated;
grant all on public.props_picks to service_role;

alter table public.props_outcomes enable row level security;
revoke all on public.props_outcomes from anon, authenticated;
grant all on public.props_outcomes to service_role;

alter table public.props_board enable row level security;
revoke all on public.props_board from anon, authenticated;
grant all on public.props_board to service_role;

alter table public.props_snapshots enable row level security;
revoke all on public.props_snapshots from anon, authenticated;
grant all on public.props_snapshots to service_role;

alter table public.props_bets enable row level security;
revoke all on public.props_bets from anon, authenticated;
grant all on public.props_bets to service_role;

alter table public.props_tickets enable row level security;
revoke all on public.props_tickets from anon, authenticated;
grant all on public.props_tickets to service_role;

alter table public.props_watchlist enable row level security;
revoke all on public.props_watchlist from anon, authenticated;
grant all on public.props_watchlist to service_role;

alter table public.props_tracked_games enable row level security;
revoke all on public.props_tracked_games from anon, authenticated;
grant all on public.props_tracked_games to service_role;

alter table public.props_hist_lines enable row level security;
revoke all on public.props_hist_lines from anon, authenticated;
grant all on public.props_hist_lines to service_role;

alter table public.props_game_results enable row level security;
revoke all on public.props_game_results from anon, authenticated;
grant all on public.props_game_results to service_role;

alter table public.props_player_game_logs enable row level security;
revoke all on public.props_player_game_logs from anon, authenticated;
grant all on public.props_player_game_logs to service_role;

alter table public.props_player_priors enable row level security;
revoke all on public.props_player_priors from anon, authenticated;
grant all on public.props_player_priors to service_role;
