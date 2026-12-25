-- The Record page's scoreboard, added up in the database so the app never
-- loads every graded line. Read-only. One prop counts once however many of its
-- lines were graded, and the error margin is worked out game by game, because
-- lines from one game win and lose together.
create or replace function public.props_scoreboard(p_days integer default 14)
returns table (section text, sport text, label text, lines bigint, games bigint,
               said double precision, hit double precision, value double precision, se double precision)
language sql stable security invoker set search_path = public as $$
with o as (
  select o.sport, o.event_id, o.market, o.prob::float8 p, (o.result = 'win')::int::float8 y,
         (case when o.price > 0 then 1 + o.price / 100.0 else 1 + 100.0 / abs(o.price) end)::float8 d,
         o.selection
  from props_outcomes o
  where o.result in ('win', 'loss') and o.prob between 0.01 and 0.99 and abs(o.price) between 100 and 400
    and o.sport in ('NBA', 'NFL', 'NHL', 'MLB') and o.board_pulled_at < o.commence_time
    and o.commence_time >= now() - make_interval(days => greatest(1, least(p_days, 3650)))
), r as (
  select 'value' section, sport, event_id, selection, market, p, y, y * d - 1 v,
         case when p * d - 1 >= 0.04 then '1' when p * d - 1 >= 0.02 then '2'
              when p * d - 1 >= 0 then '3' else '4' end label from o
  union all
  select 'type', sport, event_id, selection, market, p, y, y * d - 1, market from o where p * d - 1 >= 0.02
  union all
  select 'said', sport, event_id, selection, market, p, y, y - p,
         case when p >= 0.7 then '70' when p >= 0.65 then '65' when p >= 0.6 then '60'
              when p >= 0.55 then '55' else '50' end from o where p > 0.5
), w as (
  select *, 1.0 / count(*) over (partition by section, label, event_id, market, selection) w from r
), g as (
  select section, sport, label, event_id, count(*) n, sum(w) w, sum(w * v) v, sum(w * p) p, sum(w * y) y
  from w group by 1, 2, 3, 4
), t as (
  select section, sport, label, sum(n)::bigint n, count(*) games, sum(w) w, sum(v) / sum(w) v,
         sum(p) / sum(w) p, sum(y) / sum(w) y from g group by 1, 2, 3
)
select t.section, t.sport, t.label, t.n, t.games, t.p, t.y, t.v,
       sqrt(sum(power(g.v - t.v * g.w, 2)) * t.games / nullif(t.games - 1, 0)) / t.w
from t join g using (section, sport, label)
group by t.section, t.sport, t.label, t.n, t.games, t.p, t.y, t.v, t.w
order by 1, 2, 3
$$;
revoke all on function public.props_scoreboard(integer) from public, anon, authenticated;
grant execute on function public.props_scoreboard(integer) to service_role;
