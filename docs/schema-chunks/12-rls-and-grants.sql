-- Props-ai schema chunk 12 of 12 (rls-and-grants) -- lines 529-579 of supabase/schema.sql.
-- Run order: 00-preflight.sql first (must pass), then chunks 01-12 in order.
-- Phone instructions: CLEAR the SQL editor completely before pasting this
-- chunk (leftover text from the last chunk is the #1 cause of errors),
-- paste, run, and check the result before moving on. Before running,
-- look at the very END of what you pasted: if there is a stray extra ')'
-- after the last ';' (a paste artifact), delete it -- it is not part of
-- this chunk and will error. Everything is idempotent, so re-running a
-- chunk that already succeeded is safe.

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
