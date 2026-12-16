"""Free auto-pull data feeds: confirmed lineups/goalies, rest/travel, stadium weather.

Pure parsing/helpers (no network here; core.py fetches). Sources: ESPN public
scoreboard/summary (probables carry a Confirmed/Probable status ESPN sends but
core previously dropped) and Open-Meteo (free, no key).
"""
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from names import player_key

LOCAL_TZ = ZoneInfo("America/New_York")

# NFL stadiums: (lat, lon, roof) roof=fixed|retractable|open. Retractable gets weather
# unless ESPN confirms indoor; fixed domes never do.
RETRACTABLE={"ARI","ATL","DAL","HOU","IND"}
NFL_STADIUMS = {
 "ARI":(33.5276,-112.2626,"retractable"),"ATL":(33.7554,-84.4008,"retractable"),"BAL":(39.2780,-76.6227,"open"),
 "BUF":(42.7738,-78.7870,"open"),"CAR":(35.2258,-80.8528,"open"),"CHI":(41.8623,-87.6167,"open"),
 "CIN":(39.0954,-84.5160,"open"),"CLE":(41.5061,-81.6995,"open"),"DAL":(32.7473,-97.0945,"retractable"),
 "DEN":(39.7439,-105.0201,"open"),"DET":(42.3400,-83.0456,"fixed"),"GB":(44.5013,-88.0622,"open"),
 "HOU":(29.6847,-95.4107,"retractable"),"IND":(39.7601,-86.1639,"retractable"),"JAX":(30.3239,-81.6373,"open"),
 "KC":(39.0489,-94.4839,"open"),"LV":(36.0909,-115.1833,"fixed"),"LAC":(33.9535,-118.3392,"fixed"),
 "LAR":(33.9535,-118.3392,"fixed"),"MIA":(25.9580,-80.2389,"open"),"MIN":(44.9736,-93.2575,"fixed"),
 "NE":(42.0909,-71.2643,"open"),"NO":(29.9511,-90.0812,"fixed"),"NYG":(40.8135,-74.0745,"open"),
 "NYJ":(40.8135,-74.0745,"open"),"PHI":(39.9008,-75.1675,"open"),"PIT":(40.4468,-80.0158,"open"),
 "SF":(37.4030,-121.9700,"open"),"SEA":(47.5952,-122.3316,"open"),"TB":(27.9759,-82.5033,"open"),
 "TEN":(36.1665,-86.7713,"open"),"WSH":(38.9076,-76.8645,"open"),
}
# Arena city coords (NBA/NHL) for travel distance; keyed by ESPN venue city.
CITY_COORDS = {
 "Anaheim":(33.84,-117.91),"Atlanta":(33.75,-84.39),"Boston":(42.36,-71.06),"Brooklyn":(40.68,-73.97),"Buffalo":(42.89,-78.88),
 "Calgary":(51.04,-114.07),"Charlotte":(35.23,-80.84),"Chicago":(41.88,-87.63),"Cleveland":(41.50,-81.69),
 "Columbus":(39.97,-83.01),"Dallas":(32.79,-96.81),"Denver":(39.75,-104.99),"Detroit":(42.34,-83.05),
 "Edmonton":(53.55,-113.47),"Elmont":(40.71,-73.72),"Glendale":(33.53,-112.26),"Indianapolis":(39.76,-86.16),
 "Inglewood":(33.95,-118.34),"Kansas City":(39.10,-94.58),"Las Vegas":(36.10,-115.18),"Los Angeles":(34.04,-118.27),
 "Memphis":(35.14,-90.05),"Miami":(25.78,-80.19),"Milwaukee":(43.05,-87.92),"Minneapolis":(44.98,-93.27),
 "Montreal":(45.50,-73.57),"Nashville":(36.16,-86.78),"New Orleans":(29.95,-90.08),"New York":(40.75,-73.99),
 "Newark":(40.73,-74.17),"Oklahoma City":(35.46,-97.52),"Orlando":(28.54,-81.38),"Ottawa":(45.30,-75.93),
 "Philadelphia":(39.90,-75.17),"Phoenix":(33.45,-112.07),"Pittsburgh":(40.44,-79.99),"Portland":(45.53,-122.67),
 "Raleigh":(35.80,-78.72),"Sacramento":(38.58,-121.50),"Salt Lake City":(40.77,-111.90),"San Antonio":(29.43,-98.44),
 "San Francisco":(37.77,-122.39),"San Jose":(37.33,-121.90),"Seattle":(47.62,-122.35),"St. Louis":(38.63,-90.20),
 "St. Paul":(44.94,-93.10),"Sunrise":(26.16,-80.33),"Tampa":(27.94,-82.45),"Toronto":(43.64,-79.38),
 "Vancouver":(49.28,-123.11),"Washington":(38.90,-77.02),"Winnipeg":(49.89,-97.14),
}

