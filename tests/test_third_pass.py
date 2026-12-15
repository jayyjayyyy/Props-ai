import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import logutil, signals, auto_backfill as ab

class E(Exception):
    def __init__(self, status, code=None, msg=None, table=None):
        super().__init__(msg or "err"); self.status_code=status; self.db_code=code
        self.db_message=msg; self.db_table=table

# code-first classification: 400 constraint is not missing column
m = logutil.classify_db_error(E(400,"23514","check constraint violated", "props_tickets"))
assert "constraint" in m and "missing a column" not in m, m
# 401 + permission text = bad key
assert "rejected the key" in logutil.classify_db_error(E(401,None,"permission denied"))
# 403 with secret key: don't tell user to swap key
m = logutil.classify_db_error(E(403,"42501","permission denied","props_watchlist"), key_kind="secret")
assert "swapping keys won't fix" in m, m
m = logutil.classify_db_error(E(403,"42501","permission denied","props_watchlist"), key_kind="publishable")
assert "service_role" in m, m
# no default watchlist label
m = logutil.classify_db_error(Exception("boom"))
assert "watchlist" not in m, m
# banner aggregate by table across call sites + clear on success
logutil.FAILURES.clear()
for where in ("core.my_tickets","read props_tickets","core.grade_tickets"):
    logutil.log_fail(where, E(403,"42501","denied","props_tickets"))
assert len(logutil.recent(3600)) == 1 and logutil.FAILURES[0]["count"] == 3
logutil.note_success("props_tickets")
assert logutil.recent(3600) == []

# effective verdict digest agrees with cards
rows=[{"verdict":"PLAY","profile_checks":[{"status":"fail","blocks":True}]},
      {"verdict":"PLAY","profile_checks":[{"status":"pass","blocks":True}]},
      {"verdict":"HIGH","gates":{"a":("pass","")}}]
d=signals.digest_counts(rows)
assert d["play"]==1 and d["high"]==1, d

# rolling refresh: same-day retry must not shrink catch-up window
store={ab.REFRESH_KEY: json.dumps({"through":{"NBA":"2026-12-05"}})}
calls=[]
def refresh(league,end,days=2):
    calls.append((league,end.isoformat(),days))
    return {league:{"games":1,"failures":0}}
ab._rolling_refresh(store.get, store.__setitem__, refresh, ab.date(2026,12,15),
                    480, 0.0, lambda: 0.0, lambda *a: None)
nba=[c for c in calls if c[0]=="NBA"][0]
assert nba[1]=="2026-12-15" and nba[2]>=11, calls
# corrupt marker done type does not wedge
assert ab.parse_marker({"anchor":"2026-12-14","done":5})["done"]==[]
print("third pass ok")
