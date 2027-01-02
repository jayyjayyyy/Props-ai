-- Shadow-only chronological dependence diagnostic.
-- Train: 2026-12-12 through 2026-12-25 UTC.
-- Holdout: 2026-12-26 through 2027-01-02 UTC.
-- This scores standardized event-level residual pairs with a bivariate
-- Gaussian diagnostic. It is NOT a discrete betting-probability log loss,
-- not a profit/ROI test, and not sufficient for production promotion.

with raw as (
 select sport,event_id,commence_time,lower(trim(selection)) player,
        lower(trim(market)) market,lower(trim(side)) side,board_pulled_at,
        case when model_prob>1 then model_prob/100.0 else model_prob end p,
        case when result='win' then 1.0 else 0.0 end y
 from public.props_outcomes
 where result in ('win','loss') and model_prob is not null
   and event_id is not null and selection is not null
   and board_pulled_at<commence_time and graded_at>=commence_time
   and commence_time >= '2026-12-12' and commence_time < '2027-01-03'
),
snap as (
 select sport,event_id,commence_time,player,market,side,board_pulled_at,
        avg((y-p)/sqrt(greatest(.01,least(.99,p))*(1-greatest(.01,least(.99,p))))) x
 from raw where p between .001 and .999
 group by sport,event_id,commence_time,player,market,side,board_pulled_at
),
ranked as (
 select *,row_number() over(
   partition by sport,event_id,player,market,side order by board_pulled_at desc
 ) rn from snap
),
event_market as (
 select sport,event_id,commence_time,market||'|'||side col,avg(x) x
 from ranked where rn=1
 group by sport,event_id,commence_time,market,side
),
train_stats as (
 select sport,col,avg(x) mu,stddev_samp(x) sd,count(*) n
 from event_market where commence_time<'2026-12-26'
 group by sport,col
 having count(*)>=30 and stddev_samp(x)>1e-9
),
train_pairs as (
 select a.sport,a.col ca,b.col cb,corr(a.x,b.x) r,count(*) n
 from event_market a
 join event_market b on a.sport=b.sport and a.event_id=b.event_id and a.col<b.col
 join train_stats sa on sa.sport=a.sport and sa.col=a.col
 join train_stats sb on sb.sport=b.sport and sb.col=b.col
 where a.commence_time<'2026-12-26'
   -- Exclude same-market opposite sides; they can be mechanically paired.
   and (split_part(a.col,'|',1)<>split_part(b.col,'|',1)
        or split_part(a.col,'|',2)=split_part(b.col,'|',2))
 group by a.sport,a.col,b.col
 having count(*)>=30
),
shrunk as (
 select *,tanh(((n-3.0)/(n-3.0+40.0))*
               atanh(greatest(-.85,least(.85,r)))) rho
 from train_pairs
),
holdout as (
 select a.sport,a.col ca,b.col cb,a.event_id,
        (a.x-sa.mu)/sa.sd x,(b.x-sb.mu)/sb.sd y
 from event_market a
 join event_market b on a.sport=b.sport and a.event_id=b.event_id and a.col<b.col
 join train_stats sa on sa.sport=a.sport and sa.col=a.col
 join train_stats sb on sb.sport=b.sport and sb.col=b.col
 where a.commence_time>='2026-12-26'
   and (split_part(a.col,'|',1)<>split_part(b.col,'|',1)
        or split_part(a.col,'|',2)=split_part(b.col,'|',2))
),
scores as (
 select h.*,s.rho,
        .5*(x*x+y*y) independent_nll,
        .5*ln(1-s.rho*s.rho)
          +(x*x-2*s.rho*x*y+y*y)/(2*(1-s.rho*s.rho)) dependence_nll
 from holdout h join shrunk s using(sport,ca,cb)
 where abs(s.rho)<.999
)
select sport,count(*) event_pairs,
       count(distinct ca||' <> '||cb) market_pairs,
       round(avg(independent_nll-dependence_nll)::numeric,4) mean_gaussian_nll_gain,
       round((count(*) filter(where independent_nll>dependence_nll)::numeric
              /count(*))::numeric,3) share_event_pairs_improved,
       round(avg(abs(rho))::numeric,3) mean_abs_rho
from scores group by sport order by sport;
