import re
import requests
import pandas as pd
import streamlit as st
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import NormalDist
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types

st.set_page_config(page_title="Props AI", page_icon="🎯", layout="wide")

ODDS_KEY = st.secrets["ODDS_API_KEY"]      # free at the-odds-api.com
GEMINI_KEY = st.secrets["GEMINI_API_KEY"]  # free at aistudio.google.com
SB_URL = st.secrets.get("SUPABASE_URL", "")  # optional: enables line movement + track record
SB_KEY = st.secrets.get("SUPABASE_KEY", "")  # use the SECRET key (server-side only)
SB_ON = bool(SB_URL and SB_KEY)

BASE = "https://api.the-odds-api.com/v4/sports"
ESPN = "https://site.api.espn.com/apis/site/v2/sports"
ESPN_WEB = "https://site.web.api.espn.com/apis/common/v3/sports"
LOCAL_TZ = ZoneInfo("America/New_York")
MIN_BOOKS = 3
N = NormalDist()

SPORTS = {
    "NFL": ("americanfootball_nfl", "football/nfl",
            ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"]),
    "NBA": ("basketball_nba", "basketball/nba",
            ["player_points", "player_rebounds", "player_assists", "player_threes"]),
    "MLB": ("baseball_mlb", "baseball/mlb",
            ["batter_hits", "pitcher_strikeouts", "batter_total_bases"]),
    "NHL": ("icehockey_nhl", "hockey/nhl", []),  # moneylines only
}
OUTDOOR_SPORTS = {"NFL", "MLB"}
B2B_SPORTS = {"NBA", "NHL"}

MARKET_NAMES = {
    "h2h": "Moneyline", "spreads": "Spread", "totals": "Game Total",
    "player_pass_yds": "Pass Yds", "player_rush_yds": "Rush Yds",
    "player_reception_yds": "Rec Yds", "player_anytime_td": "Anytime TD",
    "player_points": "Points", "player_rebounds": "Rebounds",
    "player_assists": "Assists", "player_threes": "3PM",
    "batter_hits": "Hits", "pitcher_strikeouts": "Strikeouts",
    "batter_total_bases": "Total Bases",
}
TEAM_MARKETS = {"Moneyline", "Spread", "Game Total"}
WEATHER_MARKETS = {"Game Total", "Pass Yds", "Rec Yds", "Hits", "Total Bases"}

# How much a stat swings game to game, used to compare books that hang different lines
# (e.g. 265.5 vs 270.5). Player stats swing roughly with the square root of the line
# (a 2.5-assist player varies far less than a 9.5-assist one); game lines use a fixed spread.
SIGMA_K = {
    "player_pass_yds": 4.0, "player_rush_yds": 2.6, "player_reception_yds": 3.0,
    "player_points": 1.3, "player_rebounds": 1.3, "player_assists": 1.2, "player_threes": 1.0,
    "pitcher_strikeouts": 0.9,
}
SIGMA_FIXED = {
    "totals": {"NFL": 13, "NBA": 18, "MLB": 3.2, "NHL": 1.9},
    "spreads": {"NFL": 13.5, "NBA": 12},
}

# Sharp books and exchanges set the most accurate lines, so they count more.
BOOK_WEIGHT = {"pinnacle": 3.0, "betonlineag": 1.5, "lowvig": 1.5,
               "kalshi": 2.0, "novig": 2.0, "prophetx": 2.0, "betopenly": 1.5, "limitless": 1.5}
# Exchanges charge fees on top of the price, so they feed the fair odds but aren't
# shown as the "best price".
EXCHANGES = {"kalshi", "novig", "prophetx", "betopenly", "limitless", "polymarket"}

# Stat names used in ESPN box scores / game logs, per market.
STAT_KEYS = {
    "Points": ["points"], "Rebounds": ["rebounds", "totalRebounds"], "Assists": ["assists"],
    "3PM": ["threePointFieldGoalsMade-threePointFieldGoalsAttempted"],
    "Pass Yds": ["passingYards"], "Rush Yds": ["rushingYards"], "Rec Yds": ["receivingYards"],
    "Anytime TD": ["rushingTouchdowns+receivingTouchdowns"],
    "Hits": ["hits"], "Strikeouts": ["p_strikeouts"], "Total Bases": ["totalBases"],
}

st.markdown("""
<style>
  .block-container {padding-top: 2rem; max-width: 1200px;}
  h1 {font-weight: 800; letter-spacing: -0.02em;}
  div[data-testid="stMetric"] {
      background: rgba(127,127,127,0.08); border-radius: 12px; padding: 12px 16px;
  }
  .pick-card {
      border: 1px solid rgba(127,127,127,0.25); border-radius: 12px;
      padding: 14px 16px; margin-bottom: 10px;
  }
  .pick-card .top {font-size: 0.8rem; opacity: 0.7;}
  .pick-card .main {font-size: 1.1rem; font-weight: 700; margin: 2px 0;}
  .pick-card .sub {font-size: 0.85rem; margin-top: 6px; opacity: 0.85;}
  .pick-card .tag {display: inline-block; padding: 2px 8px; border-radius: 999px;
      font-size: 0.8rem; font-weight: 600; margin-right: 6px;}
  .ev {background: rgba(34,197,94,0.18); color: #16a34a;}
  .pr {background: rgba(59,130,246,0.18); color: #2563eb;}
  .warn {background: rgba(245,158,11,0.18); color: #d97706;}
  .good {background: rgba(16,185,129,0.15); color: #059669;}
</style>
""", unsafe_allow_html=True)


# ---------- helpers ----------
def implied(odds):
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def decimal(odds):
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def fmt_odds(odds):
    return f"+{odds}" if odds > 0 else str(odds)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def tkey(name):
    """Team match key: The Odds API and ESPN spell some teams differently
    ('Los Angeles Clippers' vs 'LA Clippers'), so match on the nickname."""
    w = name.lower().replace(".", "").split()
    if not w:
        return ""
    return " ".join(w[-2:]) if w[-1] == "sox" else w[-1]


def pkey(name):
    """Player match key: lowercase, no punctuation, no Jr./III suffixes."""
    w = re.sub(r"[^a-z ]", "", name.lower()).split()
    return " ".join(x for x in w if x not in {"jr", "sr", "ii", "iii", "iv", "v"})


def devig(prices):
    """Power method: raise both implied probs to the power k that makes them sum to 1.
    Unlike splitting the vig evenly, this takes more of it from the longshot, which is
    where books actually put it."""
    raw = [implied(x) for x in prices]
    lo, hi = 0.3, 4.0
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(p ** k for p in raw) > 1:
            lo = k
        else:
            hi = k
    return [p ** k for p in raw]


def sigma_for(mk, sport, line):
    if mk in SIGMA_K:
        return max(0.8, SIGMA_K[mk] * max(line, 0.5) ** 0.5)
    return SIGMA_FIXED.get(mk, {}).get(sport)


@st.cache_data(ttl=300, show_spinner=False)
def get(url, **params):
    """Cached for 5 minutes so re-runs don't burn API credits."""
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json(), r.headers.get("x-requests-remaining")


def sb(method, table, params=None, json=None, prefer=None):
    """Tiny Supabase REST client."""
    h = {"apikey": SB_KEY, "Content-Type": "application/json"}
    if SB_KEY.startswith("eyJ"):  # legacy JWT-style keys also go in Authorization
        h["Authorization"] = f"Bearer {SB_KEY}"
    if prefer:
        h["Prefer"] = prefer
    r = requests.request(method, f"{SB_URL}/rest/v1/{table}", params=params, json=json,
                         headers=h, timeout=20)
    r.raise_for_status()
    return r.json() if r.text else None


# ---------- odds ----------
def analyze(event, sport, stale_min):
    """Fair probability for every side at every line, from a weighted no-vig consensus.
    Books quoting a slightly different line are converted to this line. Stale quotes
    are dropped. Returns (rows, stale_count)."""
    books = event.get("bookmakers", [])
    stamp = lambda bk, m: ts(m.get("last_update") or bk.get("last_update") or "2000-01-01T00:00:00Z")
    fresh = {}
    for bk in books:
        for m in bk["markets"]:
            t = stamp(bk, m)
            fresh[m["key"]] = max(fresh.get(m["key"], t), t)

    quotes, stale = defaultdict(list), 0
    for bk in books:
        w = BOOK_WEIGHT.get(bk["key"], 1.0)
        for m in bk["markets"]:
            if fresh[m["key"]] - stamp(bk, m) > timedelta(minutes=stale_min):
                stale += 1
                continue
            groups = defaultdict(list)
            for o in m["outcomes"]:
                pt = o.get("point")
                gpt = abs(pt) if (m["key"] == "spreads" and pt is not None) else pt
                groups[(o.get("description", ""), gpt)].append(o)
            for (desc, _), outs in groups.items():
                if len(outs) != 2:
                    continue
                for o, p in zip(outs, devig([o["price"] for o in outs])):
                    quotes[(m["key"], desc, o["name"])].append(
                        {"book": bk["key"], "title": bk["title"], "point": o.get("point"),
                         "p": p, "price": o["price"], "w": w})

    rows = []
    for (mk, desc, side), qs in quotes.items():
        d = -1 if side == "Over" else 1  # higher line hurts Over, helps Under / spread side
        points = {q["point"] for q in qs}
        for P in points:
            per_book = {}
            for q in qs:
                if q["point"] == P:
                    est, wt, dist = q["p"], q["w"], 0
                elif P is not None and q["point"] is not None \
                        and (sigma := sigma_for(mk, sport, abs(P + q["point"]) / 2)) \
                        and abs(q["point"] - P) <= 0.5 * sigma:
                    z = N.inv_cdf(min(max(q["p"], 0.01), 0.99))
                    est = N.cdf(z + d * (P - q["point"]) / sigma)
                    wt, dist = q["w"] * 0.7, abs(q["point"] - P)
                else:
                    continue
                if q["book"] not in per_book or dist < per_book[q["book"]][2]:
                    per_book[q["book"]] = (est, wt, dist)
            exact = [q for q in qs if q["point"] == P and q["book"] not in EXCHANGES]
            if len(per_book) < MIN_BOOKS or not exact:
                continue
            fair = sum(e * w for e, w, _ in per_book.values()) / sum(w for _, w, _ in per_book.values())
            best = max(exact, key=lambda q: q["price"])
            raw = [e for e, _, _ in per_book.values()]
            spread = max(raw) - min(raw)
            market = MARKET_NAMES.get(mk, mk)
            rows.append({
                "market": market,
                "player/team": desc or side,
                "pick": f"{side} {'' if P is None else (f'+{P}' if mk == 'spreads' and P > 0 else P)}".strip(),
                "prob": round(fair * 100, 1),
                "best odds": fmt_odds(best["price"]),
                "book": best["title"],
                "ev": round((fair * decimal(best["price"]) - 1) * 100, 1),
                "books": len(per_book),
                "agreement": "High" if spread < 0.03 else "Medium" if spread < 0.06 else "Low",
                # raw fields for storage / grading
                "selection": desc or side, "side": side, "point": P, "price": best["price"],
                "book_probs": {b: round(v[0], 4) for b, v in per_book.items()},
            })
    return rows, stale


# ---------- everything else that moves a bet ----------
@st.cache_data(ttl=900, show_spinner=False)
def injuries(espn_path, team_keys):
    try:
        data, _ = get(f"{ESPN}/{espn_path}/injuries")
        out = []
        for team in data.get("injuries", []):
            if team_keys and tkey(team.get("displayName", "")) not in team_keys:
                continue
            for i in team.get("injuries", []):
                out.append({"team": team["displayName"],
                            "player": i["athlete"]["displayName"],
                            "status": i.get("status", ""),
                            "detail": i.get("shortComment", "")[:140]})
        return out
    except Exception:
        return []


def espn_day(espn_path, day):
    try:
        data, _ = get(f"{ESPN}/{espn_path}/scoreboard", dates=day)
        return data.get("events", [])
    except Exception:
        return []


def espn_match(espn_path, start, home, away):
    keys = {tkey(home), tkey(away)}
    for e in espn_day(espn_path, start.astimezone(LOCAL_TZ).strftime("%Y%m%d")):
        comp = (e.get("competitions") or [{}])[0]
        if {tkey(c["team"]["displayName"]) for c in comp.get("competitors", [])} == keys:
            return e, comp
    return None, None


@st.cache_data(ttl=1800, show_spinner=False)
def weather(city, start_iso):
    """Kickoff-hour forecast from Open-Meteo (free, no key)."""
    try:
        geo, _ = get("https://geocoding-api.open-meteo.com/v1/search", name=city, count=10)
        res = [r for r in geo.get("results", []) if r.get("country_code") in ("US", "CA")]
        if not res:
            return None
        loc = max(res, key=lambda r: r.get("population") or 0)
        f, _ = get("https://api.open-meteo.com/v1/forecast", latitude=loc["latitude"],
                   longitude=loc["longitude"], timezone="UTC", forecast_days=16,
                   hourly="temperature_2m,precipitation_probability,wind_speed_10m,wind_gusts_10m",
                   temperature_unit="fahrenheit", wind_speed_unit="mph")
        h = f["hourly"]
        target = datetime.fromisoformat(start_iso)
        times = [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in h["time"]]
        i = min(range(len(times)), key=lambda k: abs(times[k] - target))
        return {"temp_f": round(h["temperature_2m"][i]), "rain_pct": h["precipitation_probability"][i],
                "wind_mph": round(h["wind_speed_10m"][i]), "gust_mph": round(h["wind_gusts_10m"][i])}
    except Exception:
        return None


def game_context(sport, espn_path, games):
    """Venue, indoor/outdoor, records, probable pitchers, weather, back-to-backs, team ids."""
    ctx = {}
    for g in games:
        info = {"venue": "", "indoor": None, "records": {}, "probables": {},
                "weather": None, "b2b": [], "espn_weather": "", "team_ids": []}
        e, comp = espn_match(espn_path, g["_start"], g["home_team"], g["away_team"])
        if comp:
            v = comp.get("venue", {})
            info["venue"] = v.get("fullName", "")
            info["indoor"] = v.get("indoor")
            city = v.get("address", {}).get("city", "")
            for c in comp.get("competitors", []):
                nm = c["team"]["displayName"]
                info["team_ids"].append(c["team"].get("id"))
                if c.get("records"):
                    info["records"][nm] = c["records"][0].get("summary", "")
                if c.get("probables"):
                    info["probables"][nm] = c["probables"][0].get("athlete", {}).get("displayName", "")
            info["espn_weather"] = (e.get("weather") or {}).get("displayValue", "")
            if sport in OUTDOOR_SPORTS and info["indoor"] is False and city:
                info["weather"] = weather(city, g["_start"].isoformat())
        if sport in B2B_SPORTS:
            prev = (g["_start"].astimezone(LOCAL_TZ) - timedelta(days=1)).strftime("%Y%m%d")
            played = {tkey(c["team"]["displayName"]) for e2 in espn_day(espn_path, prev)
                      for c in (e2.get("competitions") or [{}])[0].get("competitors", [])}
            info["b2b"] = [t for t in (g["home_team"], g["away_team"]) if tkey(t) in played]
        ctx[g["id"]] = info
    return ctx


@st.cache_data(ttl=900, show_spinner=False)
def news(espn_path, words):
    """Latest ESPN headlines that mention a team or player we're betting on."""
    try:
        data, _ = get(f"{ESPN}/{espn_path}/news", limit=50)
    except Exception:
        return []
    out = []
    for a in data.get("articles", []):
        text = f"{a.get('headline', '')} {a.get('description', '')}"
        if any(w.lower() in text.lower() for w in words):
            out.append({"headline": a.get("headline", ""), "summary": a.get("description", ""),
                        "published": a.get("published", "")[:16].replace("T", " "),
                        "link": (a.get("links", {}).get("web") or {}).get("href", "")})
    return out[:25]


# ---------- player stats ----------
def stat_value(d, market):
    """Pull a market's stat out of a {statName: value} dict (box score or game log)."""
    for k in STAT_KEYS.get(market, []):
        total, found = 0.0, False
        for part in k.split("+"):
            v = d.get(part)
            if v is None and part.startswith("p_"):
                v = d.get(part[2:])
            if v in (None, "", "--"):
                continue
            try:
                total += float(str(v).split("-")[0])
                found = True
            except ValueError:
                pass
        if found:
            return total
    return None


@st.cache_data(ttl=21600, show_spinner=False)
def roster(espn_path, team_id):
    try:
        data, _ = get(f"{ESPN}/{espn_path}/teams/{team_id}/roster")
    except Exception:
        return {}
    ath = data.get("athletes", [])
    if ath and "items" in ath[0]:  # NFL / MLB rosters are grouped by position
        ath = [a for grp in ath for a in grp.get("items", [])]
    return {pkey(a.get("displayName", "")): a.get("id") for a in ath}


@st.cache_data(ttl=10800, show_spinner=False)
def gamelog(espn_path, athlete_id):
    """Most recent regular-season games, newest first, as {statName: value} dicts."""
    try:
        data, _ = get(f"{ESPN_WEB}/{espn_path}/athletes/{athlete_id}/gamelog")
    except Exception:
        return []
    names, evmap, seen, games = data.get("names", []), data.get("events", {}), set(), []
    for stype in data.get("seasonTypes", []):
        if "preseason" in stype.get("displayName", "").lower():
            continue
        for cat in stype.get("categories", []):
            for e in cat.get("events", []):
                if e["eventId"] in seen:
                    continue
                seen.add(e["eventId"])
                games.append((evmap.get(e["eventId"], {}).get("gameDate", ""),
                              dict(zip(names, e.get("stats", [])))))
    games.sort(key=lambda x: x[0], reverse=True)
    return [g for _, g in games[:10]]


def add_recent(picks, sport, ctx):
    """Last-10-games hit rate for player props (shown as a sanity check)."""
    espn = SPORTS[sport][1]
    for r in picks:
        if r["market"] in TEAM_MARKETS or r["point"] is None or "recent" in r:
            continue
        r["recent"] = ""
        ids = {}
        for tid in ctx.get(r["event_id"], {}).get("team_ids", []):
            ids.update(roster(espn, tid))
        aid = ids.get(pkey(r["selection"]))
        if not aid:
            continue
        vals = [v for v in (stat_value(g, r["market"]) for g in gamelog(espn, aid)) if v is not None]
        if vals:
            hits = sum(v > r["point"] if r["side"] == "Over" else v < r["point"] for v in vals)
            r["recent"] = f"L{len(vals)}: {hits}/{len(vals)} · avg {sum(vals) / len(vals):.1f}"


# ---------- line movement + tracking ----------
def line_moves(rows):
    """Compare each line to the first time we saw it, then save this snapshot."""
    if not SB_ON or not rows:
        return
    ids = sorted({r["event_id"] for r in rows})
    try:
        hist = sb("GET", "props_snapshots", params={
            "select": "event_id,market,selection,side,point,fair_prob,taken_at",
            "event_id": f"in.({','.join(ids)})", "order": "taken_at.asc", "limit": "20000"})
    except Exception:
        hist = []
    num = lambda x: None if x is None else float(x)
    first_at, first_any = {}, {}
    for h in hist:
        k = (h["event_id"], h["market"], h["selection"], h["side"])
        first_any.setdefault(k, h)
        first_at.setdefault(k + (num(h["point"]),), h)
    current = defaultdict(set)
    for r in rows:
        current[(r["event_id"], r["market"], r["selection"], r["side"])].add(r["point"])
    now = datetime.now(timezone.utc)
    for r in rows:
        k = (r["event_id"], r["market"], r["selection"], r["side"])
        f = first_at.get(k + (r["point"],))
        if f:  # same line as before: did the fair probability move?
            if now - ts(f["taken_at"]) < timedelta(minutes=10):
                continue
            delta = r["prob"] - float(f["fair_prob"]) * 100
            if abs(delta) >= 1:
                r["move"] = f"Opened {float(f['fair_prob']) * 100:.0f}% → now {r['prob']:.0f}%"
                r["move_pp"] = round(delta, 1)
            continue
        f = first_any.get(k)
        fp = num(f["point"]) if f else None
        # The line we first saw is gone entirely, so the market moved the number.
        if f and fp is not None and r["point"] is not None and fp not in current[k]:
            r["move"] = f"Line moved {fp:g} → {r['point']:g}"
            # A line moving away from your side means the market is backing it.
            r["move_pp"] = 3.0 if ((r["point"] > fp) == (r["side"] == "Over")) else -3.0
    try:
        sb("POST", "props_snapshots", json=[{
            "sport": r["sport"], "event_id": r["event_id"], "market": r["market"],
            "selection": r["selection"], "side": r["side"], "point": r["point"],
            "fair_prob": round(r["prob"] / 100, 4), "best_price": r["price"],
            "best_book": r["book"], "n_books": r["books"]} for r in rows], prefer="return=minimal")
    except Exception:
        pass


def log_picks(picks):
    if not SB_ON or not picks:
        return
    seen, payload = set(), []
    for r in picks:
        k = f"{r['event_id']}|{r['market']}|{r['selection']}|{r['side']}|{r['point']}"
        if k in seen:
            continue
        seen.add(k)
        payload.append({
            "pick_key": k, "sport": r["sport"], "event_id": r["event_id"], "game": r["game"],
            "home_team": r["home"], "away_team": r["away"], "commence_time": r["commence"],
            "market": r["market"], "selection": r["selection"], "side": r["side"],
            "point": r["point"], "prob": round(r["prob"] / 100, 4), "price": r["price"],
            "book": r["book"], "ev": r["ev"], "alerts": r.get("alerts", ""),
            "book_probs": r["book_probs"]})
    try:
        sb("POST", "props_picks", params={"on_conflict": "pick_key"}, json=payload,
           prefer="resolution=ignore-duplicates,return=minimal")
    except Exception as e:
        st.toast(f"Couldn't save picks: {e}")


def box_stats(espn_path, espn_event_id):
    """{player key: {statName: value}} from an ESPN box score."""
    try:
        data, _ = get(f"{ESPN}/{espn_path}/summary", event=espn_event_id)
    except Exception:
        return {}
    out = defaultdict(dict)
    for team in data.get("boxscore", {}).get("players", []):
        for entry in team.get("statistics", []):
            keys = entry.get("keys") or entry.get("names") or []
            pitching = "earnedRuns" in keys
            for a in entry.get("athletes", []):
                d = out[pkey(a.get("athlete", {}).get("displayName", ""))]
                for k, v in zip(keys, a.get("stats", [])):
                    d[("p_" + k) if pitching else k] = v
    return out


def grade_pending(limit=80):
    """Auto-grade finished picks from ESPN final scores and box scores."""
    if not SB_ON:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    try:
        pend = sb("GET", "props_picks", params={
            "select": "id,sport,home_team,away_team,commence_time,market,selection,side,point",
            "result": "is.null", "commence_time": f"lt.{cutoff}", "limit": str(limit)})
    except Exception:
        return 0
    graded = 0
    for p in pend:
        espn = SPORTS[p["sport"]][1]
        e, comp = espn_match(espn, ts(p["commence_time"]), p["home_team"], p["away_team"])
        status = ((comp or {}).get("status") or (e or {}).get("status") or {}).get("type", {})
        if not comp or not status.get("completed"):
            continue
        pt = None if p["point"] is None else float(p["point"])
        if p["market"] in TEAM_MARKETS:
            sc = {tkey(c["team"]["displayName"]): float(c.get("score") or 0)
                  for c in comp.get("competitors", [])}
            if p["market"] == "Game Total":
                val, line = sum(sc.values()), pt
            else:
                me = sc.get(tkey(p["side"]))
                opp = next((v for k, v in sc.items() if k != tkey(p["side"])), None)
                if me is None or opp is None:
                    continue
                val, line = me + (pt or 0), opp
        else:
            d = box_stats(espn, e["id"]).get(pkey(p["selection"]))
            val = stat_value(d, p["market"]) if d else None
            if val is None:
                continue  # can't find the player - leave for manual grading
            line = pt if pt is not None else 0.5
        if p["side"] == "Under":
            res = "win" if val < line else "loss" if val > line else "push"
        else:
            res = "win" if val > line else "loss" if val < line else "push"
        try:
            sb("PATCH", "props_picks", params={"id": f"eq.{p['id']}"},
               json={"result": res, "graded_at": datetime.now(timezone.utc).isoformat()})
            graded += 1
        except Exception:
            pass
    return graded


# ---------- scan ----------
def add_flags(rows, inj, ctx):
    status = {pkey(i["player"]): i["status"] for i in inj}
    for r in rows:
        flags = []
        s = status.get(pkey(r["player/team"]))
        if s and s.lower() not in ("active", "probable"):
            flags.append(f"🩹 {s}")
        c = ctx.get(r["event_id"], {})
        w = c.get("weather")
        if w and r["market"] in WEATHER_MARKETS and r["side"] == "Over":  # bad weather hurts Overs
            if max(w["wind_mph"], w["gust_mph"] * 0.7) >= 15:
                flags.append(f"🌬️ Wind {w['wind_mph']} mph")
            if (w["rain_pct"] or 0) >= 60:
                flags.append(f"🌧️ Rain {w['rain_pct']}%")
            if r["sport"] == "NFL" and w["temp_f"] <= 25:
                flags.append(f"🥶 {w['temp_f']}°F")
        tired = c.get("b2b", [])
        if tired and (r["market"] == "Game Total" or tkey(r["player/team"]) in {tkey(t) for t in tired}):
            flags.append("😴 Back-to-back: " + ", ".join(t.split()[-1] for t in tired))
        if r["agreement"] == "Low":
            flags.append("⚖️ Books disagree")
        if r.get("move_pp", 0) <= -3:
            flags.append("📉 Market moving against")
        r["alerts"] = " · ".join(flags)


def scan(sport, max_games, sharp, exchanges, stale_min):
    key, espn, prop_markets = SPORTS[sport]
    regions = ",".join(["us"] + (["eu"] if sharp else []) + (["us_ex"] if exchanges else []))
    markets = "h2h" if sport == "NHL" else "h2h,spreads,totals"
    games, credits = get(f"{BASE}/{key}/odds", apiKey=ODDS_KEY, regions=regions,
                         markets=markets, oddsFormat="american")

    now = datetime.now(timezone.utc)
    upcoming = []
    for g in games:  # skip games already in progress - live odds move too fast
        start = ts(g["commence_time"])
        if start > now:
            g["_start"] = start
            upcoming.append(g)
    upcoming.sort(key=lambda g: g["_start"])
    upcoming = upcoming[:max_games]

    rows, stale_total = [], 0
    for g in upcoming:
        base = {"game": f"{g['away_team']} @ {g['home_team']}",
                "time": g["_start"].astimezone(LOCAL_TZ).strftime("%a %-I:%M %p"),
                "sport": sport, "event_id": g["id"], "home": g["home_team"],
                "away": g["away_team"], "commence": g["commence_time"]}
        events = [g]
        if prop_markets:
            try:
                ev, credits = get(f"{BASE}/{key}/events/{g['id']}/odds", apiKey=ODDS_KEY,
                                  regions=regions, markets=",".join(prop_markets),
                                  oddsFormat="american")
                events.append(ev)
            except Exception:
                pass
        for ev in events:
            got, stale = analyze(ev, sport, stale_min)
            stale_total += stale
            rows += [{**base, **r} for r in got]

    team_keys = tuple(sorted({tkey(t) for g in upcoming for t in (g["home_team"], g["away_team"])}))
    inj = injuries(espn, team_keys)
    ctx = game_context(sport, espn, upcoming)
    players = {r["selection"] for r in rows if r["market"] not in TEAM_MARKETS}
    words = tuple(sorted({t.split()[-1] for g in upcoming for t in (g["home_team"], g["away_team"])}
                         | {p.split()[-1] for p in players if len(p.split()[-1]) > 3}))
    headlines = news(espn, words)
    line_moves(rows)
    add_flags(rows, inj, ctx)
    return {"sport": sport, "games": upcoming, "rows": rows, "inj": inj, "credits": credits,
            "ctx": ctx, "news": headlines, "stale": stale_total}


def filtered(rows, min_ev, min_prob, hide_flagged):
    pool = [r for r in rows if not (hide_flagged and r["alerts"])]
    value = sorted([r for r in pool if r["ev"] >= min_ev], key=lambda r: -r["ev"])
    likely = sorted([r for r in pool if r["prob"] >= min_prob], key=lambda r: -r["prob"])
    return value, likely


def ai_breakdown(sport, value, likely, inj, ctx_text, headlines):
    keys = ("game", "market", "player/team", "pick", "prob", "best odds", "ev", "agreement",
            "alerts", "move", "recent")
    slim = lambda rs: [{k: r.get(k, "") for k in keys} for r in rs[:20]]
    prompt = (
        f"You are a careful {sport} betting analyst. Today is {datetime.now(LOCAL_TZ):%B %d, %Y}.\n"
        "Below are picks from sportsbook data. 'prob' is the no-vig fair probability (%) from a "
        "sharp-weighted consensus of books and exchanges; 'ev' is expected value (%) at the best "
        "available price; 'alerts' are automatic flags (injury, weather, back-to-back, market "
        "moving against); 'move' is line movement since we first saw it; 'recent' is the "
        "player's hit rate vs this line over recent games.\n"
        "Use Google Search to check everything that could move each bet RIGHT NOW: latest injury "
        "and practice reports, confirmed starting lineups / starting pitchers / starting goalies, "
        "beat-reporter news, line movement and sharp vs public money, recent form (last 5-10 "
        "games), matchup vs this opponent's defense, pace, minutes/usage changes, rest and travel, "
        "weather, and referee/umpire tendencies. Prefer sources from the last 48 hours. "
        "Do not invent stats - if you can't verify something, say so.\n"
        "For each pick give a one-line verdict (Keep / Caution / Drop) and the reason. Drop picks "
        "that news makes unreliable, and point out any line that looks stale because news broke "
        "after books set it. End with your top 3. Be clear these are estimates, not guarantees. "
        "Keep it concise and use markdown.\n\n"
        f"VALUE PICKS: {slim(value)}\n\nMOST LIKELY PICKS: {slim(likely)}\n\n"
        f"GAME CONTEXT: {ctx_text}\n\nINJURIES: {inj[:80]}\n\n"
        f"RECENT HEADLINES: {[h['headline'] + ' - ' + h['summary'] for h in headlines[:15]]}"
    )
    client = genai.Client(api_key=GEMINI_KEY)
    try:
        cfg = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())])
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt, config=cfg)
    except Exception:  # search grounding unavailable on this key - fall back
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    return resp.text


