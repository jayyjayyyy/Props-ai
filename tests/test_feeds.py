import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(__file__),".."))
from datetime import datetime,timedelta,timezone
import feeds
comp={"competitors":[{"team":{"displayName":"Boston Bruins"},"probables":[{"athlete":{"id":1,"displayName":"Jeremy Swayman"},"status":{"type":"confirmed"}}]},
{"team":{"displayName":"Florida Panthers"},"probables":[{"athlete":{"id":2,"displayName":"Jacob Markstrom"},"status":{"type":"probable"}}]}]}
p=feeds.parse_probables(comp); assert p["Boston Bruins"]["status"]=="confirmed" and p["Florida Panthers"]["status"]=="probable"
s={"boxscore":{"players":[{"statistics":[{"athletes":[{"athlete":{"displayName":"A Player"},"starter":True,"active":True},{"athlete":{"displayName":"B Player"},"starter":False,"active":False}]}]}]}}
l=feeds.parse_lineup_summary(s)
from names import player_key
assert l[player_key("A Player")]["starter"] and l[player_key("B Player")]["active"] is False
assert feeds.parse_lineup_summary({})=={}
start=datetime(2026,12,15,0,0,tzinfo=timezone.utc)
r=feeds.rest_travel(start,[(start-timedelta(days=1),"Los Angeles"),(start-timedelta(days=3),"Phoenix")],"Boston")
assert r["b2b"] and r["three_in_four"] and r["travel_mi"]>2000 and r["rest_days"]==0
r2=feeds.rest_travel(start,[(start-timedelta(days=4),"Boston")],"Boston")
assert not r2["b2b"] and r2["rest_days"]==3 and r2["travel_mi"]==0
h={"time":["2026-12-15T00:00","2026-12-15T01:00"],"temperature_2m":[40,39],"precipitation":[0,0.1],
"precipitation_probability":[10,60],"wind_speed_10m":[18,22],"wind_gusts_10m":[28,34]}
w=feeds.weather_pick(h,datetime(2026,12,15,0,50,tzinfo=timezone.utc))
assert w["wind_mph"]==22 and w["gust_mph"]==34
assert len(feeds.NFL_STADIUMS)==32 and feeds.NFL_STADIUMS["MIN"][2]=="fixed" and feeds.NFL_STADIUMS["GB"][2]=="open" and feeds.NFL_STADIUMS["DAL"][2]=="retractable"
print("test_feeds ok")
