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

# ---------- live scores: parse / match / format (display only) ----------
def _ev(home,ha,hs,away,aa,as_,state,typ,short,period=3,clock="4:12",
        date="2026-12-16T00:30Z",completed=False,flip=False):
    comps=[{"homeAway":"home","score":str(hs),"team":{"displayName":home,"abbreviation":ha}},
           {"homeAway":"away","score":str(as_),"team":{"displayName":away,"abbreviation":aa}}]
    if flip: comps=comps[::-1]  # orientation must come from homeAway, not order
    return {"id":date+home,"date":date,"competitions":[{"status":{
        "period":period,"displayClock":clock,
        "type":{"state":state,"name":typ,"shortDetail":short,"detail":short,
                "completed":completed}},"competitors":comps}]}

def _info(sport,*a,**k):
    return feeds.score_info(feeds.parse_score_event(_ev(*a,**k)),sport)

# NBA live / halftime / final / pregame (pregame -> None: tip time stays)
i=_info("NBA","Boston Celtics","BOS",78,"Miami Heat","MIA",74,"in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter",flip=True)
assert i["text"]=="🔴 LIVE Q3 · 4:12 — MIA 74 @ BOS 78",i
assert _info("NBA","Boston Celtics","BOS",55,"Miami Heat","MIA",50,"in","STATUS_HALFTIME","Halftime",2,"0:00")["period"]=="Halftime"
assert _info("NBA","Boston Celtics","BOS",110,"Miami Heat","MIA",104,"post","STATUS_FINAL","Final",4,"0:00",completed=True)["text"]=="FINAL — MIA 104 @ BOS 110"
assert _info("NBA","Boston Celtics","BOS",0,"Miami Heat","MIA",0,"pre","STATUS_SCHEDULED","7:30 PM",0,"") is None
assert _info("NBA","Boston Celtics","BOS",0,"Miami Heat","MIA",0,"pre","STATUS_POSTPONED","Postponed",0,"")["text"]=="⏸ Postponed"
# NHL periods / intermission / OT+SO finals
assert _info("NHL","Boston Bruins","BOS",2,"Florida Panthers","FLA",1,"in","STATUS_IN_PROGRESS","12:34 - 2nd Period",2,"12:34")["period"]=="P2 · 12:34"
assert _info("NHL","Boston Bruins","BOS",2,"Florida Panthers","FLA",2,"in","STATUS_IN_PROGRESS","End of 2nd Period",2,"0:00")["period"]=="End of P2"
assert _info("NHL","Boston Bruins","BOS",3,"Florida Panthers","FLA",2,"post","STATUS_FINAL","Final/SO",5,"0:00",completed=True)["text"].startswith("FINAL/SO")
assert _info("NHL","Boston Bruins","BOS",3,"Florida Panthers","FLA",2,"in","STATUS_IN_PROGRESS","3:21 - OT",4,"3:21")["period"]=="OT · 3:21"
# NFL / NCAAF quarters+OT, NCAAB halves, MLB innings
assert _info("NFL","Kansas City Chiefs","KC",21,"Buffalo Bills","BUF",17,"in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter")["period"]=="Q3 · 4:12"
assert _info("NCAAF","Georgia Bulldogs","UGA",14,"Alabama Crimson Tide","ALA",10,"in","STATUS_IN_PROGRESS","1:02 - OT",5,"1:02")["period"]=="OT · 1:02"
assert _info("NCAAB","Duke Blue Devils","DUKE",40,"North Carolina Tar Heels","UNC",38,"in","STATUS_IN_PROGRESS","4:12 - 2nd Half",2)["period"]=="2nd Half · 4:12"
assert _info("MLB","New York Yankees","NYY",3,"Boston Red Sox","BOS",2,"in","STATUS_IN_PROGRESS","Top 5th",5,"")["period"]=="Top 5th"
assert _info("MLB","New York Yankees","NYY",3,"Boston Red Sox","BOS",2,"in","STATUS_IN_PROGRESS","Bot 7th",7,"")["period"]=="Bottom 7th"
# malformed / scoreless live -> None (card renders as today)
assert feeds.parse_score_event({}) is None and feeds.parse_score_event(None) is None
assert _info("NBA","Boston Celtics","BOS","","Miami Heat","MIA",74,"in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter") is None

# matching: alias spellings, same-nickname schools, doubleheader by start
_start=datetime(2026,12,16,0,30,tzinfo=timezone.utc)
_lac=[feeds.parse_score_event(_ev("LA Clippers","LAC",60,"Los Angeles Lakers","LAL",58,
      "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter"))]
assert feeds.match_score_event(_lac,"Los Angeles Clippers","Los Angeles Lakers",_start) is _lac[0]
_bull=[feeds.parse_score_event(_ev("Mississippi State Bulldogs","MSST",20,"Alabama Crimson Tide","ALA",17,
       "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter")),
       feeds.parse_score_event(_ev("Georgia Bulldogs","UGA",14,"Alabama Crimson Tide","ALA",10,
       "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter"))]
assert feeds.match_score_event(_bull,"Georgia Bulldogs","Alabama Crimson Tide",_start)["home"]["abbr"]=="UGA"
_g1=feeds.parse_score_event(_ev("New York Yankees","NYY",5,"Boston Red Sox","BOS",3,
     "post","STATUS_FINAL","Final",9,"",date="2026-12-15T18:05Z",completed=True))
_g2=feeds.parse_score_event(_ev("New York Yankees","NYY",1,"Boston Red Sox","BOS",0,
     "in","STATUS_IN_PROGRESS","Top 3rd",3,"",date="2026-12-15T23:05Z"))
assert feeds.match_score_event([_g1,_g2],"New York Yankees","Boston Red Sox",
       datetime(2026,12,15,23,5,tzinfo=timezone.utc)) is _g2