# ---------- display ----------
def describe(c):
    bits = []
    if c.get("venue"):
        bits.append(f"🏟️ {c['venue']}" + (" (indoor)" if c.get("indoor") else ""))
    if c.get("records"):
        bits.append("📊 " + " · ".join(f"{k.split()[-1]} {v}" for k, v in c["records"].items()))
    if c.get("probables"):
        bits.append("⚾ Probables: " + " vs ".join(c["probables"].values()))
    w = c.get("weather")
    if w:
        bits.append(f"🌤️ {w['temp_f']}°F · wind {w['wind_mph']} mph (gusts {w['gust_mph']}) · "
                    f"rain {w['rain_pct']}%")
    elif c.get("espn_weather"):
        bits.append(f"🌤️ {c['espn_weather']}")
    if c.get("b2b"):
        bits.append("😴 Back-to-back: " + ", ".join(c["b2b"]))
    return bits


def card(r, highlight):
    tag = (f'<span class="tag ev">+{r["ev"]}% EV</span>' if highlight == "ev"
           else f'<span class="tag pr">{r["prob"]:.0f}% to hit</span>')
    extras = []
    if r.get("move"):
        cls = "good" if r.get("move_pp", 0) >= 3 else ""
        extras.append(f'<span class="tag {cls}">📈 {r["move"]}</span>' if cls else f"📈 {r['move']}")
    if r.get("recent"):
        extras.append(f"📋 {r['recent']}")
    sub = f'<div class="sub">{" · ".join(extras)}</div>' if extras else ""
    warn = f'<div style="margin-top:6px"><span class="tag warn">{r["alerts"]}</span></div>' if r.get("alerts") else ""
    who = "" if r["pick"].startswith(r["player/team"]) else f"{r['player/team']} — "
    return f"""
    <div class="pick-card">
      <div class="top">{r['game']} · {r['time']} · {r['market']}</div>
      <div class="main">{who}{r['pick']} <span style="opacity:.7">{r['best odds']}</span></div>
      {tag}<span style="font-size:.8rem;opacity:.7">at {r['book']} · {r['books']} books · {r['agreement']} agreement</span>
      {sub}{warn}
    </div>"""


