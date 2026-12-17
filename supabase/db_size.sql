-- Database size for the scheduled pull's full-database guard.
-- Run once in the Supabase SQL editor (or as a migration). Until it exists
-- the guard reads "unknown" and the pull carries on exactly as before.
-- On Dec 17 2026 the free 500 MB database filled, Supabase made it
-- read-only, and three odds pulls were missed. With this function the
-- pull pauses new stat loading before the database gets that full.
create or replace function public.props_db_size_mb()
returns numeric
language sql
stable
security definer
set search_path = ''
as $$
  select round(pg_catalog.pg_database_size(pg_catalog.current_database()) / 1048576.0, 1)
$$;

-- Only the server-side secret key (service_role) may call it.
revoke all on function public.props_db_size_mb() from public, anon, authenticated;
grant execute on function public.props_db_size_mb() to service_role;
