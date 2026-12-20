"""Scores scripts/vacancy_backtest.py records: python scripts/vacancy_eval.py RECS.pkl"""
import pandas as pd, numpy as np
df=pd.read_pickle(__import__('sys').argv[1])
train=df[df.season.isin([2024,2025])]; test=df[df.season.isin([2026,2027])]
grid=np.round(np.arange(0,1.01,0.05),2)
def vac(s,a): return s.base*(1+a*s.lost_share/(1-s.lost_share).clip(lower=0.3))
alphas={}
for mk in sorted(df.mk.unique()):
    tr=train[train.mk==mk]
    alphas[mk]=min(grid,key=lambda a: float(np.mean((tr.actual-vac(tr,a))**2)))
print("alphas (fit 2024-25):", alphas)
def paired(s, predA, predB, n_boot=400, seed=1):
    """mean sq-error improvement of B over A, with a game-blocked bootstrap 95% CI"""
    d=(s.actual-predA)**2-(s.actual-predB)**2
    g=s.gid.values; u=np.unique(g); idx={k:i for i,k in enumerate(u)}
    gi=np.array([idx[x] for x in g]); sums=np.bincount(gi,weights=d.values); cnt=np.bincount(gi)
    rng=np.random.default_rng(seed); bs=[]
    for _ in range(n_boot):
        pick=rng.integers(0,len(u),len(u)); bs.append(sums[pick].sum()/cnt[pick].sum())
    return d.mean(), np.percentile(bs,2.5), np.percentile(bs,97.5)
for yr in (2026,2027):
    te=test[test.season==yr]
    print(f"\n== {yr} (held out) n={len(te)} ==   improvement in mean squared error vs no adjustment (95% CI)")
    for mk in sorted(df.mk.unique()):
        s=te[te.mk==mk]; a=alphas[mk]
        for name,pred in [("flat (old)",s.base*s.flat),("pair 0.15 (shipped tonight)",s.base*s['t0.15']),
                          ("pair 0.05",s.base*s['t0.05']),(f"vacancy a={a}",vac(s,a)),
                          ("vacancy+pair0.05",vac(s,a)*s['t0.05'])]:
            m,lo,hi=paired(s,s.base,pred)
            print(f"  {mk:12s} {name:28s} {m:+.4f}  [{lo:+.4f}, {hi:+.4f}]")
