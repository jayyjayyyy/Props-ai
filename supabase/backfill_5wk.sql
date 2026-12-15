-- Five-week stats backfill tables (backfill_5wk.py).
-- Run once in the Supabase SQL editor, then:
--   python backfill_5wk.py --weeks 5
-- (SUPABASE_URL / SUPABASE_KEY in the environment; stats only, no odds.)
--
-- RLS is enabled with NO public policies on purpose: the secret/service key
-- used by the job and the app server-side bypasses RLS, while anon and
-- authenticated roles get nothing. Do not add permissive policies here --
-- these rows are for the server-side model/backtests, not the browser.

create table if not exists public.props_game_results (
    league          text not null check (league in
                        ('NBA', 'NHL', 'NFL', 'NCAAB', 'NCAAF', 'MLB')),
    espn_event_id   text not null,
    game_date       timestamptz not null,
    season_year     integer,
    season_type     integer,
    status          text not null default '',
    completed       boolean not null default false,
    home_team_id    text not null default '',
    home_team       text not null default '',
    home_abbr       text not null default '',
    home_score      real,
    home_record     text not null default '',
    away_team_id    text not null default '',
    away_team       text not null default '',
    away_abbr       text not null default '',
    away_score      real,
    away_record     text not null default '',
    neutral_site    boolean not null default false,
    conference_game boolean not null default false,
    venue           text not null default '',
    linescores      jsonb not null default '{}'::jsonb,  -- {"home": [...], "away": [...]}
    team_stats      jsonb not null default '{}'::jsonb,  -- {"home": {stat: value}, "away": {...}}
    source          text not null default 'espn_scoreboard',
    fetched_at      timestamptz not null default now(),
    primary key (league, espn_event_id)
);

create table if not exists public.props_player_game_logs (
    league          text not null check (league in
                        ('NBA', 'NHL', 'NFL', 'NCAAB', 'NCAAF', 'MLB')),
    espn_event_id   text not null,
    game_date       timestamptz not null,
    player_id       text not null,  -- ESPN athlete id, or 'name:<player_key>' if ESPN sent none
    player_name     text not null default '',
    player_key      text not null default '',  -- core.pkey(name): joins to picks/boards
    position        text not null default '',
    team_id         text not null default '',
    team            text not null default '',
    team_abbr       text not null default '',
    opponent_id     text not null default '',
    opponent        text not null default '',
    opponent_abbr   text not null default '',
    home_away       text not null default '' check (home_away in ('home', 'away', '')),
    starter         boolean not null default false,
    did_not_play    boolean not null default false,
    played          boolean not null default false,  -- false = DNP/0:00/all-zero void, not a zero
    stats           jsonb not null default '{}'::jsonb,  -- ESPN raw stat names/values;
                        -- pitching stats carry the p_ prefix, exactly like core.box_stats,
                        -- so core.stat_value / model.value read a stored row unchanged
    source          text not null default 'espn_summary',
    fetched_at      timestamptz not null default now(),
    primary key (league, espn_event_id, player_id)
);

create index if not exists props_game_results_league_date_idx
    on public.props_game_results (league, game_date desc);
create index if not exists props_game_results_home_idx
    on public.props_game_results (league, home_team_id, game_date desc);
create index if not exists props_game_results_away_idx
    on public.props_game_results (league, away_team_id, game_date desc);
create index if not exists props_player_game_logs_player_idx
    on public.props_player_game_logs (league, player_key, game_date desc);
create index if not exists props_player_game_logs_team_idx
    on public.props_player_game_logs (league, team_id, game_date desc);
create index if not exists props_player_game_logs_date_idx
    on public.props_player_game_logs (league, game_date desc);

alter table public.props_game_results enable row level security;
alter table public.props_player_game_logs enable row level security;

-- No policies: only the secret/service key (which bypasses RLS) can read or
-- write. Explicitly revoke the default Supabase grants from public roles.
revoke all on public.props_game_results from anon, authenticated;
revoke all on public.props_player_game_logs from anon, authenticated;
grant all on public.props_game_results to service_role;
grant all on public.props_player_game_logs to service_role;

-- Prior-season player aggregates (nba_prior.py; currently the uploaded 2025
-- NBA ranking CSV). Aggregates only: per-game rates and shooting splits
-- derived from season totals, no dates/opponents/minutes/game logs.
create table if not exists public.props_player_priors (
    league         text not null,
    season         integer not null,
    player_key     text not null,  -- core.pkey(name)
    player_name    text not null default '',
    team           text not null default '',  -- as listed in the source (current team)
    position       text not null default '',
    games          integer not null check (games > 0),
    per_game       jsonb not null default '{}'::jsonb,  -- {market: rate}, model market names
    shooting       jsonb not null default '{}'::jsonb,  -- fg/fg2/fg3/ft/efg/ts pct, rates
    totals         jsonb not null default '{}'::jsonb,  -- raw season totals as uploaded
    player_ranking real,  -- source's own ranking, undocumented; preserved, unused
    rank_per_game  real,
    source         text not null default '',
    fetched_at     timestamptz not null default now(),
    primary key (league, season, player_key)
);

alter table public.props_player_priors enable row level security;
revoke all on public.props_player_priors from anon, authenticated;
grant all on public.props_player_priors to service_role;
