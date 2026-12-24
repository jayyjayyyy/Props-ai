"""Free auto-pull data feeds: confirmed lineups/goalies, rest/travel, stadium weather.

Pure parsing/helpers (no network here; core.py fetches). Sources: ESPN public
scoreboard/summary (probables carry a Confirmed/Probable status ESPN sends but
core previously dropped) and Open-Meteo (free, no key).
"""
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from names import player_key, team_name_key

LOCAL_TZ = ZoneInfo("America/New_York")

# ESPN's league injury report stops at 25 entries a team, newest first, and
# "Active" news items use up the places. NFL teams hit it every week, so
# players on injured reserve fall off the end (Dec 24 2026: Hurts, Montgomery).
INJ_CAP = 25
ROSTER_OUT_GROUPS = ("injuredReserveOrOut", "suspended")
ROSTER_NEWS_DAYS = 7


def injuries_cut_short(team):
    """True when a team's entry in the league report is at ESPN's limit."""
    rows = team.get("injuries") if isinstance(team, dict) else None
    return isinstance(rows, list) and len(rows) >= INJ_CAP


def roster_injuries(roster, now=None):
    """Who ESPN's team roster has as unavailable, shaped like the league report.

    A player in the injured/suspended group counts whatever the date. Anyone else
    counts only with a designation from the last week: old ones stay on players who
    are back, and on the practice squad. None when the reply isn't a roster.
    """
    groups = roster.get("athletes") if isinstance(roster, dict) else None
    if not isinstance(groups, list) or not groups:
        return None
    now = now or datetime.now(timezone.utc)
    out = []
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        where = grp.get("position")
        for a in grp.get("items") or []:
            if not isinstance(a, dict) or not a.get("displayName") or where == "practiceSquad":
                continue
            notes = [i for i in a.get("injuries") or [] if isinstance(i, dict) and i.get("status")]
            note = max(notes, key=lambda i: str(i.get("date") or ""), default={})
            status = str(note.get("status") or "")
            if where in ROSTER_OUT_GROUPS:
                if where == "suspended":
                    status = "Suspension"
                elif status.lower() in ("", "active", "questionable", "probable"):
                    status = "Out"
            else:
                try:
                    when = datetime.fromisoformat(str(note.get("date")).replace("Z", "+00:00"))
                    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
                if not status or status.lower() == "active" or now - when > timedelta(days=ROSTER_NEWS_DAYS):
                    continue
            out.append({"athlete": {"displayName": a["displayName"]}, "status": status, "shortComment": ""})
    return out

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

