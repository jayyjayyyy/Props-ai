import requests
import streamlit as st
from collections import defaultdict
from google import genai

ODDS_KEY = st.secrets["ODDS_API_KEY"]      # free at the-odds-api.com
GEMINI_KEY = st.secrets["GEMINI_API_KEY"]  # free at aistudio.google.com

SPORTS = {
    "NFL": ("americanfootball_nfl", "football/nfl",
            ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"]),
    "NBA": ("basketball_nba", "basketball/nba",
            ["player_points", "player_rebounds", "player_assists", "player_threes"]),
    "MLB": ("baseball_mlb", "baseball/mlb",
            ["batter_hits", "pitcher_strikeouts", "batter_total_bases"]),
    "NHL": ("icehockey_nhl", "hockey/nhl", []),  # moneylines only
}
BASE = "https://api.the-odds-api.com/v4/sports"


def implied(odds):
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def get(url, **params):
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def consensus(event, bookmakers_key="bookmakers"):
    """Average no-vig probability for each side across sportsbooks."""
    probs = defaultdict(list)
    for bk in event.get(bookmakers_key, []):
        for m in bk["markets"]:
            groups = defaultdict(list)
            for o in m["outcomes"]:
                groups[(o.get("description", ""), o.get("point"))].append(o)
            for (desc, pt), outs in groups.items():
                if len(outs) != 2:
                    continue
                ps = [implied(o["price"]) for o in outs]
                tot = sum(ps)
                for o, p in zip(outs, ps):
                    probs[(m["key"], desc, o["name"], o.get("point"))].append(p / tot)
    return {k: sum(v) / len(v) for k, v in probs.items() if len(v) >= 3}


def injuries(espn_path):
    try:
        data = get(f"https://site.api.espn.com/apis/site/v2/sports/{espn_path}/injuries")
        out = []
        for team in data.get("injuries", []):
            for i in team.get("injuries", []):
                out.append(f'{team["displayName"]}: {i["athlete"]["displayName"]} - {i["status"]}')
        return out
    except Exception:
        return []


st.title("Props AI")
sport = st.selectbox("Sport", list(SPORTS))
min_prob = st.slider("Minimum hit probability", 0.55, 0.80, 0.65)
max_games = st.slider("Games to scan (saves free API credits)", 1, 6, 3)

if st.button("Find picks"):
    key, espn, prop_markets = SPORTS[sport]
    markets = "h2h" if sport == "NHL" else "h2h,spreads,totals"
    games = get(f"{BASE}/{key}/odds", apiKey=ODDS_KEY, regions="us",
                markets=markets, oddsFormat="american")[:max_games]
    if not games:
        st.warning("No games found.")
        st.stop()

    picks = []
    for g in games:
        events = [g]
        if prop_markets:
            try:
                events.append(get(f"{BASE}/{key}/events/{g['id']}/odds", apiKey=ODDS_KEY,
                                  regions="us", markets=",".join(prop_markets),
                                  oddsFormat="american"))
            except Exception:
                pass
        for ev in events:
            for (mk, desc, name, pt), p in consensus(ev).items():
                if p >= min_prob:
                    picks.append({"game": f"{g['away_team']} @ {g['home_team']}",
                                  "market": mk, "player/team": desc or name,
                                  "pick": f"{name} {pt if pt is not None else ''}".strip(),
                                  "prob": round(p, 3)})

    if not picks:
        st.info("Nothing cleared the threshold. That is a valid result - no forced picks.")
        st.stop()

    picks.sort(key=lambda x: -x["prob"])
    st.dataframe(picks)

    prompt = (
        f"You are a sports betting analyst. Below are {sport} picks whose no-vig consensus "
        f"probability across sportsbooks is at least {min_prob:.0%}, plus current injuries.\n"
        "For each pick: check injuries/lineup risk, opponent defense, head-to-head and recent "
        "form using what you know, and flag possible hedges. Drop any pick injuries make "
        "unreliable. Be honest that these are estimates, not guarantees. Keep it concise.\n\n"
        f"PICKS: {picks[:40]}\n\nINJURIES: {injuries(espn)[:80]}"
    )
    client = genai.Client(api_key=GEMINI_KEY)
    resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    st.markdown(resp.text)
    st.caption("Estimates only. Bet responsibly. 1-800-GAMBLER.")
