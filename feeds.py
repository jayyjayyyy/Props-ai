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

# ---------- live scores (display only; never feeds pricing) ----------
# Pure parse/match/format for ESPN scoreboard events. core.py fetches with a
# short timeout and a ~45s cache; anything unmatched or malformed returns
# None/"" here so cards render exactly as they did without a score.

import re as _re

def _team_key(name):
    """Nickname key, mirroring core.tkey ('LA Clippers' == 'Los Angeles Clippers')."""
    w = str(name or "").lower().replace(".", "").split()
    if not w:
        return ""
    return " ".join(w[-2:]) if w[-1] == "sox" else w[-1]

def _team_full(name):
    """Full-name key, mirroring core.team_full (keeps same-nickname schools apart)."""
    n = " ".join(str(name or "").lower().replace(".", "").replace("&", "and")
                 .replace("'", "").split())
    return ("la " + n[12:]) if n.startswith("los angeles ") else n

def _score_int(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if math.isfinite(f) and f >= 0 else None

def parse_score_event(event):
    """One ESPN scoreboard event -> flat score dict, or None if unusable.
    Orientation comes from ESPN's homeAway, never competitor order."""
    try:
        comp = (event.get("competitions") or [{}])[0]
        status = comp.get("status") or event.get("status") or {}
        stype = status.get("type") or {}
        sides = {}
        for c in comp.get("competitors", []) or []:
            team = c.get("team") or {}
            side = c.get("homeAway")
            if side not in ("home", "away") or not team.get("displayName"):
                continue
            sides[side] = {"name": team["displayName"],
                           "abbr": (team.get("abbreviation") or "").strip(),
                           "score": _score_int(c.get("score"))}
        if set(sides) != {"home", "away"}:
            return None
        start = None
        try:
            start = datetime.fromisoformat(str(event.get("date")).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            pass
        per = status.get("period")
        try:
            per = int(float(per)) if not isinstance(per, bool) else None
        except (TypeError, ValueError):
            per = None
        return {"id": str(event.get("id") or ""), "start": start,
                "state": (stype.get("state") or "").lower(),
                "type": (stype.get("name") or "").upper(),
                "completed": bool(stype.get("completed")),
                "period": per,
                "clock": (status.get("displayClock") or "").strip(),
                "short": (stype.get("shortDetail") or "").strip(),
                "detail": (stype.get("detail") or "").strip(),
                "home": sides["home"], "away": sides["away"]}
    except Exception:
        return None

def _is_full_name(name):
    return len(str(name or "").split()) >= 2


def _same_team(a, b):
    return _team_full(a) == _team_full(b) or _team_key(a) == _team_key(b)


def match_score_event(entries, home, away, start):
    """The parsed ESPN entry for an odds-feed game: nickname match, full-name
    ties settled first, doubleheaders by nearest start (mirrors
    core.espn_match). A 'match' >6h from the listed start is a different
    game (postponed/rescheduled), not this one."""
    keys = {_team_key(home), _team_key(away)}
    want = {_team_full(home), _team_full(away)}
    hits = []
    for e in entries or []:
        if not e:
            continue
        names = [e["home"]["name"], e["away"]["name"]]
        if {_team_key(n) for n in names} == keys and len(keys) == 2:
            full_match = {_team_full(n) for n in names} == want
            # Nickname-only match with full names known on both sides and
            # disagreeing is a different school/team (Georgia vs
            # Mississippi State Bulldogs), not this game.
            if not full_match and all(_is_full_name(n) for n in names) \
                    and _is_full_name(home) and _is_full_name(away):
                continue
            hits.append((e, full_match))
    if not hits:
        return None
    full = [h for h in hits if h[1]]
    pool = full or hits
    def gap(h):
        s = h[0].get("start")
        if not s or not start:
            return float("inf")
        try:
            return abs((s - start).total_seconds())
        except Exception:
            return float("inf")
    # Same start, one postponed and one live/final (a rescheduled listing
    # next to the game actually being played): the played game wins.
    nearest = min(gap(h) for h in pool)
    near = [h for h in pool if gap(h) <= nearest + 300]
    def rank(h):
        typ = h[0].get("type") or ""
        dead = "POSTPONED" in typ or "CANCEL" in typ
        return (1 if dead else 0, gap(h))
    best = min(near, key=rank)
    # Unlike grading, a score must be THIS game: yesterday's final between
    # the same teams must never attach to tonight's card, so start-time
    # proximity is required whenever ESPN gave us a start to compare.
    if gap(best) <= 6 * 3600:
        return best[0]
    return best[0] if len(pool) == 1 and best[1] and gap(best) == float("inf") else None

_ORD = {"1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "6th": 6, "7th": 7}

def _period_label(entry, sport):
    """'Q3 · 4:12' / 'P2 · 12:34' / '2nd Half · 4:12' / 'Top 5th' /
    'Halftime' / 'OT · 1:02' from ESPN's own status fields."""
    short = entry.get("short") or ""
    typ = entry.get("type") or ""
    low = short.lower()
    if "halftime" in low or typ == "STATUS_HALFTIME":
        return "Halftime"
    if "intermission" in low or low.startswith("end of"):
        # 'End of 1st Period' / '1st Intermission' -> 'End of P1'
        m = _re.search(r"(1st|2nd|3rd)", low)
        return f"End of P{_ORD[m.group(1)]}" if m and sport == "NHL" else (short or "Intermission")
    if sport == "MLB":
        m = _re.match(r"(top|bot|bottom|mid|end)\s+(?:of\s+)?(\d+(?:st|nd|rd|th))", low)
        if m:
            half = {"top": "Top", "bot": "Bottom", "bottom": "Bottom",
                    "mid": "Mid", "end": "End"}[m.group(1)]
            return f"{half} {m.group(2)}"
        if entry.get("period"):
            return f"Inning {entry['period']}"
        return short
    # '4:12 - 3rd Quarter' / '12:34 - 2nd Period' / '4:12 - 2nd Half' / '1:02 - OT'
    m = _re.match(r"([\d:.]+)\s*-\s*(.+)$", short)
    clock, what = (m.group(1), m.group(2).strip()) if m else (entry.get("clock") or "", short)
    wl = what.lower()
    q = _re.match(r"(1st|2nd|3rd|4th)\s+quarter", wl)
    p = _re.match(r"(1st|2nd|3rd)\s+period", wl)
    h = _re.match(r"(1st|2nd)\s+half", wl)
    if q:
        label = f"Q{_ORD[q.group(1)]}"
    elif p:
        label = f"P{_ORD[p.group(1)]}"
    elif h:
        label = f"{h.group(1)} Half"
    elif wl in ("ot", "overtime") or wl.startswith("ot ") or "overtime" in wl:
        label = "OT"
    elif wl in ("so", "shootout") or "shootout" in wl:
        label = "SO"
    elif what and not _re.match(r"[\d:.]+$", what):
        label = what
    else:
        # Fall back to period + clock, mapped per sport.
        per = entry.get("period")
        if not per:
            return clock
        if sport == "NHL":
            label = f"P{per}" if per <= 3 else ("OT" if per == 4 else "SO")
        elif sport == "NCAAB":
            label = f"{'1st' if per == 1 else '2nd'} Half" if per <= 2 else "OT"
        else:
            label = f"Q{per}" if per <= 4 else "OT"
    return f"{label} · {clock}" if clock and clock not in ("0:00", "0.0") else label

def score_info(entry, sport, home=None, away=None):
    """Display dict for a matched entry, or None when there's nothing to
    show (pregame, or a live/final game whose scores didn't parse).
    Pregame keeps the existing tip-time display — no clutter. When the
    odds feed's home/away are given, scores are oriented to THEM: ESPN
    occasionally lists the venue side opposite the odds feed, and the
    card's away-home columns must never show reversed scores."""
    if not entry:
        return None
    typ = entry.get("type") or ""
    state = entry.get("state") or ""
    a, h = entry["away"], entry["home"]
    if home and away:
        straight = _same_team(h["name"], home) and _same_team(a["name"], away)
        crossed = _same_team(h["name"], away) and _same_team(a["name"], home)
        if crossed and not straight:
            a, h = h, a
    abbr = lambda s: s["abbr"] or _team_key(s["name"]).upper()[:4]
    if "POSTPONED" in typ or "CANCELED" in typ or "CANCELLED" in typ:
        word = "Postponed" if "POSTPONED" in typ else "Canceled"
        return {"state": "postponed", "period": word, "text": f"⏸ {word}",
                "away_abbr": abbr(a), "home_abbr": abbr(h),
                "away_score": None, "home_score": None}
    if state == "pre":
        return None
    if a["score"] is None or h["score"] is None:
        return None
    line = f"{abbr(a)} {a['score']} @ {abbr(h)} {h['score']}"
    if state == "post" or entry.get("completed"):
        extra = ""
        m = _re.search(r"final\s*/\s*(ot|so|\d+ot)", (entry.get("short") or "").lower())
        if m:
            extra = "/" + m.group(1).upper()
        return {"state": "final", "period": f"Final{extra}",
                "text": f"FINAL{extra} — {line}",
                "away_abbr": abbr(a), "home_abbr": abbr(h),
                "away_score": a["score"], "home_score": h["score"]}
    if state != "in":
        return None
    period = _period_label(entry, sport)
    delayed = "DELAY" in typ
    head = "⏸ Delayed" if delayed else "🔴 LIVE"
    text = f"{head} {period} — {line}" if period else f"{head} — {line}"
    return {"state": "live", "period": period, "text": text,
            "away_abbr": abbr(a), "home_abbr": abbr(h),
            "away_score": a["score"], "home_score": h["score"]}