def _coord(a):
    try:
        lat, lon = float(a[0]), float(a[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon

def haversine_mi(a,b):
    a, b = _coord(a), _coord(b)
    if not a or not b: return None
    r=3959.0; p1,p2=math.radians(a[0]),math.radians(b[0])
    dp=math.radians(b[0]-a[0]); dl=math.radians(b[1]-a[1])
    h=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return round(2*r*math.asin(math.sqrt(min(1.0, max(0.0, h)))))

def parse_probables(comp):
    """{team displayName: {name,id,status}} from scoreboard competitors.
    status: 'confirmed' | 'probable' | '' (ESPN status.type)."""
    out={}
    comps = comp.get("competitors") if isinstance(comp, dict) else None
    for c in comps if isinstance(comps, list) else []:
        if not isinstance(c, dict):
            continue
        nm=(c.get("team") or {}).get("displayName","") if isinstance(c.get("team"), dict) else ""
        probs = c.get("probables") if isinstance(c.get("probables"), list) else []
        for p in [x for x in probs if isinstance(x, dict)][:1]:
            ath=p.get("athlete") or {}
            if not isinstance(ath, dict):
                ath = {}
            raw_st=(p.get("status") or {}).get("type") if isinstance(p.get("status"), dict) else ""
            st=str(raw_st or "").strip().lower()
            name=str(ath.get("displayName") or "").strip()
            if nm and name and nm not in out:
                out[nm]={"name":name,"id":str(ath.get("id","") or ""),
                         "status":st if st in ("confirmed","probable") else (st or "probable")}
    return out

def parse_lineup_summary(summary):
    """Starters/inactives from ESPN summary boxscore when posted (usually near tip).
    Returns {player_key: {starter, active, did_not_play}}; empty pre-lineup."""
    out={}
    box = summary.get("boxscore") if isinstance(summary, dict) else None
    teams = box.get("players") if isinstance(box, dict) else None
    for team in teams if isinstance(teams, list) else []:
        if not isinstance(team, dict):
            continue
        grps = team.get("statistics") if isinstance(team.get("statistics"), list) else []
        for grp in grps:
            if not isinstance(grp, dict):
                continue
            aths = grp.get("athletes") if isinstance(grp.get("athletes"), list) else []
            for a in aths:
                if not isinstance(a, dict):
                    continue
                nm=((a.get("athlete") or {}).get("displayName") or "").strip() \
                    if isinstance(a.get("athlete"), dict) else ""
                if not nm: continue
                def _b(v):
                    if isinstance(v, bool): return v
                    if isinstance(v, (int, float)): return bool(v)
                    if isinstance(v, str):
                        return True if v.strip().lower() in ("true","1","yes") else \
                            False if v.strip().lower() in ("false","0","no") else None
                    return None
                starter, active, dnp = _b(a.get("starter")), _b(a.get("active")), _b(a.get("didNotPlay"))
                if starter is None and active is None and not dnp:
                    continue
                key=player_key(nm)
                old=out.get(key)
                if old:  # same player in several stat groups: merge, don't overwrite
                    starter=bool(old["starter"] or starter)
                    active=False if False in (old["active"], active) else \
                        True if True in (old["active"], active) else None
                    dnp=bool(old["did_not_play"] or dnp)
                out[key]={"starter":bool(starter),"active":active,"did_not_play":bool(dnp)}
    return out

def rest_travel(start, prev_games, city):
    """start: aware datetime; prev_games: [(datetime, city)] most recent first,
    excluding this game. Returns rest days, b2b, 3-in-4, travel miles/tz shift."""
    if not isinstance(start, datetime):
        return {"rest_days":None,"b2b":False,"three_in_four":False,"travel_mi":None,"tz_shift":None}
    if start.tzinfo is None:
        start=start.replace(tzinfo=timezone.utc)
    cleaned, seen = [], set()
    for item in prev_games if isinstance(prev_games, (list, tuple)) else []:
        try:
            d, c = item
        except (TypeError, ValueError):
            continue
        if not isinstance(d, datetime):
            continue
        if d.tzinfo is None:
            d=d.replace(tzinfo=timezone.utc)
        city_name=str(c or "").strip()
        key=(d, city_name.lower())
        if d < start and key not in seen:
            seen.add(key); cleaned.append((d, city_name))
    prev=sorted(cleaned, key=lambda x:x[0], reverse=True)
    city=str(city or "").strip()
    if not prev:
        return {"rest_days":None,"b2b":False,"three_in_four":False,"travel_mi":None,"tz_shift":None}
    # Rest is a sports-day concept: compare ET dates, not UTC dates, or a
    # matinee-after-late-game reads as a back-to-back (and vice versa).
    et=lambda d: d.astimezone(LOCAL_TZ).date() if d.tzinfo else d.date()
    gap=(et(start)-et(prev[0][0])).days
    recent=sum(1 for d,_ in prev if 0<(et(start)-et(d)).days<=3)
    a=CITY_COORDS.get(prev[0][1]) or CITY_COORDS.get(prev[0][1].title()); b=CITY_COORDS.get(city) or CITY_COORDS.get(city.title())
    tz=round((b[1]-a[1])/15) if a and b else None
    return {"rest_days":max(gap-1,0),"b2b":gap<=1,"three_in_four":recent>=2,
            "travel_mi":haversine_mi(a,b),"tz_shift":tz}

def weather_pick(hourly,target):
    """Kickoff-hour row from Open-Meteo hourly dict; target aware datetime."""
    if not isinstance(hourly, dict) or not isinstance(target, datetime):
        return None
    times=hourly.get("time") or []
    if not isinstance(times, list) or not times: return None
    parsed=[]
    for t in times:
        try:
            dt=datetime.fromisoformat(str(t).replace("Z", "+00:00"))
            parsed.append(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
        except (TypeError, ValueError):
            parsed.append(None)
    if not any(parsed): return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    i=min((k for k in range(len(parsed)) if parsed[k] is not None),
          key=lambda k:abs(parsed[k]-target))
    if abs((parsed[i]-target).total_seconds())>3*3600: return None  # forecast doesn't reach kickoff
    def v(k):
        s=hourly.get(k)
        return s[i] if isinstance(s, list) and i<len(s) else None
    def _fin(x):
        try:
            f=float(x)
        except (TypeError, ValueError):
            return None
        return f if math.isfinite(f) else None
    wind, temp = _fin(v("wind_speed_10m")), _fin(v("temperature_2m"))
    if wind is None or temp is None or wind < 0 or wind > 200 or not -100 <= temp <= 140:
        return None
    rain, precip, gust = (_fin(v("precipitation_probability")),
                          _fin(v("precipitation")), _fin(v("wind_gusts_10m")))
    return {"temp_f":round(temp),
            "rain_pct":round(rain) if rain is not None and 0 <= rain <= 100 else None,
            "wind_mph":round(wind),
            "gust_mph":round(gust) if gust is not None and 0 <= gust <= 250 else round(wind),
            "precip_in":precip if precip is not None and 0 <= precip <= 20 else None}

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
    """Full-name key, the same as core.team_full (keeps same-nickname schools apart,
    folds accents and 'St'/'State' spellings)."""
    return team_name_key(name)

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
    core.espn_match). A 'match' >2h from the listed start is a different
    game (the other half of a doubleheader, postponed/rescheduled)."""
    keys = {_team_key(home), _team_key(away)}
    want = {_team_full(home), _team_full(away)}
    hits = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        try:
            names = [e["home"]["name"], e["away"]["name"]]
        except (KeyError, TypeError):
            continue
        if not all(isinstance(n, str) and n for n in names):
            continue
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
    if gap(best) <= 2 * 3600:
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

# ---------- game recap (end-of-night scores, display only) ----------
# Pure normalization/merge for the Recap tab. Sources: ESPN scoreboard
# events (live, free, no odds credits) and stored props_game_results rows
# (finals memory). Both become one game dict; merge prefers the more
# finished state so a stale stored "scheduled" never hides a live ESPN
# score and a stored final survives an ESPN outage.

RECAP_LEAGUES = ["NBA", "NHL", "NFL", "NCAAB", "NCAAF", "MLB"]
RECAP_LEAGUE_NAMES = {"NBA": "🏀 NBA", "NHL": "🏒 NHL", "NFL": "🏈 NFL",
                      "NCAAB": "🏀 College basketball", "NCAAF": "🏈 College football",
                      "MLB": "⚾ MLB"}
# Extra ESPN scoreboard params widening the college boards past the
# default top-25/FBS-featured slice (mirrors backfill_5wk.LEAGUES).
RECAP_ESPN_EXTRA = {"NCAAB": (("groups", "50"), ("limit", "1000")),
                    "NCAAF": (("groups", "80"), ("limit", "1000"))}


def recap_sports_date(start):
    """ET sports-night date for a start datetime: a 12:30am ET start
    belongs to the night before, same rollover ESPN/live_scores use."""
    if isinstance(start, str):
        start = _parse_dt(start)
    if not isinstance(start, datetime):
        return None
    et = start.astimezone(LOCAL_TZ) if start.tzinfo else start
    return (et - timedelta(days=1)).date() if et.hour < 6 else et.date()


def _recap_state(status_name, state="", completed=False):
    typ = str(status_name or "").upper()
    state = str(state or "").lower()
    if "POSTPONED" in typ:
        return "postponed"
    if "CANCEL" in typ:
        return "canceled"
    if completed or state == "post" or "FINAL" in typ or typ in ("STATUS_FULL_TIME",):
        return "final"
    if state == "in" or typ not in ("", "STATUS_SCHEDULED", "PRE", "STATUS_PRE_GAME"):
        # STATUS_IN_PROGRESS / HALFTIME / DELAYED / END_PERIOD etc.
        if "DELAY" in typ:
            return "delayed"
        return "live"
    return "scheduled"


def _recap_winner(game):
    if game.get("state") != "final":
        return None
    a, h = game.get("away_score"), game.get("home_score")
    if a is None or h is None or a == h:
        return None  # tie (NFL) or missing score: no winner to highlight
    return "away" if a > h else "home"


def _recap_finish(game):
    game["winner"] = _recap_winner(game)
    return game


def recap_from_espn(league, event):
    """One ESPN scoreboard event -> recap game dict, or None."""
    entry = parse_score_event(event)
    if not entry:
        return None
    comp = (event.get("competitions") or [{}])[0]
    records = {}
    for c in comp.get("competitors", []) or []:
        side = c.get("homeAway")
        if side in ("home", "away"):
            records[side] = ((c.get("records") or [{}])[0] or {}).get("summary", "") or ""
    state = _recap_state(entry.get("type"), entry.get("state"), entry.get("completed"))
    label = ""
    if state == "final":
        info = score_info(entry, league)
        label = (info or {}).get("period") or "Final"
    elif state in ("live", "delayed"):
        label = _period_label(entry, league) or ("Delayed" if state == "delayed" else "Live")
    elif state == "postponed":
        label = "Postponed"
    elif state == "canceled":
        label = "Canceled"
    return _recap_finish({
        "league": league, "espn_id": entry.get("id") or "",
        "start": entry.get("start"), "state": state, "label": label,
        "away": entry["away"]["name"], "home": entry["home"]["name"],
        "away_abbr": entry["away"]["abbr"], "home_abbr": entry["home"]["abbr"],
        "away_score": entry["away"]["score"], "home_score": entry["home"]["score"],
        "away_record": records.get("away", ""), "home_record": records.get("home", ""),
        "venue": (comp.get("venue") or {}).get("fullName", "") or "",
        "source": "espn"})


def _parse_dt(v):
    if isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


_stored_score = _score_int  # same rule for stored rows


def recap_from_stored(row):
    """One props_game_results row -> recap game dict, or None."""
    if not row or not row.get("home_team") or not row.get("away_team"):
        return None
    state = _recap_state(row.get("status"), "", bool(row.get("completed")))
    label = {"final": "Final", "live": "Live", "delayed": "Delayed",
             "postponed": "Postponed", "canceled": "Canceled"}.get(state, "")
    return _recap_finish({
        "league": str(row.get("league") or "").upper(),
        "espn_id": str(row.get("espn_event_id") or ""),
        "start": _parse_dt(row.get("game_date")), "state": state, "label": label,
        "away": row.get("away_team") or "", "home": row.get("home_team") or "",
        "away_abbr": row.get("away_abbr") or "", "home_abbr": row.get("home_abbr") or "",
        "away_score": _stored_score(row.get("away_score")),
        "home_score": _stored_score(row.get("home_score")),
        "away_record": row.get("away_record") or "",
        "home_record": row.get("home_record") or "",
        "venue": row.get("venue") or "", "source": "stored"})


_STATE_RANK = {"final": 5, "live": 4, "delayed": 4, "postponed": 3,
               "canceled": 3, "scheduled": 1}


def _recap_key(game):
    if game.get("espn_id"):
        return (game["league"], "id", game["espn_id"])
    day = recap_sports_date(game.get("start"))
    return (game["league"], "teams", _team_full(game.get("away")),
            _team_full(game.get("home")), str(day or ""))


def merge_recap(stored, espn):
    """Stored finals + live ESPN games -> one deduped list, start order.
    Same game from both: the more-finished state wins; on a tie ESPN
    (fresher) wins, with stored fields filling any blanks."""
    by_key = {}
    for game in list(stored or []) + list(espn or []):
        if not isinstance(game, dict) or not game.get("league"):
            continue
        key = _recap_key(game)
        old = by_key.get(key)
        if old is None:
            by_key[key] = dict(game)
            continue
        new_rank = _STATE_RANK.get(game.get("state"), 0)
        old_rank = _STATE_RANK.get(old.get("state"), 0)
        winner, loser = (game, old) if new_rank >= old_rank else (old, game)
        merged = dict(winner)
        for field, value in loser.items():
            if merged.get(field) in (None, "") and value not in (None, ""):
                merged[field] = value
        by_key[key] = _recap_finish(merged)
    games = list(by_key.values())
    def _start_key(g):
        st = g.get("start")
        if isinstance(st, datetime):
            return (st.replace(tzinfo=timezone.utc) if st.tzinfo is None else st).timestamp()
        return float("inf")
    games.sort(key=lambda g: (RECAP_LEAGUES.index(g["league"])
                              if g.get("league") in RECAP_LEAGUES else 99,
                              _start_key(g), str(g.get("away") or "")))
    return games


def recap_summary(games):
    """Plain-English counts line data: finals/live/still to come."""
    counts = {"final": 0, "live": 0, "scheduled": 0, "postponed": 0, "canceled": 0}
    for g in games or []:
        state = "live" if g.get("state") == "delayed" else g.get("state")
        if state in counts:
            counts[state] += 1
    return counts


def _pick_teams(row):
    home, away = row.get("home_team"), row.get("away_team")
    if isinstance(home, str) and isinstance(away, str) and home and away:
        return away, home
    game = str(row.get("game") or "")
    if " @ " in game:
        away, home = game.split(" @ ", 1)
        return away.strip(), home.strip()
    return None, None


def recap_markers(games, picks, bets):
    """{id(game): [marker, ...]} — Justin's PLAY/HIGH picks and placed
    bets on each recap game, plain English with won/lost when graded.
    Matched by league + both team names + sports-night date, so a
    rematch next week never inherits tonight's markers."""
    index = {}
    for g in games if isinstance(games, (list, tuple)) else []:
        if not isinstance(g, dict) or not isinstance(g.get("league"), str):
            continue
        day = recap_sports_date(g.get("start"))
        away, home = _team_full(g.get("away")), _team_full(g.get("home"))
        if day is None or not away or not home or away == home:
            # An undated game must not collect markers: an undated
            # pick used to match it on the empty-string date, which
            # is exactly the wrong-night leak the date exists to stop.
            continue
        league = g["league"].strip().upper()
        index.setdefault((league, away, home, str(day)), []).append(g)
        # Odds feed and ESPN sometimes swap venue side; index crossed too.
        index.setdefault((league, home, away, str(day)), []).append(g)
    out = {}

    def add(row, kind):
        if not isinstance(row, dict):
            return
        away, home = _pick_teams(row)
        if not away or not home:
            return
        day = recap_sports_date(_parse_dt(row.get("commence_time") or row.get("commence")))
        if day is None:
            return  # undated pick: no night to match, no marker
        hits = index.get((str(row.get("sport") or "").strip().upper(),
                          _team_full(away), _team_full(home), str(day)), [])
        if len(hits) != 1:
            return  # doubleheader ambiguity: no marker beats a wrong one
        result = str(row.get("result") or "").strip().lower()
        outcome = {"win": "won ✅", "won": "won ✅", "w": "won ✅",
                   "loss": "lost ❌", "lost": "lost ❌", "l": "lost ❌",
                   "push": "pushed", "void": "void"}.get(
                       result, "not graded yet")
        point = row.get("point")
        point = f"{point:g}" if isinstance(point, (int, float)) \
            and not isinstance(point, bool) and math.isfinite(point) \
            else ""
        what = " ".join(str(x)[:60] for x in
                        (row.get("selection"), row.get("side"), point,
                         row.get("market"))
                        if isinstance(x, str) and x.strip() or x is point
                        and point)
        marker = (f"{kind}: {what} — {outcome}" if what
                  else f"{kind} — {outcome}")[:160]
        marks = out.setdefault(id(hits[0]), [])
        if marker not in marks:  # duplicate rows, one marker
            marks.append(marker)

    for row in picks if isinstance(picks, (list, tuple)) else []:
        if not isinstance(row, dict):
            continue
        verdict = str(row.get("verdict") or "").strip().upper()
        if verdict in ("PLAY", "HIGH"):
            add(row, "⭐ PLAY" if verdict == "PLAY" else "HIGH %")
    for row in bets if isinstance(bets, (list, tuple)) else []:
        add(row, "💵 Your bet")
    return out
