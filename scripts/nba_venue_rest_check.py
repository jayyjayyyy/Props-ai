"""NBA: home/away, back-to-backs, rest and a player's own home/away split against his next game
(Dec 19 2026; SIM_REVIEW.md). Reads /tmp/sdv/player_box_{2024..2027}.csv. python -I scripts/nba_venue_rest_check.py"""
import sys, collections
import numpy as np, pandas as pd
d = pd.concat([pd.read_csv(f"/tmp/sdv/player_box_{y}.csv", low_memory=False, usecols=["game_id","season","season_type","game_date","athlete_id","team_id","minutes","points","rebounds","assists","three_point_field_goals_made","home_away"]) for y in (2024,2025,2026,2027)])
d = d[d.season_type==2].dropna(subset=["athlete_id"]); d["minutes"]=pd.to_numeric(d["minutes"],errors="coerce").fillna(0)
d = d[d.minutes>0].sort_values(["game_date","game_id"]); d["game_date"]=pd.to_datetime(d["game_date"])
ST=["points","rebounds","assists","three_point_field_goals_made"]
hist=collections.defaultdict(list); last_game={}; rows=[]
for gid,g in d.groupby("game_id",sort=False):
    date=g.game_date.iloc[0]; season=int(g.season.iloc[0])
    for tid,tg in g.groupby("team_id"):
        b2b = tid in last_game and (date-last_game[tid]).days==1
        rest3 = tid in last_game and (date-last_game[tid]).days>=3
        for r in tg.itertuples(index=False):
            h=hist[r.athlete_id]
            if len(h)>=30 and np.mean([x["minutes"] for x in h[-20:]])>=18:
                home=r.home_away=="home"
                for c in ST:
                    base=float(np.mean([x[c] for x in h[-20:]]))
                    if base<=0.5: continue
                    same=[x[c] for x in h[-60:] if x["home"]==home]; allv=[x[c] for x in h[-60:]]
                    split=(np.mean(same)/np.mean(allv)-1) if len(same)>=8 and np.mean(allv)>0 else 0.0
                    rows.append((season,gid,c,float(getattr(r,c)),base,home,b2b,rest3,split,r.minutes,float(np.mean([x["minutes"] for x in h[-20:]]))))
        last_game[tid]=date
    for r in g.itertuples(index=False):
        hist[r.athlete_id].append({**{c:float(getattr(r,c)) for c in ST},"minutes":r.minutes,"home":r.home_away=="home"})
df=pd.DataFrame(rows,columns=["season","gid","mk","actual","base","home","b2b","rest3","split","min","bmin"])
for nm,s in (("2023-25",df[df.season<=2025]),("2025-27",df[df.season>=2026])):
    print(nm)
    for mk,g in s.groupby("mk"):
        r=lambda x: x.actual.sum()/x.base.sum()
        X=np.column_stack([g.base.values, g.base.values*(g.home.values*2-1), g.base.values*g.split.values])
        b=np.linalg.lstsq(X,(g.actual-g.base).values,rcond=None)[0]
        print(f"  {mk[:10]:10s} home/away {r(g[g.home])/r(g[~g.home])-1:+.1%} | back-to-back vs not {r(g[g.b2b])/r(g[~g.b2b])-1:+.1%} (minutes {g[g.b2b]['min'].sum()/g[g.b2b].bmin.sum()/(g[~g.b2b]['min'].sum()/g[~g.b2b].bmin.sum())-1:+.1%}) | 3+ days rest {r(g[g.rest3])/r(g[~g.rest3])-1:+.1%} | own home/away split carries b={b[2]:+.2f} (league home term {b[1]:+.3f})")
