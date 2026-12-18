-- Better Bets AI: database cleanup, Dec 18 2026. Run by hand, once, in the
-- Supabase SQL editor. Nothing in the app depends on these steps.

-- 1) Duplicate indexes (Supabase advisor). Each table keeps the index behind
--    its primary key or unique constraint; the copies only slow writes.
--    on_conflict upserts on pick_key keep working with the remaining index.
drop index if exists public.props_board_sport_time;         -- same as props_board_sport_time_idx
drop index if exists public.props_hist_lines_uidx;          -- same as props_hist_lines_pkey
drop index if exists public.props_outcomes_pick_key_uidx;   -- same as props_outcomes_pkey
drop index if exists public.props_picks_pick_key_uidx;      -- same as props_picks_pick_key_key

-- 2) Optional: move pg_net out of the public schema (Supabase advisor
--    warning). pg_net can't be moved in place, so it is removed and added
--    back in the extensions schema. Its functions stay at net.http_post, so
--    props_run_workflow and the two cron jobs keep working. Its log of past
--    requests is cleared. Run it away from :00 and :30, when the odds pull fires.
-- begin;
--   drop extension if exists pg_net;
--   create extension pg_net schema extensions;
-- commit;
