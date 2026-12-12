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
  .block-container {padding-top: 3.2rem; max-width: 1100px;}
  @media (max-width: 640px) {
    .block-container {padding-left: .8rem; padding-right: .8rem;}
    .hero h1 {font-size: 1.6rem;}
    .bars {grid-template-columns: 96px 1fr 58px;}
    .pc-pick {font-size: 1rem;}
  }
  .hero {padding: 18px 22px; border-radius: 18px; margin-bottom: 14px;
      background: radial-gradient(120% 140% at 0% 0%, rgba(34,197,94,.22), transparent 55%),
                  radial-gradient(120% 140% at 100% 0%, rgba(59,130,246,.22), transparent 55%), #111827;
      border: 1px solid rgba(148,163,184,.15);}
  .hero h1 {margin: 0; padding: 0; font-size: 2rem; font-weight: 900; letter-spacing: -.02em;}
  .hero .grad {background: linear-gradient(90deg, #4ade80, #60a5fa); -webkit-background-clip: text;
      background-clip: text; -webkit-text-fill-color: transparent;}
  .hero p {margin: 4px 0 0; color: #94a3b8; font-size: .85rem;}
  div[data-testid="stMetric"] {background: #131a26; border: 1px solid rgba(148,163,184,.12);
      border-radius: 14px; padding: 12px 16px;}
  div[data-testid="stMetricValue"] {font-weight: 800;}
  .tiles {display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 8px;}
  .tile {background: #131a26; border: 1px solid rgba(148,163,184,.12); border-radius: 14px;
      padding: 10px 14px;}
  .tl {font-size: .75rem; color: #94a3b8;}
  .tv {font-size: 1.6rem; font-weight: 900; line-height: 1.2;}
  @media (max-width: 640px) {.tiles {grid-template-columns: repeat(2, 1fr);} .tv {font-size: 1.3rem;}}
  .pc-head {display: flex; justify-content: space-between; align-items: center; gap: 8px;
      font-size: .78rem; color: #94a3b8;}
  .pc-body {display: flex; align-items: center; gap: 14px; margin: 6px 0 8px;}
  .pc-g {flex: 0 0 auto;}
  .pc-pick {font-size: 1.12rem; font-weight: 800; line-height: 1.25;}
  .pc-odds {font-size: .9rem; color: #cbd5e1; margin-top: 2px;}
  .pc-odds b {color: #f8fafc; font-size: 1rem;}
  .pc-sub {font-size: .8rem; color: #94a3b8; margin-top: 4px;}
  .pill {display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: .74rem;
      font-weight: 700; margin: 4px 6px 0 0; white-space: nowrap;}
  .p-ev {background: rgba(34,197,94,.16); color: #4ade80;}
  .p-pr {background: rgba(59,130,246,.16); color: #60a5fa;}
  .p-warn {background: rgba(245,158,11,.16); color: #fbbf24;}
  .p-good {background: rgba(16,185,129,.16); color: #34d399;}
  .bars {display: grid; grid-template-columns: 112px 1fr 64px; gap: 5px 10px; align-items: center;
      font-size: .76rem; margin-top: 4px;}
  .bars .l {color: #94a3b8;}
  .bars .v {color: #e2e8f0; font-weight: 700; text-align: right;}
  .bars .t {height: 8px; border-radius: 99px; background: rgba(148,163,184,.15); overflow: hidden;}
  .bars .f {height: 100%; border-radius: 99px;}
  .hist {margin-top: 10px; padding: 8px 10px 4px; border-radius: 12px; background: rgba(148,163,184,.06);}
  .hist-t {font-size: .76rem; color: #cbd5e1; margin-bottom: 2px;}
  .hist-n {font-size: .66rem; color: #64748b; margin-top: 2px;}
  .bks {margin-top: 8px; font-size: .8rem;}
  .bks summary {cursor: pointer; color: #60a5fa; font-size: .78rem;}
  .bk {display: grid; grid-template-columns: 1.3fr 1.3fr .8fr .8fr; gap: 6px; padding: 4px 0;
      border-bottom: 1px solid rgba(148,163,184,.1); color: #cbd5e1;}
  .leg {display: flex; justify-content: space-between; gap: 10px; padding: 8px 0;
      border-bottom: 1px solid rgba(148,163,184,.12); font-size: .9rem;}
  .leg span {color: #94a3b8;}
  .bigodds {text-align: center; font-size: .95rem; color: #cbd5e1; margin-top: -6px;}
  .bigodds b {font-size: 1.6rem; color: #f8fafc;}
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
                    per_book[q["book"]] = (est, wt, dist, q)
            exact = [q for q in qs if q["point"] == P and q["book"] not in EXCHANGES]
            if len(per_book) < MIN_BOOKS or not exact:
                continue
            wavg = lambda d: sum(v[0] * v[1] for v in d.values()) / sum(v[1] for v in d.values())
            fair = wavg(per_book)
            best = max(exact, key=lambda q: q["price"])
            # Judge the best price against the OTHER books, so an outlier can't vouch for itself.
            others = {b: v for b, v in per_book.items() if b != best["book"]}
            fair_ex = wavg(others) if len(others) >= 2 else fair
            raw = [v[0] for v in per_book.values()]
            spread = max(raw) - min(raw)
            prices = {}
            for q in exact:  # every sportsbook's price at this exact line (for parlay pricing)
                prices[q["title"]] = max(q["price"], prices.get(q["title"], -10**6))
            market = MARKET_NAMES.get(mk, mk)
            rows.append({
                "market": market,
                "player/team": desc or side,
                "pick": f"{side} {'' if P is None else (f'+{P}' if mk == 'spreads' and P > 0 else P)}".strip(),
                "prob": round(fair * 100, 1),
                "best odds": fmt_odds(best["price"]),
                "book": best["title"],
                "ev": round((fair_ex * decimal(best["price"]) - 1) * 100, 1),
                "books": len(per_book),
                "agreement": "High" if spread < 0.03 else "Medium" if spread < 0.06 else "Low",
                # raw fields for storage / grading
                "selection": desc or side, "side": side, "point": P, "price": best["price"],
                "book_probs": {b: round(v[0], 4) for b, v in per_book.items()},
                "prices": prices, "spread_pp": round(spread * 100, 1), "move_pp": 0.0,
                "book_lines": sorted(
                    [{"book": v[3]["title"], "line": v[3]["point"], "price": v[3]["price"],
                      "fair": round(v[0] * 100, 1), "converted": v[2] > 0,
                      "sharp": BOOK_WEIGHT.get(b, 1) > 1} for b, v in per_book.items()],
                    key=lambda x: (x["converted"], -x["price"])),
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
            if e.get("date"):
                info["listed"] = ts(e["date"]).astimezone(LOCAL_TZ).strftime("%a %-I:%M %p")
            v = comp.get("venue", {})
            info["venue"] = v.get("fullName", "")
            info["indoor"] = v.get("indoor")
            city = v.get("address", {}).get("city", "")
            for c in comp.get("competitors", []):
                nm = c["team"]["displayName"]
                info["team_ids"].append(c["team"].get("id"))
                info.setdefault("team_map", {})[tkey(nm)] = c["team"].get("id")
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
                meta = evmap.get(e["eventId"], {})
                games.append({"date": meta.get("gameDate", ""),
                              "opp": f"{meta.get('atVs', '')} {meta.get('opponent', {}).get('abbreviation', '')}".strip(),
                              "stats": dict(zip(names, e.get("stats", [])))})
    games.sort(key=lambda g: g["date"], reverse=True)
    return games[:10]


@st.cache_data(ttl=10800, show_spinner=False)
def team_games(espn_path, team_id):
    """A team's last 10 finished games, newest first: date, opponent, points for/against."""
    try:
        data, _ = get(f"{ESPN}/{espn_path}/teams/{team_id}/schedule")
    except Exception:
        return []
    out = []
    for e in data.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        if not comp.get("status", {}).get("type", {}).get("completed"):
            continue
        cs = comp.get("competitors", [])
        me = next((c for c in cs if str(c.get("team", {}).get("id")) == str(team_id)), None)
        opp = next((c for c in cs if c is not me), None)
        if not me or not opp:
            continue
        sc = lambda c: float((c.get("score") or {}).get("value", 0) if isinstance(c.get("score"), dict)
                             else c.get("score") or 0)
        out.append({"date": e.get("date", ""),
                    "opp": ("@ " if me.get("homeAway") == "away" else "vs ")
                           + opp.get("team", {}).get("abbreviation", ""),
                    "for": sc(me), "against": sc(opp)})
    out.sort(key=lambda g: g["date"], reverse=True)
    return out[:10]


def add_recent(picks, sport, ctx):
    """Last-10-game results behind each pick: the player's stat, or the team's results."""
    espn = SPORTS[sport][1]
    for r in picks:
        if "recent_games" in r:
            continue
        r["recent_games"], r["recent"] = [], ""
        c = ctx.get(r["event_id"], {})
        if r["market"] in TEAM_MARKETS:
            tmap = c.get("team_map", {})
            if r["market"] == "Game Total":
                series = []
                for t in (r["away"], r["home"]):
                    tid = tmap.get(tkey(t))
                    if tid:
                        series.append((t.split()[-1], [(g["opp"], g["for"] + g["against"])
                                                       for g in team_games(espn, tid)]))
                r["recent_games"] = series
                vals = [v for _, gs in series for _, v in gs]
                line = r["point"]
            else:
                tid = tmap.get(tkey(r["side"]))
                gs = [(g["opp"], g["for"] - g["against"]) for g in team_games(espn, tid)] if tid else []
                r["recent_games"] = [(r["side"].split()[-1] + " margin", gs)] if gs else []
                vals = [v for _, v in gs]
                line = -(r["point"] or 0)  # margin needed to win / cover
            if vals:
                hits = sum(v > line if r["side"] != "Under" else v < line for v in vals)
                r["recent_rate"], r["recent_n"] = hits / len(vals), len(vals)
                r["recent"] = f"L{len(vals)}: {hits}/{len(vals)}"
            continue
        if r["point"] is None:
            continue
        ids = {}
        for tid in c.get("team_ids", []):
            ids.update(roster(espn, tid))
        aid = ids.get(pkey(r["selection"]))
        if not aid:
            continue
        gs = [(g["opp"], stat_value(g["stats"], r["market"])) for g in gamelog(espn, aid)]
        gs = [(o, v) for o, v in gs if v is not None]
        if gs:
            vals = [v for _, v in gs]
            hits = sum(v > r["point"] if r["side"] == "Over" else v < r["point"] for v in vals)
            r["recent"] = f"L{len(vals)}: {hits}/{len(vals)} · avg {sum(vals) / len(vals):.1f}"
            r["recent_rate"], r["recent_n"] = hits / len(vals), len(vals)
            r["recent_games"] = [(r["market"], gs)]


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
    for r in rows:  # show the start time fans see (ESPN), not the books' exact tip time
        r["time"] = ctx.get(r["event_id"], {}).get("listed") or r["time"]
    line_moves(rows)
    add_flags(rows, inj, ctx)
    return {"pulled": datetime.now(LOCAL_TZ).strftime("%-I:%M %p ET"), "sport": sport, "games": upcoming, "rows": rows, "inj": inj, "credits": credits,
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


def H(html):
    """Flatten HTML onto one line so Markdown never mistakes it for a code block."""
    return " ".join(line.strip() for line in html.splitlines() if line.strip())


def level_color(p):
    return "#ef4444" if p < 40 else "#f59e0b" if p < 55 else "#84cc16" if p < 66 else "#22c55e"


GAUGE_N = [0]


def gauge(pct, width=118, sub="to hit", big=False):
    """Semicircle gauge: red → amber → green track, glowing end marker, big % in the middle."""
    import math
    GAUGE_N[0] += 1
    gid = f"gg{GAUGE_N[0]}"
    p = max(0.0, min(100.0, float(pct)))
    col = level_color(p)
    sw = 13 if big else 11
    ang = math.pi * (1 - p / 100)
    cx, cy = 60 + 48 * math.cos(ang), 62 - 48 * math.sin(ang)
    arc = "M12 62 A48 48 0 0 1 108 62"
    return H(f"""
    <svg viewBox="0 0 120 76" width="{width}" height="{width * 76 / 120:.0f}">
      <defs>
        <linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stop-color="#ef4444"/><stop offset=".5" stop-color="#f59e0b"/>
          <stop offset="1" stop-color="#22c55e"/>
        </linearGradient>
        <filter id="{gid}f"><feGaussianBlur stdDeviation="2.2"/></filter>
      </defs>
      <path d="{arc}" fill="none" stroke="rgba(148,163,184,.16)" stroke-width="{sw}" stroke-linecap="round"/>
      <path d="{arc}" fill="none" stroke="url(#{gid})" stroke-width="{sw}" stroke-linecap="round"
            pathLength="100" stroke-dasharray="{p:.1f} 100"/>
      <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{sw / 2 + 2:.1f}" fill="{col}" filter="url(#{gid}f)" opacity=".9"/>
      <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{sw / 2 - 1:.1f}" fill="#f8fafc"/>
      <text x="60" y="{58 if big else 59}" text-anchor="middle" font-size="{25 if big else 23}"
            font-weight="900" fill="{col}" font-family="system-ui,sans-serif">{p:.0f}%</text>
      <text x="60" y="73" text-anchor="middle" font-size="8.5" fill="#94a3b8"
            font-family="system-ui,sans-serif">{sub}</text>
    </svg>""")


def factors(r):
    """(label, 0-100 bar, value text) for every signal behind a pick."""
    clamp = lambda x: max(0.0, min(100.0, x))
    out = [
        ("Hit chance", r["prob"], f"{r['prob']:.0f}%"),
        ("Edge vs fair", clamp(50 + r["ev"] * 5), f"{r['ev']:+.1f}%"),
        ("Book agreement", clamp(100 - r.get("spread_pp", 0) * 10), r["agreement"]),
        ("Market depth", clamp(r["books"] * 10), f"{r['books']} books"),
    ]
    if r.get("recent_n"):
        out.append(("Recent form", r["recent_rate"] * 100,
                    f"{round(r['recent_rate'] * r['recent_n'])}/{r['recent_n']}"))
    mv = r.get("move_pp", 0) or 0
    out.append(("Line movement", clamp(50 + mv * 8), f"{mv:+.0f} pts" if mv else "Steady"))
    risks = [a for a in (r.get("alerts") or "").split(" · ") if a and "disagree" not in a]
    out.append(("Risk check", clamp(100 - 34 * len(risks)), "Clear" if not risks else f"{len(risks)} flag"
                + ("s" if len(risks) > 1 else "")))
    return out


def bars_html(r):
    cells = "".join(
        f'<div class="l">{lab}</div><div class="t"><div class="f" style="width:{max(val, 4):.0f}%;'
        f'background:{level_color(val)}"></div></div><div class="v">{txt}</div>'
        for lab, val, txt in factors(r))
    return f'<div class="bars">{cells}</div>'


def history_chart(r):
    """Bar chart of the real results behind a pick: each of the last 10 games (oldest → newest),
    a dashed line at the betting line, green where the pick would have won."""
    if not r.get("recent_games"):
        return ""
    team = r["market"] in TEAM_MARKETS
    line = (-(r["point"] or 0) if r["market"] in ("Moneyline", "Spread") else r["point"])
    out = []
    for name, games in r["recent_games"]:
        games = list(reversed(games))  # oldest on the left
        if not games:
            continue
        vals = [v for _, v in games]
        lo, hi = min(vals + [line, 0]), max(vals + [line, 0])
        base = 0.0
        mn, mx = min(vals + [line]), max(vals + [line])
        if not team and mn > 0.4 * mx:  # e.g. 250-295 yards: zoom in so differences show
            base = lo = max(0.0, mn - 0.6 * (mx - mn) - 1)
        hi += (hi - lo) * .18 or 1
        W, H_, top, bot = 320, 124, 14, 26
        y = lambda v: top + (hi - v) / (hi - lo) * (H_ - top - bot)
        bw = (W - 8) / len(games)
        hits = 0
        bars = []
        for i, (opp, v) in enumerate(games):
            win = v > line if r["side"] != "Under" else v < line
            hits += win
            x = 4 + i * bw + bw * .14
            y0, y1 = sorted((y(base), y(v)))
            col = "#22c55e" if win else "#ef4444"
            lab = f"{v:+.0f}" if team and r["market"] != "Game Total" else f"{v:g}"
            bars.append(
                f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw * .72:.1f}" height="{max(y1 - y0, 1.5):.1f}" rx="2" fill="{col}" opacity=".9"/>'
                f'<text x="{x + bw * .36:.1f}" y="{(y(v) - 3) if v >= 0 else (y(v) + 9):.1f}" font-size="8" text-anchor="middle" fill="#e2e8f0">{lab}</text>'
                f'<text x="{x + bw * .36:.1f}" y="{H_ - 8}" font-size="6.5" text-anchor="middle" fill="#94a3b8">{opp}</text>')
        what = {"Moneyline": "Final margin (win if above 0)",
                "Spread": f"Final margin (covers {r['pick'].split()[-1]} if above the line)",
                "Game Total": f"{name}: total points in each game"}.get(r["market"], f"{r['market']} in each game")
        out.append(H(f"""
        <div class="hist"><div class="hist-t">{what} · last {len(games)} · <b style="color:{level_color(hits / len(games) * 100)}">
        {hits}/{len(games)} would have hit</b> · <span style="color:#fbbf24">- - {"margin needed: above " if r["market"] in ("Moneyline", "Spread") else "line "}{line:g}</span></div>
        <svg viewBox="0 0 {W} {H_}" width="100%" style="max-width:560px;display:block">
          <line x1="0" x2="{W}" y1="{y(base):.1f}" y2="{y(base):.1f}" stroke="rgba(148,163,184,.25)" stroke-width="1"/>
          {''.join(bars)}
          <line x1="0" x2="{W}" y1="{y(line):.1f}" y2="{y(line):.1f}" stroke="#fbbf24" stroke-width="1.3" stroke-dasharray="4 3"/>
        </svg><div class="hist-n">older ← → newest · source: ESPN</div></div>"""))
    return "".join(out)


def fmt_line(x, market):
    if x is None:
        return ""
    return f"{x:+g}" if market == "Spread" else f"{x:g}"


def books_html(r):
    rows = "".join(
        f'<div class="bk"><span>{b["book"]}{" ⭐" if b["sharp"] else ""}</span>'
        f'<span>{r["side"] if r["market"] not in ("Moneyline", "Spread") else ""} {fmt_line(b["line"], r["market"])}'
        f'{" (converted)" if b["converted"] else ""}</span>'
        f'<b>{fmt_odds(b["price"])}</b><span>fair {b["fair"]:.0f}%</span></div>'
        for b in r.get("book_lines", []))
    return (f'<details class="bks"><summary>See every book\'s price ({len(r.get("book_lines", []))})</summary>'
            f'{rows}<div class="hist-n">⭐ = sharp book, counts extra · "converted" = book uses a '
            f'different line, adjusted to this one · fair = that book\'s chance with its cut removed</div></details>')


def card(r, highlight):
    pill = (f'<span class="pill p-ev">+{r["ev"]}% EV</span>' if highlight == "ev"
            else f'<span class="pill p-pr">{r["agreement"]} agreement</span>')
    who = "" if r["pick"].startswith(r["player/team"]) else f"{r['player/team']} — "
    sub = " · ".join(x for x in (f"📈 {r['move']}" if r.get("move") else "",
                                 f"📋 {r['recent']}" if r.get("recent") else "") if x)
    good = '<span class="pill p-good">Market backing it</span>' if r.get("move_pp", 0) >= 3 else ""
    warns = "".join(f'<span class="pill p-warn">{a}</span>'
                    for a in (r.get("alerts") or "").split(" · ") if a)
    return H(f"""
    <div class="pc-head"><span>{r['game']} · {r['time']} · {r['market']}</span>{pill}</div>
    <div class="pc-body">
      <div class="pc-g">{gauge(r['prob'])}</div>
      <div>
        <div class="pc-pick">{who}{r['pick']}</div>
        <div class="pc-odds"><b>{r['best odds']}</b> at {r['book']}</div>
        {f'<div class="pc-sub">{sub}</div>' if sub else ''}
        <div>{good}{warns}</div>
      </div>
    </div>
    {bars_html(r)}
    {history_chart(r)}
    {books_html(r)}""")


SHOW_COLS = ["game", "time", "market", "player/team", "pick", "prob", "best odds", "book",
             "ev", "books", "agreement", "move", "recent", "alerts"]
COLS = {
    "prob": st.column_config.ProgressColumn("Hit %", format="%.1f%%", min_value=0, max_value=100),
    "ev": st.column_config.NumberColumn("EV %", format="%+.1f%%"),
    "books": st.column_config.NumberColumn("Books"),
}


# ---------- parlays ----------
def pk(r):
    return f"{r['event_id']}|{r['market']}|{r['selection']}|{r['side']}|{r['point']}"


def toggle_leg(k, r):
    legs = st.session_state.setdefault("parlay", {})
    if k in legs:
        del legs[k]
    else:
        legs[k] = r


def american(dec):
    return f"+{round((dec - 1) * 100)}" if dec >= 2 else f"{round(-100 / (dec - 1))}"


def parlay_math(legs):
    prob = 1.0
    for l in legs:
        prob *= l["prob"] / 100
    common = set.intersection(*[set(l.get("prices", {})) for l in legs]) if legs else set()
    best_book, best_dec = None, None
    for b in common:  # a parlay has to be placed at ONE book
        d = 1.0
        for l in legs:
            d *= decimal(l["prices"][b])
        if best_dec is None or d > best_dec:
            best_book, best_dec = b, d
    return prob, best_book, best_dec


def conflict(a, b):
    """True if two legs can never both win."""
    if a["event_id"] != b["event_id"] or a["market"] != b["market"]:
        return False
    if a["market"] == "Moneyline":
        return a["side"] != b["side"]
    if a["market"] == "Spread":
        return a["side"] != b["side"] and (a["point"] or 0) + (b["point"] or 0) <= 0
    if a["selection"] != b["selection"] or a["side"] == b["side"]:
        return False
    over, under = (a, b) if a["side"] == "Over" else (b, a)
    return over["point"] is not None and under["point"] is not None and over["point"] >= under["point"]


def auto_parlay(rows, n, by):
    chosen, games = [], set()
    pool = [r for r in rows if not r["alerts"] and (by == "prob" or r["ev"] > 0)]
    for r in sorted(pool, key=lambda r: r[by], reverse=True):
        if r["event_id"] in games:  # one leg per game keeps legs independent
            continue
        chosen.append(r)
        games.add(r["event_id"])
        if len(chosen) == n:
            break
    st.session_state.parlay = {pk(r): r for r in chosen}


LEGEND = """
**The gauge** — the chance this pick wins. It's the *fair* probability: every sportsbook's odds
with their built-in cut removed, then averaged (sharp books like Pinnacle count extra). Source: The Odds API.

**Best odds** — the best price any sportsbook is offering at exactly this line, and which book.

**The bars**
- **Hit chance** — same number as the gauge.
- **Edge vs fair** — how much the best price pays above fair odds, compared against the *other* books.
  +5% means you'd win about $5 per $100 bet over the long run. Center of the bar = 0.
- **Book agreement** — how close the books are to each other. High = within 3 points, Medium = within 6, Low = further apart (less certain).
- **Market depth** — how many books price this bet. More books = more reliable fair odds.
- **Recent form** — how often this pick would have won in the last 10 games (ESPN box scores).
- **Line movement** — how the fair chance has moved since your first scan of this game. Center = no change.
- **Risk check** — full when nothing's flagged. Drops for injury (ESPN), bad weather (Open-Meteo),
  back-to-back games (ESPN schedule) or the market moving against the pick.

**The chart** — the real results of the last 10 games, oldest to newest. The dashed yellow line is the betting line;
green bars would have won, red would have lost.

**See every book's price** — each sportsbook's actual odds so you can check them against your sportsbook app.
"""


def show(picks, highlight, tab):
    legs = st.session_state.setdefault("parlay", {})
    for r in picks[:8]:
        k = pk(r)
        with st.container(border=True):
            st.markdown(card(r, highlight), unsafe_allow_html=True)
            st.button("✓ In parlay" if k in legs else "➕ Add to parlay", key=f"{tab}_{k}",
                      on_click=toggle_leg, args=(k, r), type="primary" if k in legs else "secondary")
    if len(picks) > 8:
        st.caption(f"{len(picks) - 8} more:")
        st.dataframe([{k: r.get(k, "") for k in SHOW_COLS} for r in picks[8:]],
                     column_config=COLS, hide_index=True, width="stretch")


def parlay_tab(rows, n_games):
    legs = list(st.session_state.get("parlay", {}).values())
    st.caption("Add picks with ➕ on any card, or let the app build one. Each leg's chance comes "
               "from the fair odds; the payout is priced at a single book that offers every leg.")
    c1, c2, c3 = st.columns([2, 1, 1])
    n = c1.slider("Legs", 2, 6, 3, help="Auto-build uses one leg per game so legs stay "
                  f"independent, so it can use at most {n_games} (games scanned).")
    c2.button("⚡ Best value", on_click=auto_parlay, args=(rows, n, "ev"), width="stretch")
    c3.button("🛡️ Safest", on_click=auto_parlay, args=(rows, n, "prob"), width="stretch")
    legs = list(st.session_state.get("parlay", {}).values())
    if not legs:
        st.info("No legs yet.")
        return

    prob, book, dec = parlay_math(legs)
    g, m = st.columns([1.1, 1])
    with g:
        st.markdown(H(f'<div style="text-align:center">{gauge(prob * 100, width=300, sub=f"{len(legs)}-leg parlay hits", big=True)}</div>'),
                    unsafe_allow_html=True)
        st.markdown(H(f'<div class="bigodds">Fair odds <b>{american(1 / prob) if prob > 0 else "—"}</b></div>'),
                    unsafe_allow_html=True)
    with m:
        if book:
            ev = prob * dec - 1
            st.metric(f"Best price ({book})", american(dec))
            st.metric("$10 pays", f"${10 * dec:,.2f}")
            st.metric("Edge", f"{ev:+.1%}", help="Fair chance × payout − 1. Positive = good price.")
        else:
            st.warning("No single sportsbook offers all of these legs at these lines, so there's "
                       "no real price for this parlay.")
    warn = []
    for i, a in enumerate(legs):
        for b in legs[i + 1:]:
            if conflict(a, b):
                warn.append(f"{a['player/team']} {a['pick']} and {b['player/team']} {b['pick']} "
                            "can't both win.")
    same = len(legs) - len({l["event_id"] for l in legs})
    if same:
        warn.append("Some legs are from the same game. Those results are linked, so the real chance "
                    "can be higher or lower than shown, and books price same-game parlays differently.")
    if any(l["alerts"] for l in legs):
        warn.append("At least one leg has an alert (injury, weather, rest or books disagreeing).")
    for w in warn:
        st.warning(w)
    st.markdown("**Legs**")
    for l in legs:
        a, b = st.columns([5, 1])
        a.markdown(H(f'<div class="leg"><div><b>{l["player/team"]}</b> {l["pick"] if not l["pick"].startswith(l["player/team"]) else l["pick"][len(l["player/team"]):]} '
                     f'<span>· {l["market"]} · {l["game"]}</span></div><div><b>{l["prob"]:.0f}%</b></div></div>'),
                   unsafe_allow_html=True)
        b.button("✕", key=f"rm_{pk(l)}", on_click=toggle_leg, args=(pk(l), l))
    st.button("Clear parlay", on_click=lambda: st.session_state.update(parlay={}))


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

st.markdown(H("""<div class="hero"><h1><span class="emo">🎯</span> <span class="grad">Props AI</span></h1>
<p>Fair odds from a sharp-weighted, no-vig consensus of sportsbooks and exchanges — checked against
injuries, weather, rest, line movement, recent form and live web research.</p></div>"""),
            unsafe_allow_html=True)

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

tiles = [("Games scanned", len(games), ""), ("Value bets", len(value), "#4ade80"),
         ("Best edge", f"+{value[0]['ev']}%" if value else "—", "#4ade80"),
         ("API credits left", res["credits"] or "—", "")]
st.markdown(H('<div class="tiles">' + "".join(
    f'<div class="tile"><div class="tl">{a}</div><div class="tv" style="color:{c or "#f8fafc"}">{b}</div></div>'
    for a, b, c in tiles) + "</div>"), unsafe_allow_html=True)
if res["stale"]:
    st.caption(f"Dropped {res['stale']} stale price(s) older than {stale_min} min.")

t1, t2, tp, t3, t4, t5, t6 = st.tabs(["💰 Value bets", "🎯 Most likely", "🎰 Parlay builder",
                                      "🤖 AI breakdown", "🏟️ Game info", "🩹 Injuries & news",
                                      "📈 Track record"])

with t1:
    st.caption(f"Priced better than fair odds at one book. This is where long-run profit comes from. "
               f"Odds pulled {res.get('pulled', '')}.")
    with st.expander("ℹ️ What every number means"):
        st.markdown(LEGEND)
    if not value:
        st.info("No bets cleared the edge threshold. That's a valid result — no forced picks.")
    show(value, "ev", "v")

with t2:
    st.caption(f"Highest chance to hit. Usually heavy favorites — often no edge at these prices. "
               f"Odds pulled {res.get('pulled', '')}.")
    with st.expander("ℹ️ What every number means"):
        st.markdown(LEGEND)
    if not likely:
        st.info("Nothing cleared the probability threshold.")
    show(likely, "prob", "l")

with tp:
    parlay_tab([r for r in res["rows"] if not (hide_flagged and r["alerts"])], len(games))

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