def haversine_mi(a,b):
    if not a or not b: return None
    r=3959.0; p1,p2=math.radians(a[0]),math.radians(b[0])
    dp=math.radians(b[0]-a[0]); dl=math.radians(b[1]-a[1])
    h=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return round(2*r*math.asin(math.sqrt(h)))

def parse_probables(comp):
    """{team displayName: {name,id,status}} from scoreboard competitors.
    status: 'confirmed' | 'probable' | '' (ESPN status.type)."""
    out={}
    for c in (comp or {}).get("competitors",[]):
        nm=(c.get("team") or {}).get("displayName","")
        for p in (c.get("probables") or [])[:1]:  # first probable = starter; keep name/status paired
            ath=p.get("athlete") or {}
            st=((p.get("status") or {}).get("type") or "").lower()
            out[nm]={"name":ath.get("displayName",""),"id":str(ath.get("id","")),
                     "status":st if st in ("confirmed","probable") else (st or "probable")}
    return out

def parse_lineup_summary(summary):
    """Starters/inactives from ESPN summary boxscore when posted (usually near tip).
    Returns {player_key: {starter, active, did_not_play}}; empty pre-lineup."""
    out={}
    for team in ((summary or {}).get("boxscore") or {}).get("players",[]) or []:
        for grp in team.get("statistics",[]) or []:
            for a in grp.get("athletes",[]) or []:
                nm=((a.get("athlete") or {}).get("displayName") or "").strip()
                if not nm: continue
                if a.get("starter") is None and a.get("active") is None and not a.get("didNotPlay"):
                    continue
                out[player_key(nm)]={"starter":bool(a.get("starter")),
                                  "active":a.get("active"),"did_not_play":bool(a.get("didNotPlay"))}
    return out

def rest_travel(start, prev_games, city):
    """start: aware datetime; prev_games: [(datetime, city)] most recent first,
    excluding this game. Returns rest days, b2b, 3-in-4, travel miles/tz shift."""
    prev=[(d,c) for d,c in prev_games if d and d<start]
    prev.sort(key=lambda x:x[0],reverse=True)
    if not prev:
        return {"rest_days":None,"b2b":False,"three_in_four":False,"travel_mi":None,"tz_shift":None}
    # Rest is a sports-day concept: compare ET dates, not UTC dates, or a
    # matinee-after-late-game reads as a back-to-back (and vice versa).
    et=lambda d: d.astimezone(LOCAL_TZ).date() if d.tzinfo else d.date()
    gap=(et(start)-et(prev[0][0])).days
    recent=sum(1 for d,_ in prev if 0<(et(start)-et(d)).days<=3)
    a=CITY_COORDS.get(prev[0][1]); b=CITY_COORDS.get(city)
    tz=round((b[1]-a[1])/15) if a and b else None
    return {"rest_days":max(gap-1,0),"b2b":gap<=1,"three_in_four":recent>=2,
            "travel_mi":haversine_mi(a,b),"tz_shift":tz}

def weather_pick(hourly,target):
    """Kickoff-hour row from Open-Meteo hourly dict; target aware datetime."""
    times=hourly.get("time") or []
    if not times: return None
    parsed=[datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in times]
    i=min(range(len(parsed)),key=lambda k:abs(parsed[k]-target))
    if abs((parsed[i]-target).total_seconds())>3*3600: return None  # forecast doesn't reach kickoff
    def v(k):
        s=hourly.get(k) or []
        return s[i] if i<len(s) else None
    if v("wind_speed_10m") is None or v("temperature_2m") is None: return None
    temp=v("temperature_2m")
    return {"temp_f":round(temp),
            "rain_pct":v("precipitation_probability"),
            "wind_mph":round(v("wind_speed_10m")),"gust_mph":round(v("wind_gusts_10m") or 0),
            "precip_in":v("precipitation")}