assert feeds.match_score_event([_g1,_g2],"New York Yankees","Boston Red Sox",
       datetime(2026,12,15,18,5,tzinfo=timezone.utc)) is _g1
# unmatched / far-away same teams -> None
assert feeds.match_score_event(_lac,"Boston Celtics","Miami Heat",_start) is None
assert feeds.match_score_event([_g1],"New York Yankees","Boston Red Sox",
       datetime(2026,12,17,18,5,tzinfo=timezone.utc)) is None

# core.live_scores: one fetch per slate, pregame fetches nothing, ESPN
# down -> {} with no banner failure recorded
import core, logutil
_calls=[]
class _Resp:
    def raise_for_status(self): pass
    def json(self): return {"events":[_ev("Boston Celtics","BOS",78,"Miami Heat","MIA",74,
        "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter"),
        _ev("New York Knicks","NYK",60,"Chicago Bulls","CHI",55,
        "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter")]}
def _fake_get(url,params=None,timeout=None):
    _calls.append((url,params,timeout)); return _Resp()
_real_get=core.requests.get; core.requests.get=_fake_get
try:
    core._espn_scoreboard.clear()
    _now=datetime(2026,12,16,1,0,tzinfo=timezone.utc)
    _out=core.live_scores("NBA",[("g1","Boston Celtics","Miami Heat","2026-12-16T00:30:00Z"),
                                 ("g2","New York Knicks","Chicago Bulls","2026-12-16T00:30:00Z"),
                                 ("g3","Denver Nuggets","Phoenix Suns","2026-12-16T03:00:00Z")],now=_now)
    assert _out["g1"]["text"]=="🔴 LIVE Q3 · 4:12 — MIA 74 @ BOS 78",_out
    assert _out["g2"]["away_score"]==55 and "g3" not in _out
    assert len(_calls)==1 and _calls[0][2]==4 and "espn.com" in _calls[0][0],_calls
    # all pregame: no fetch at all
    _calls.clear(); core._espn_scoreboard.clear()
    assert core.live_scores("NBA",[("g9","Boston Celtics","Miami Heat",
        "2026-12-16T03:00:00Z")],now=_now)=={} and _calls==[]
    # ESPN down: {} and nothing in the banner failure list
    def _down(url,params=None,timeout=None): raise RuntimeError("espn down")
    core.requests.get=_down; core._espn_scoreboard.clear(); logutil.FAILURES.clear()
    assert core.live_scores("NBA",[("g1","Boston Celtics","Miami Heat",
        "2026-12-16T00:30:00Z")],now=_now)=={}
    assert logutil.recent(3600,include_optional=True)==[]
finally:
    core.requests.get=_real_get; core._espn_scoreboard.clear()
print("live scores ok")

# ---------- live-score seams: orientation / wrong game / postponed / period ----------
# ESPN home/away reversed vs the odds feed: scores orient to the odds feed.
_e=feeds.parse_score_event(_ev("Boston Celtics","BOS",78,"Miami Heat","MIA",74,
    "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter"))
_i=feeds.score_info(_e,"NBA",home="Miami Heat",away="Boston Celtics")
assert (_i["away_abbr"],_i["away_score"],_i["home_abbr"],_i["home_score"])==("BOS",78,"MIA",74),_i
_i=feeds.score_info(_e,"NBA",home="Boston Celtics",away="Miami Heat")
assert (_i["away_abbr"],_i["away_score"],_i["home_abbr"],_i["home_score"])==("MIA",74,"BOS",78),_i
# Nickname-only match with full names known both sides + mismatch: no game.
_bull_only=[feeds.parse_score_event(_ev("Mississippi State Bulldogs","MSST",20,
    "Alabama Crimson Tide","ALA",17,"in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter"))]
assert feeds.match_score_event(_bull_only,"Georgia Bulldogs","Alabama Crimson Tide",_start) is None
# Postponed vs live at the same start: the played game wins.
_both=[feeds.parse_score_event(_ev("Boston Celtics","BOS",0,"Miami Heat","MIA",0,
        "pre","STATUS_POSTPONED","Postponed",0,"")),
       feeds.parse_score_event(_ev("Boston Celtics","BOS",78,"Miami Heat","MIA",74,
        "in","STATUS_IN_PROGRESS","4:12 - 3rd Quarter"))]
assert feeds.match_score_event(_both,"Boston Celtics","Miami Heat",_start)["type"]=="STATUS_IN_PROGRESS"
# Period coerced to int-or-None whatever ESPN sends.
for _per,_want in [("3",3),(3.0,3),("Q3",None),(None,None),(True,None)]:
    _p=feeds.parse_score_event(_ev("Boston Celtics","BOS",1,"Miami Heat","MIA",2,
        "in","STATUS_IN_PROGRESS","x",_per,""))
    assert _p["period"]==_want,(_per,_p)
# core.live_scores: one bad game does not kill the slate.
_real_match=feeds.match_score_event
def _flaky(entries,home,away,start):
    if home=="New York Knicks": raise RuntimeError("bad event")
    return _real_match(entries,home,away,start)
core.requests.get=_fake_get; feeds.match_score_event=_flaky
try:
    core._espn_scoreboard.clear(); _calls.clear()
    _out=core.live_scores("NBA",[("g1","Boston Celtics","Miami Heat","2026-12-16T00:30:00Z"),
                                 ("g2","New York Knicks","Chicago Bulls","2026-12-16T00:30:00Z")],now=_now)
    assert "g1" in _out and "g2" not in _out,_out
finally:
    feeds.match_score_event=_real_match; core.requests.get=_real_get; core._espn_scoreboard.clear()
print("live score seams ok")
