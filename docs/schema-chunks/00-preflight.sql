-- Props-ai schema preflight -- run this FIRST, before chunk 01.
--
-- Phone instructions: paste this whole file into the Supabase SQL editor
-- and run it. It is 5 read-only queries. GATE: every query must return
-- ZERO rows before you run chunks 01-12, because the unique indexes in
-- the chunks cannot be created while duplicates exist. If a query returns
-- rows, dedupe that table first (keep the newest / graded row), then
-- re-run this preflight until all 5 return zero rows.
-- A query erroring because its table does not exist yet is FINE -- that
-- table gets created by the chunks, empty, so it has no duplicates.
-- After preflight passes: clear the editor completely, then run chunks
-- 01 through 12 in order, clearing the editor between each one.

select pick_key, count(*) from public.props_picks group by 1 having count(*) > 1;
select pick_key, count(*) from public.props_outcomes group by 1 having count(*) > 1;
select sport, player, market, game_id, count(*) from public.props_hist_lines
  group by 1,2,3,4 having count(*) > 1;
select event_id, count(*) from public.props_board group by 1 having count(*) > 1;
select key, count(*) from public.props_settings group by 1 having count(*) > 1;