SHOW_COLS = ["game", "time", "market", "player/team", "pick", "prob", "best odds", "book",
             "ev", "books", "agreement", "move", "recent", "alerts"]
COLS = {
    "prob": st.column_config.ProgressColumn("Hit %", format="%.1f%%", min_value=0, max_value=100),
    "ev": st.column_config.NumberColumn("EV %", format="%+.1f%%"),
    "books": st.column_config.NumberColumn("Books"),
}


def show(picks, highlight):
    for r in picks[:6]:
        st.markdown(card(r, highlight), unsafe_allow_html=True)
    if len(picks) > 6:
        st.dataframe([{k: r.get(k, "") for k in SHOW_COLS} for r in picks],
                     column_config=COLS, hide_index=True, width="stretch")


def track_record():
    if not SB_ON:
        st.info("Add `SUPABASE_URL` and `SUPABASE_KEY` to your Streamlit secrets to turn on "
                "line movement and the track record.")
        return
    if st.button("Grade finished picks"):
        with st.spinner("Checking final scores and box scores…"):
            st.toast(f"Graded {grade_pending(200)} picks")
    try:
        data = sb("GET", "props_picks", params={"select": "*", "order": "commence_time.desc",
                                                "limit": "5000"})
    except Exception as e:
        st.error(f"Couldn't load picks: {e}")
        return
    if not data:
        st.info("No picks logged yet. Every pick the app shows is saved automatically, then "
                "graded after the game.")
        return
    df = pd.DataFrame(data)
    df["prob"] = df["prob"].astype(float)
    done = df[df["result"].isin(["win", "loss"])].copy()

    if len(done):
        done["hit"] = (done["result"] == "win").astype(int)
        done["profit"] = done.apply(lambda r: decimal(r["price"]) - 1 if r["hit"] else -1, axis=1)
        brier = ((done["prob"] - done["hit"]) ** 2).mean()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Graded picks", len(done))
        c2.metric("Hit rate", f"{done['hit'].mean():.0%}", f"expected {done['prob'].mean():.0%}")
        c3.metric("ROI (1u flat)", f"{done['profit'].mean():+.1%}")
        c4.metric("Brier score", f"{brier:.3f}", help="Lower = more accurate. 0.25 = coin flip.")

        st.subheader("Calibration")
        st.caption("If the probabilities are accurate, each bar pair should be about equal.")
        done["bucket"] = pd.cut(done["prob"], [0, .4, .5, .55, .6, .65, .7, .75, .8, 1.0])
        cal = done.groupby("bucket", observed=True).agg(
            picks=("hit", "size"), predicted=("prob", "mean"), actual=("hit", "mean"))
        cal.index = cal.index.astype(str)
        st.bar_chart(cal[["predicted", "actual"]], stack=False)
        st.dataframe(cal.style.format({"predicted": "{:.0%}", "actual": "{:.0%}"}), width="stretch")

        st.subheader("By market")
        bym = done.groupby("market").agg(picks=("hit", "size"), predicted=("prob", "mean"),
                                         actual=("hit", "mean"), roi=("profit", "mean"))
        st.dataframe(bym.style.format({"predicted": "{:.0%}", "actual": "{:.0%}", "roi": "{:+.1%}"}),
                     width="stretch")

        st.subheader("Which books are most accurate")
        st.caption("Brier score of each book's own fair odds (lower = sharper). Once there are "
                   "a few hundred graded picks, this tells us how to weight each book.")
        bk = defaultdict(list)
        for _, r in done.iterrows():
            for b, p in (r["book_probs"] or {}).items():
                bk[b].append((float(p) - r["hit"]) ** 2)
        st.dataframe(pd.DataFrame([{"book": b, "picks": len(v), "brier": sum(v) / len(v)}
                                   for b, v in bk.items()]).sort_values("brier"),
                     hide_index=True, width="stretch")
    else:
        st.info("No graded picks yet - check back after games finish.")

    st.subheader("Needs a manual grade")
    past = df[df["result"].isna() & (pd.to_datetime(df["commence_time"], utc=True)
                                     < pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=4))]
    if past.empty:
        st.caption("Nothing waiting.")
        return
    st.caption("Auto-grading couldn't settle these (e.g. Total Bases, or a name mismatch).")
    edit = st.data_editor(
        past[["id", "game", "market", "selection", "side", "point", "result"]].assign(
            result=past["result"].fillna("")),
        column_config={"result": st.column_config.SelectboxColumn(
            "Result", options=["", "win", "loss", "push", "void"]), "id": None},
        disabled=["game", "market", "selection", "side", "point"], hide_index=True, width="stretch")
    if st.button("Save grades"):
        n = 0
        for _, r in edit[edit["result"] != ""].iterrows():
            sb("PATCH", "props_picks", params={"id": f"eq.{r['id']}"},
               json={"result": r["result"], "graded_at": datetime.now(timezone.utc).isoformat()})
            n += 1
        st.toast(f"Saved {n} grades")


