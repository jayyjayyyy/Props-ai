-- Refit core.SIGMA_K (how a stat swings game to game, as k in sd = k * sqrt(line))
-- from the warehouse's player game logs. Run in the Supabase SQL editor; the
-- average of each player's sd / sqrt(mean) is the k for that market.
with nba as (
  select player_key, nullif(stats->>'points','--')::float pts, nullif(stats->>'rebounds','--')::float reb,
         nullif(stats->>'assists','--')::float ast,
         nullif(split_part(stats->>'threePointFieldGoalsMade-threePointFieldGoalsAttempted','-',1),'')::float tpm,
         nullif(stats->>'steals','--')::float stl, nullif(stats->>'blocks','--')::float blk,
         nullif(stats->>'turnovers','--')::float tov, nullif(stats->>'minutes','--')::float mins
  from props_player_game_logs
  where league = 'NBA' and stats->>'points' ~ '^[0-9]+$' and stats->>'minutes' ~ '^[0-9]+$'
), p as (
  select player_key, count(*) n,
         avg(pts) mp, stddev_samp(pts) sp, avg(reb) mr, stddev_samp(reb) sr, avg(ast) ma, stddev_samp(ast) sa,
         avg(tpm) m3, stddev_samp(tpm) s3, avg(stl) ms, stddev_samp(stl) ss, avg(blk) mb, stddev_samp(blk) sb,
         avg(tov) mt, stddev_samp(tov) st, avg(pts+reb+ast) mpra, stddev_samp(pts+reb+ast) spra
  from nba where mins >= 15 group by player_key having count(*) >= 8
)
select count(*) players,
       round(avg(sp / sqrt(greatest(mp, 0.5)))::numeric, 3) k_points,
       round(avg(sr / sqrt(greatest(mr, 0.5)))::numeric, 3) k_rebounds,
       round(avg(sa / sqrt(greatest(ma, 0.5)))::numeric, 3) k_assists,
       round(avg(s3 / sqrt(greatest(m3, 0.5)))::numeric, 3) k_threes,
       round(avg(ss / sqrt(greatest(ms, 0.5)))::numeric, 3) k_steals,
       round(avg(sb / sqrt(greatest(mb, 0.5)))::numeric, 3) k_blocks,
       round(avg(st / sqrt(greatest(mt, 0.5)))::numeric, 3) k_turnovers,
       round(avg(spra / sqrt(greatest(mpra, 0.5)))::numeric, 3) k_pra
from p;
-- NHL: shotsTotal / goals / assists / saves / blockedShots; NFL: passingYards / rushingYards /
-- receivingYards / receptions, same shape (skaters with 1.5+ shots a game, goalies 15+ saves,
-- NFL players 4+ games above 100 pass / 25 rush / 25 receiving yards / 2.5 receptions).
