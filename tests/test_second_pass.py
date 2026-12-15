import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import feeds, sim_dist, backtest
from datetime import datetime, timezone
# retractable roofs get weather, fixed don't
assert feeds.NFL_STADIUMS["DAL"][2]=="retractable"
assert feeds.NFL_STADIUMS["DET"][2]=="fixed"
assert feeds.NFL_STADIUMS["BUF"][2]=="open"
# null temp -> None (consumers do arithmetic)
h={"time":["2026-12-15T18:00"],"wind_speed_10m":[10],"temperature_2m":[None],
   "precipitation_probability":[0],"wind_gusts_10m":[12],"precipitation":[0]}
assert feeds.weather_pick(h, datetime(2026,12,15,18,tzinfo=timezone.utc)) is None
# NaN phi rejected, one-player league rejected
sim_dist.clear_league_phi(); sim_dist.set_league_phi("NBA","Points",float("nan"))
assert sim_dist.league_phi("NBA","Points") is None
assert sim_dist.league_phi_from_logs([{"player":"a","value":v} for v in range(10)]) is None
rows=[{"player":f"p{i}","value":float((i+j)%7)} for i in range(25) for j in range(8)]
assert sim_dist.league_phi_from_logs(rows)["players"]==25
# folds never split an event
rows=[{"event_id":f"e{i//10}","commence_time":f"2026-01-{(i//10)+1:02d}"} for i in range(100)]
for lo,hi in backtest._fold_bounds(rows,4):
    assert lo==0 or rows[lo]["event_id"]!=rows[lo-1]["event_id"]
    assert hi==100 or rows[hi]["event_id"]!=rows[hi-1]["event_id"]
# paired vs baseline: candidate only on easy subset must not fake improvement
rows=[]
for i in range(80):
    rows.append({"event_id":f"e{i}","commence_time":f"2026-02-{(i%28)+1:02d}T{i:02d}",
      "result":"win" if i%2 else "loss","prob":0.5,"model_prob":0.5,"market_prob":0.5,
      "sim_prob":0.9 if i>=60 and i%2 else (0.1 if i>=60 else None),
      "book_probs":{},"pick_key":str(i)})
rep=backtest.run(rows)
print(rep["pooled"].get("sim"))
print("second pass ok")