# ---------- UI ----------
with st.sidebar:
    st.header("Settings")
    sport = st.selectbox("Sport", list(SPORTS))
    max_games = st.slider("Games to scan", 1, 8, 3, help="Fewer games = fewer API credits used")
    min_prob = st.slider("Min hit probability (%)", 50, 85, 65)
    min_ev = st.slider("Min edge / EV (%)", 0.0, 10.0, 1.5, 0.5)
    sharp = st.toggle("Include Pinnacle (sharpest odds)", value=True,
                      help="Most accurate line in the market. +1x credits per scan.")
    exchanges = st.toggle("Include exchanges (Kalshi, Novig…)", value=False,
                          help="Exchanges are sharp and add accuracy. +1x credits per scan.")
    stale_min = st.slider("Drop prices older than (min)", 5, 120, 30,
                          help="A book that hasn't updated since news broke can show fake value")
    hide_flagged = st.toggle("Hide picks with alerts", value=False,
                             help="Drop picks flagged for injury, weather, back-to-back or "
                                  "the market moving against them")
    go = st.button("🔍 Find picks", type="primary", width="stretch")

st.title("🎯 Props AI")
st.caption("Fair odds from a sharp-weighted, no-vig consensus of sportsbooks and exchanges, "
           "checked against injuries, weather, rest, line movement, recent form and live web research.")

