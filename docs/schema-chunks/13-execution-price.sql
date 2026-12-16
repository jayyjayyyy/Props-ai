-- Props-ai schema chunk 13 (execution-price) -- run this ONE chunk if
-- you already ran chunks 01-12 before Dec 15, 2026. Fresh installs get
-- these columns from chunks 05/06 and can skip it. Phone instructions:
-- CLEAR the SQL editor completely before pasting, paste, delete any
-- stray extra ')' at the very end, run. Idempotent: safe to re-run.
-- Until this runs, the app still saves the price/book/stake you got;
-- only the app-seen price (slippage) waits.

alter table public.props_bets add column if not exists seen_price integer;
alter table public.props_bets add column if not exists seen_book text;
alter table public.props_bets add column if not exists executed_at timestamptz;
alter table public.props_tickets add column if not exists seen_price integer;
alter table public.props_tickets add column if not exists seen_book text;
alter table public.props_tickets add column if not exists executed_at timestamptz;
