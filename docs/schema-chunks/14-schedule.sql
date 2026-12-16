-- Props-ai schema chunk 14 (reliable schedule). OPTIONAL. Phone instructions:
-- CLEAR the SQL editor completely before pasting, paste, delete any
-- stray extra ')' at the very end, run.
--
-- GitHub runs scheduled workflows on a best-effort basis and skips most of
-- them on quiet repos: from Dec 12 to 15, 2026 the 30-minute odds pull ran
-- 6 times and the morning grading never ran. This chunk has Supabase start
-- the same two workflows on time instead (pg_cron + pg_net), through
-- GitHub's "run workflow" API. The GitHub schedules stay as a backup; a
-- run that finds nothing due does no odds work.
--
-- Before running it, save a GitHub token in Supabase Vault:
--   1. GitHub -> Settings -> Developer settings -> Fine-grained tokens ->
--      Generate new token. Repository access: only Props-ai.
--      Permissions: Actions = Read and write. Nothing else.
--   2. Supabase -> Project Settings -> Vault -> Add new secret.
--      Name: props_github_token   Secret: the token.
-- Never paste the token into a chat, a file or this SQL.
--
-- Then run this chunk once. Until the secret exists the jobs do nothing.
-- Idempotent: safe to re-run. To stop it:
--   select cron.unschedule('props-pull-odds');
--   select cron.unschedule('props-grade-bets');

create extension if not exists pg_cron;
create extension if not exists pg_net;

create or replace function public.props_run_workflow(workflow text)
returns void
language plpgsql
security definer
set search_path = public, extensions
as $$
declare
  tok text;
begin
  select decrypted_secret into tok
    from vault.decrypted_secrets where name = 'props_github_token' limit 1;
  if tok is null or tok = '' then
    return;  -- no token saved yet: leave it to GitHub's own schedule
  end if;
  perform net.http_post(
    url := 'https://api.github.com/repos/jayyjayyyy/Props-ai/actions/workflows/' || workflow || '/dispatches',
    body := jsonb_build_object('ref', 'main'),
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || tok,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'props-ai-schedule'),
    timeout_milliseconds := 10000);
end;
$$;

-- Only the scheduler may call it (it reads the token).
revoke all on function public.props_run_workflow(text) from public;
revoke all on function public.props_run_workflow(text) from anon, authenticated;

-- Same times as the workflows (UTC): every 30 minutes 8 AM - 1 AM Eastern,
-- and grading at 9 AM and noon Eastern.
select cron.schedule('props-pull-odds', '*/30 13-23,0-5 * * *',
                     $$select public.props_run_workflow('pull-odds.yml')$$);
select cron.schedule('props-grade-bets', '0 14,17 * * *',
                     $$select public.props_run_workflow('grade-bets.yml')$$);