if go:
    with st.spinner("Pulling odds, injuries, weather, news and line history…"):
        try:
            res = scan(sport, max_games, sharp, exchanges, stale_min)
        except requests.HTTPError as e:
            st.error(f"Odds API error: {e}. Check your key or remaining credits.")
            st.stop()
        v, l = filtered(res["rows"], min_ev, min_prob, hide_flagged)
        add_recent(v[:15] + l[:15], res["sport"], res["ctx"])
        log_picks(v + l)
        grade_pending(40)
        st.session_state.res = res
        st.session_state.pop("ai", None)

if "res" not in st.session_state:
    st.info("Pick a sport in the sidebar and tap **Find picks**.")
    with st.expander("📈 Track record", expanded=False):
        track_record()
    st.stop()

res = st.session_state.res
games, ctx = res["games"], res["ctx"]
if not games:
    st.warning("No upcoming games found.")
    st.stop()

value, likely = filtered(res["rows"], min_ev, min_prob, hide_flagged)
add_recent(value[:15] + likely[:15], res["sport"], ctx)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Games scanned", len(games))
c2.metric("Value bets", len(value))
c3.metric("Best edge", f"+{value[0]['ev']}%" if value else "—")
c4.metric("API credits left", res["credits"] or "—")
if res["stale"]:
    st.caption(f"Dropped {res['stale']} stale price(s) older than {stale_min} min.")

