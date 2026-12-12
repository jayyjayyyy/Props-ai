import requests
import streamlit as st
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types

st.set_page_config(page_title="Props AI", page_icon="🎯", layout="wide")

ODDS_KEY = st.secrets["ODDS_API_KEY"]      # free at the-odds-api.com
GEMINI_KEY = st.secrets["GEMINI_API_KEY"]  # free at aistudio.google.com

BASE = "https://api.the-odds-api.com/v4/sports"
ESPN = "https://site.api.espn.com/apis/site/v2/sports"
LOCAL_TZ = ZoneInfo("America/New_York")
MIN_BOOKS = 3

SPORTS = {
    "NFL": ("americanfootball_nfl", "football/nfl",
            ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"]),
    "NBA": ("basketball_nba", "basketball/nba",
            ["player_points", "player_rebounds", "player_assists", "player_threes"]),
    "MLB": ("baseball_mlb", "baseball/mlb",
            ["batter_hits", "pitcher_strikeouts", "batter_total_bases"]),
    "NHL": ("icehockey_nhl", "hockey/nhl", []),  # moneylines only
}
OUTDOOR_SPORTS = {"NFL", "MLB"}   # weather matters
B2B_SPORTS = {"NBA", "NHL"}       # back-to-backs matter

MARKET_NAMES = {
    "h2h": "Moneyline", "spreads": "Spread", "totals": "Game Total",
    "player_pass_yds": "Pass Yds", "player_rush_yds": "Rush Yds",
    "player_reception_yds": "Rec Yds", "player_anytime_td": "Anytime TD",
    "player_points": "Points", "player_rebounds": "Rebounds",
    "player_assists": "Assists", "player_threes": "3PM",
    "batter_hits": "Hits", "pitcher_strikeouts": "Strikeouts",
    "batter_total_bases": "Total Bases",
}
# Markets that wind / rain push down
WEATHER_MARKETS = {"Game Total", "Pass Yds", "Rec Yds", "Hits", "Total Bases"}

# Sharp books set the most accurate lines, so they count more in the consensus.
BOOK_WEIGHT = {"pinnacle": 3.0, "betonlineag": 1.5, "lowvig": 1.5}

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
  .pick-card .tag {display: inline-block; padding: 2px 8px; border-radius: 999px;
      font-size: 0.8rem; font-weight: 600; margin-right: 6px;}
  .ev {background: rgba(34,197,94,0.18); color: #16a34a;}
  .pr {background: rgba(59,130,246,0.18); color: #2563eb;}
  .warn {background: rgba(245,158,11,0.18); color: #d97706;}
</style>
""", unsafe_allow_html=True)


# ---------- helpers ----------
def implied(odds):
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def decimal(odds):
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def fmt_odds(odds):
    return f"+{odds}" if odds > 0 else str(odds)


def tkey(name):
    """Team match key. The Odds API and ESPN spell some teams differently
    ('Los Angeles Clippers' vs 'LA Clippers'), so match on the nickname."""
    w = name.lower().replace(".", "").split()
    if not w:
        return ""
    return " ".join(w[-2:]) if w[-1] == "sox" else w[-1]


@st.cache_data(ttl=300, show_spinner=False)
def get(url, **params):
    """Cached for 5 minutes so re-runs don't burn API credits."""
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json(), r.headers.get("x-requests-remaining")


# ---------- odds ----------
def analyze(event):
    """For every side: weighted no-vig fair probability across books, best price, and EV."""
    sides = defaultdict(lambda: {"probs": [], "best": None, "book": ""})
    for bk in event.get("bookmakers", []):
        w = BOOK_WEIGHT.get(bk["key"], 1.0)
        for m in bk["markets"]:
            groups = defaultdict(list)
            for o in m["outcomes"]:
                pt = o.get("point")
                # Spread sides carry opposite points (-3.5 / +3.5); pair them by size.
                gpt = abs(pt) if (m["key"] == "spreads" and pt is not None) else pt
                groups[(o.get("description", ""), gpt)].append(o)
            for (desc, _), outs in groups.items():
                if len(outs) != 2:
                    continue
                ps = [implied(o["price"]) for o in outs]
                tot = sum(ps)
                for o, p in zip(outs, ps):
                    s = sides[(m["key"], desc, o["name"], o.get("point"))]
                    s["probs"].append((p / tot, w))
                    if s["best"] is None or o["price"] > s["best"]:
                        s["best"], s["book"] = o["price"], bk["title"]

    rows = []
    for (mk, desc, name, pt), s in sides.items():
        if len(s["probs"]) < MIN_BOOKS:
            continue
        fair = sum(p * w for p, w in s["probs"]) / sum(w for _, w in s["probs"])
        raw = [p for p, _ in s["probs"]]
        rows.append({
            "market": MARKET_NAMES.get(mk, mk),
            "player/team": desc or name,
            "pick": f"{name} {'' if pt is None else (f'+{pt}' if mk == 'spreads' and pt > 0 else pt)}".strip(),
            "prob": round(fair * 100, 1),
            "best odds": fmt_odds(s["best"]),
            "book": s["book"],
            "ev": round((fair * decimal(s["best"]) - 1) * 100, 1),
            "books": len(raw),
            "agreement": "High" if max(raw) - min(raw) < 0.03 else
                         "Medium" if max(raw) - min(raw) < 0.06 else "Low",
        })
    return rows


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
    """Venue, indoor/outdoor, records, probable pitchers, weather, back-to-backs."""
    ctx = {}
    for g in games:
        local = g["_start"].astimezone(LOCAL_TZ)
        keys = {tkey(g["home_team"]), tkey(g["away_team"])}
        info = {"venue": "", "indoor": None, "records": {}, "probables": {},
                "weather": None, "b2b": [], "espn_weather": ""}
        for e in espn_day(espn_path, local.strftime("%Y%m%d")):
            comp = (e.get("competitions") or [{}])[0]
            comps = comp.get("competitors", [])
            if {tkey(c["team"]["displayName"]) for c in comps} != keys:
                continue
            v = comp.get("venue", {})
            info["venue"] = v.get("fullName", "")
            info["indoor"] = v.get("indoor")
            city = v.get("address", {}).get("city", "")
            for c in comps:
                nm = c["team"]["displayName"]
                if c.get("records"):
                    info["records"][nm] = c["records"][0].get("summary", "")
                if c.get("probables"):
                    info["probables"][nm] = c["probables"][0].get("athlete", {}).get("displayName", "")
            info["espn_weather"] = (e.get("weather") or {}).get("displayValue", "")
            if sport in OUTDOOR_SPORTS and info["indoor"] is False and city:
                info["weather"] = weather(city, g["_start"].isoformat())
            break
        if sport in B2B_SPORTS:
            prev = (local - timedelta(days=1)).strftime("%Y%m%d")
            played = {tkey(c["team"]["displayName"]) for e in espn_day(espn_path, prev)
                      for c in (e.get("competitions") or [{}])[0].get("competitors", [])}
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


def add_flags(rows, inj, ctx, game_by_label):
    status = {i["player"].lower(): i["status"] for i in inj}
    for r in rows:
        flags = []
        who = r["player/team"]
        s = status.get(who.lower())
        if s and s.lower() not in ("active", "probable"):
            flags.append(f"🩹 {s}")
        g = game_by_label[r["game"]]
        c = ctx.get(g["id"], {})
        w = c.get("weather")
        if w and r["market"] in WEATHER_MARKETS and r["pick"].startswith("Over"):  # bad weather hurts Overs
            if max(w["wind_mph"], w["gust_mph"] * 0.7) >= 15:
                flags.append(f"🌬️ Wind {w['wind_mph']} mph")
            if (w["rain_pct"] or 0) >= 60:
                flags.append(f"🌧️ Rain {w['rain_pct']}%")
            if r["sport"] == "NFL" and w["temp_f"] <= 25:
                flags.append(f"🥶 {w['temp_f']}°F")
        tired = c.get("b2b", [])
        if tired and (r["market"] == "Game Total" or tkey(who) in {tkey(t) for t in tired}):
            flags.append("😴 Back-to-back: " + ", ".join(t.split()[-1] for t in tired))
        r["alerts"] = " · ".join(flags)
    return rows


def scan(sport, max_games, sharp):
    key, espn, prop_markets = SPORTS[sport]
    regions = "us,eu" if sharp else "us"  # eu region adds Pinnacle
    markets = "h2h" if sport == "NHL" else "h2h,spreads,totals"
    games, credits = get(f"{BASE}/{key}/odds", apiKey=ODDS_KEY, regions=regions,
                         markets=markets, oddsFormat="american")

    now = datetime.now(timezone.utc)
    upcoming = []
    for g in games:  # skip games already in progress - live odds move too fast
        start = datetime.fromisoformat(g["commence_time"].replace("Z", "+00:00"))
        if start > now:
            g["_start"] = start
            upcoming.append(g)
    upcoming.sort(key=lambda g: g["_start"])
    upcoming = upcoming[:max_games]

    rows, by_label = [], {}
    for g in upcoming:
        label = f"{g['away_team']} @ {g['home_team']}"
        by_label[label] = g
        when = g["_start"].astimezone(LOCAL_TZ).strftime("%a %-I:%M %p")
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
            for r in analyze(ev):
                rows.append({"game": label, "time": when, "sport": sport, **r})

    team_keys = tuple(sorted({tkey(t) for g in upcoming for t in (g["home_team"], g["away_team"])}))
    inj = injuries(espn, team_keys)
    ctx = game_context(sport, espn, upcoming)
    players = {r["player/team"] for r in rows if r["market"] not in ("Moneyline", "Spread", "Game Total")}
    words = tuple(sorted({t.split()[-1] for g in upcoming for t in (g["home_team"], g["away_team"])}
                         | {p.split()[-1] for p in players if len(p.split()[-1]) > 3}))
    headlines = news(espn, words)
    add_flags(rows, inj, ctx, by_label)
    return upcoming, rows, inj, credits, ctx, headlines


def ai_breakdown(sport, value, likely, inj, ctx_text, headlines):
    slim = lambda rs: [{k: r[k] for k in ("game", "market", "player/team", "pick", "prob",
                                          "best odds", "ev", "agreement", "alerts")} for r in rs[:20]]
    prompt = (
        f"You are a careful {sport} betting analyst. Today is {datetime.now(LOCAL_TZ):%B %d, %Y}.\n"
        "Below are picks from sportsbook data. 'prob' is the no-vig fair probability (%) from a "
        "sharp-weighted consensus of books; 'ev' is expected value (%) at the best available price; "
        "'alerts' are automatic flags (injury, weather, back-to-back).\n"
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


def describe(g, c):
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
    warn = f'<div style="margin-top:6px"><span class="tag warn">{r["alerts"]}</span></div>' if r.get("alerts") else ""
    who = "" if r["pick"].startswith(r["player/team"]) else f"{r['player/team']} — "
    return f"""
    <div class="pick-card">
      <div class="top">{r['game']} · {r['time']} · {r['market']}</div>
      <div class="main">{who}{r['pick']} <span style="opacity:.7">{r['best odds']}</span></div>
      {tag}<span style="font-size:.8rem;opacity:.7">at {r['book']} · {r['books']} books · {r['agreement']} agreement</span>
      {warn}
    </div>"""


COLS = {
    "prob": st.column_config.ProgressColumn("Hit %", format="%.1f%%", min_value=0, max_value=100),
    "ev": st.column_config.NumberColumn("EV %", format="%+.1f%%"),
    "books": st.column_config.NumberColumn("Books"),
    "sport": None,
}


def show(picks, highlight):
    for r in picks[:6]:
        st.markdown(card(r, highlight), unsafe_allow_html=True)
    if len(picks) > 6:
        st.dataframe(picks, column_config=COLS, hide_index=True, width="stretch")


# ---------- UI ----------
with st.sidebar:
    st.header("Settings")
    sport = st.selectbox("Sport", list(SPORTS))
    max_games = st.slider("Games to scan", 1, 8, 3, help="Fewer games = fewer API credits used")
    min_prob = st.slider("Min hit probability (%)", 50, 85, 65)
    min_ev = st.slider("Min edge / EV (%)", 0.0, 10.0, 1.5, 0.5)
    sharp = st.toggle("Include Pinnacle (sharpest odds)", value=True,
                      help="Most accurate line in the market. Costs 2x credits per scan.")
    hide_flagged = st.toggle("Hide picks with alerts", value=False,
                             help="Drop picks flagged for injury, weather or back-to-back")
    go = st.button("🔍 Find picks", type="primary", width="stretch")

st.title("🎯 Props AI")
st.caption("Fair odds from a sharp-weighted, no-vig consensus of sportsbooks, checked against "
           "injuries, weather, rest, news and live web research.")

if go:
    with st.spinner("Pulling odds, injuries, weather and news…"):
        try:
            st.session_state.res = (sport, *scan(sport, max_games, sharp))
            st.session_state.pop("ai", None)
        except requests.HTTPError as e:
            st.error(f"Odds API error: {e}. Check your key or remaining credits.")
            st.stop()

if "res" not in st.session_state:
    st.info("Pick a sport in the sidebar and tap **Find picks**.")
    st.stop()

sport_r, games, rows, inj, credits, ctx, headlines = st.session_state.res
if not games:
    st.warning("No upcoming games found.")
    st.stop()

pool = [r for r in rows if not (hide_flagged and r["alerts"])]
value = sorted([r for r in pool if r["ev"] >= min_ev], key=lambda r: -r["ev"])
likely = sorted([r for r in pool if r["prob"] >= min_prob], key=lambda r: -r["prob"])

c1, c2, c3, c4 = st.columns(4)
c1.metric("Games scanned", len(games))
c2.metric("Value bets", len(value))
c3.metric("Best edge", f"+{value[0]['ev']}%" if value else "—")
c4.metric("API credits left", credits or "—")

t1, t2, t3, t4, t5 = st.tabs(["💰 Value bets", "🎯 Most likely", "🤖 AI breakdown",
                              "🏟️ Game info", "🩹 Injuries & news"])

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
        ctx_text = {f"{g['away_team']} @ {g['home_team']}": describe(g, ctx.get(g["id"], {}))
                    for g in games}
        with st.spinner("Researching picks…"):
            try:
                st.session_state.ai = ai_breakdown(sport_r, value, likely, inj, ctx_text, headlines)
            except Exception as e:
                st.error(f"Gemini error: {e}")
    if "ai" in st.session_state:
        st.markdown(st.session_state.ai)

with t4:
    for g in games:
        with st.expander(f"{g['away_team']} @ {g['home_team']} · "
                         f"{g['_start'].astimezone(LOCAL_TZ):%a %-I:%M %p}", expanded=True):
            bits = describe(g, ctx.get(g["id"], {}))
            st.markdown("\n\n".join(bits) if bits else "No extra info from ESPN for this game.")

with t5:
    st.subheader("Injuries")
    if inj:
        st.dataframe(inj, hide_index=True, width="stretch")
    else:
        st.info("No injuries listed for these teams (or ESPN didn't respond).")
    st.subheader("Latest news")
    if headlines:
        for h in headlines:
            link = f" [→]({h['link']})" if h["link"] else ""
            st.markdown(f"**{h['headline']}**{link}  \n{h['summary']}  \n"
                        f"<span style='opacity:.6;font-size:.8rem'>{h['published']}</span>",
                        unsafe_allow_html=True)
    else:
        st.info("No recent headlines about these teams or players.")

st.divider()
st.caption("Estimates only, not guarantees. Bet responsibly. 1-800-GAMBLER.")