t1, t2, t3, t4, t5, t6 = st.tabs(["💰 Value bets", "🎯 Most likely", "🤖 AI breakdown",
                                  "🏟️ Game info", "🩹 Injuries & news", "📈 Track record"])

with t1:
    st.caption("Priced better than fair odds at one book. This is where long-run profit comes from.")
    if not value:
        st.info("No bets cleared the edge threshold. That's a valid result — no forced picks.")
    show(value, "ev")

with t2:
    st.caption("Highest chance to hit. Usually heavy favorites — often no edge at these prices.")
    if not likely:
        st.info("Nothing cleared the probability threshold.")
    show(likely, "prob")

with t3:
    st.caption("Gemini searches the web for the latest lineups, injury reports, line movement, "
               "form and matchups for each pick.")
    if st.button("Run AI breakdown", disabled=not (value or likely)):
        ctx_text = {f"{g['away_team']} @ {g['home_team']}": describe(ctx.get(g["id"], {}))
                    for g in games}
        with st.spinner("Researching picks…"):
            try:
                st.session_state.ai = ai_breakdown(res["sport"], value, likely, res["inj"],
                                                   ctx_text, res["news"])
            except Exception as e:
                st.error(f"Gemini error: {e}")
    if "ai" in st.session_state:
        st.markdown(st.session_state.ai)

with t4:
    for g in games:
        with st.expander(f"{g['away_team']} @ {g['home_team']} · "
                         f"{g['_start'].astimezone(LOCAL_TZ):%a %-I:%M %p}", expanded=True):
            bits = describe(ctx.get(g["id"], {}))
            st.markdown("\n\n".join(bits) if bits else "No extra info from ESPN for this game.")

with t5:
    st.subheader("Injuries")
    if res["inj"]:
        st.dataframe(res["inj"], hide_index=True, width="stretch")
    else:
        st.info("No injuries listed for these teams (or ESPN didn't respond).")
    st.subheader("Latest news")
    if res["news"]:
        for h in res["news"]:
            link = f" [→]({h['link']})" if h["link"] else ""
            st.markdown(f"**{h['headline']}**{link}  \n{h['summary']}  \n"
                        f"<span style='opacity:.6;font-size:.8rem'>{h['published']}</span>",
                        unsafe_allow_html=True)
    else:
        st.info("No recent headlines about these teams or players.")

with t6:
    track_record()

st.divider()
st.caption("Estimates only, not guarantees. Bet responsibly. 1-800-GAMBLER.")
