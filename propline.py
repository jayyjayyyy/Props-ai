"""PropLine trial: does a second, faster odds feed find good prices the main feed misses?

Paper only. jobs/propline_trial.py asks PropLine for each sport every couple of minutes in the
last 45 minutes before games, puts the answer in The Odds API's shape, and runs it through the same
core.analyze and price_first.edge the app uses, so the two feeds are judged by one rule. Nothing
here changes a pick, a price, a stake or an alert.

Fixed on Dec 29 2026, before the first poll: price_first's rule, main lines only, the price the
first time a line qualified inside ALERT_MIN minutes. One bet per player and market.
Pure: no network, no database.
"""
import credit_pace
import game_rules
import price_first
import pricing
from names import player_key

STATE_KEY = "propline_trial_v1"
TRIAL_DAYS = 14          # stops by itself this long after the first poll
DAY_CAP = 900            # requests a day; the free plan allows 1,000
MAX_FINDS = 2000
SPORTS = {"NBA": "basketball_nba", "NFL": "americanfootball_nfl", "NHL": "icehockey_nhl"}

# PropLine's key (or an alias of it) -> (the main feed's key, its title).
BOOKS = {
    "draftkings": ("draftkings", "DraftKings"), "fanduel": ("fanduel", "FanDuel"),
    "betmgm": ("betmgm", "BetMGM"), "fanatics": ("fanatics", "Fanatics"),
    "caesars": ("williamhill_us", "Caesars"), "williamhill_us": ("williamhill_us", "Caesars"),
    "thescorebet": ("espnbet", "theScore Bet"), "thescore": ("espnbet", "theScore Bet"),
    "espnbet": ("espnbet", "theScore Bet"), "ballybet": ("ballybet", "Bally Bet"),
    "betrivers": ("betrivers", "BetRivers"), "hardrock": ("hardrockbet", "Hard Rock Bet"),
    "hardrockbet": ("hardrockbet", "Hard Rock Bet"), "bovada": ("bovada", "Bovada"),
    "betonlineag": ("betonlineag", "BetOnline.ag"), "lowvig": ("lowvig", "LowVig.ag"),
    "pinnacle": ("pinnacle", "Pinnacle"), "novig": ("novig", "Novig"),
    "prophetx": ("prophetx", "ProphetX"), "circa": ("circasports", "Circa Sports"),
    "circasports": ("circasports", "Circa Sports"), "underdog": ("underdog", "Underdog"),
}
ASK_FOR = ("draftkings", "fanduel", "betmgm", "fanatics", "ballybet", "thescorebet", "betrivers",
           "hardrock", "bovada", "betonlineag", "lowvig", "pinnacle", "novig", "prophetx", "underdog")


def _dicts(x):
    return [i for i in x if isinstance(i, dict)] if isinstance(x, list) else []


def to_odds_api(ev, event_id):
    """One PropLine game in The Odds API's shape, under the main feed's id. Drops markets a book has
    pulled (their prices are the last ones shown, not live) and alternate lines."""
    books = {}
    for b in _dicts(ev.get("bookmakers")):
        name = BOOKS.get(str(b.get("key") or "").lower())
        if not name or name[0] in books:
            continue
        markets = {}
        for m in _dicts(b.get("markets")):
            if not m.get("key") or m.get("suspended_at") or m.get("line_type") not in (None, "main"):
                continue
            outs = [{k: o[k] for k in ("name", "description", "price", "point", "link") if o.get(k) is not None}
                    for o in _dicts(m.get("outcomes")) if not o.get("suspended_at")]
            if not outs:
                continue
            # They may list a market once per player; the app expects one with every player in it.
            got = markets.setdefault(m["key"], {"key": m["key"], "last_update": m.get("last_update"), "outcomes": []})
            got["outcomes"] += outs
            if str(m.get("last_update") or "") < str(got["last_update"] or ""):
                got["last_update"] = m.get("last_update")       # as old as its oldest player
        if markets:
            books[name[0]] = {"key": name[0], "title": name[1], "markets": list(markets.values())}
    return {"id": event_id, "home_team": ev.get("home_team"), "away_team": ev.get("away_team"),
            "commence_time": ev.get("commence_time"), "bookmakers": list(books.values())}


def match(ev, events):
    """The main feed's game for a PropLine one: both teams, and starts within 3 hours. None if unsure."""
    start = pricing.instant(ev.get("commence_time"))
    if start is None or not ev.get("home_team") or not ev.get("away_team"):
        return None
    hits = [e for e in _dicts(events)
            if game_rules.same_team(e.get("home_team") or "", ev["home_team"])
            and game_rules.same_team(e.get("away_team") or "", ev["away_team"])
            and (t := pricing.instant(e.get("commence_time"))) is not None
            and abs((t - start).total_seconds()) <= 3 * 3600]
    return hits[0] if len(hits) == 1 else None


def clean_state(raw, now):
    s = credit_pace.as_dict(raw) or {}
    day = now.strftime("%Y-%m-%d")
    used = s.get("used") if isinstance(s.get("used"), dict) and s["used"].get("day") == day else {"day": day, "n": 0}
    return {"v": 1, "since": s.get("since"), "used": used, "polls": int(s.get("polls") or 0),
            "books": s.get("books") if isinstance(s.get("books"), dict) else {},
            "finds": s.get("finds") if isinstance(s.get("finds"), dict) else {}}


def over(state, now):
    since = pricing.instant(state.get("since"))
    return since is not None and (now - since).total_seconds() > TRIAL_DAYS * 86400


def find_key(r):
    return f'{r["event_id"]}|{r["market"]}|{player_key(r["selection"])}'


def record(state, found, sport, now):
    """Add qualifying lines. The first price is never replaced; the latest one is kept beside it."""
    new = 0
    for r in found:
        k, at = find_key(r), now.isoformat(timespec="seconds")
        old = state["finds"].get(k)
        if old:
            old.update(price2=r["price"], book2=r["book"], point2=r["point"], side2=r["side"], at2=at)
            continue
        if len(state["finds"]) >= MAX_FINDS:
            continue
        state["finds"][k] = {"s": sport, "e": r["event_id"], "g": r["game"], "t": r["commence_time"],
                             "m": r["market"], "n": r["selection"], "side": r["side"], "point": r["point"],
                             "price": r["price"], "book": r["book"], "ev": r["ev_price"], "at": at, "ours": None}
        new += 1
    return new


def mark_ours(state, found, now):
    """Note which finds the main feed's saved boards also show, and when it first did."""
    for r in found:
        f = state["finds"].get(find_key(r))
        if f and not f.get("ours") and f["side"] == r["side"]:
            f["ours"] = now.isoformat(timespec="seconds")


def to_grade(state, now):
    """Finds whose game should be graded by now."""
    return {k: f for k, f in state["finds"].items() if not f.get("r")
            and (t := pricing.instant(f.get("t"))) is not None and (now - t).total_seconds() > 3 * 3600}


def grade(state, outcomes, now):
    """Settle finds from the main record's box-score numbers. A player with no number after 4 days
    didn't play (or can't be matched) and is left out as void. Returns how many were settled."""
    actual = {}
    for o in outcomes:
        try:
            actual[f'{o["event_id"]}|{o["market"]}|{player_key(o["selection"])}'] = float(o["actual"])
        except (KeyError, TypeError, ValueError):
            continue
    n = 0
    for k, f in to_grade(state, now).items():
        a = actual.get(k)
        if a is None:
            if (now - pricing.instant(f["t"])).total_seconds() > 4 * 86400:
                f["r"] = "void"
            continue
        gap = (a - float(f["point"])) * (1 if f["side"] == "Over" else -1)
        f["r"] = "win" if gap > 0 else "loss" if gap < 0 else "push"
        n += 1
    return n


def report(state):
    """{"all", "missed"}: price_first reports on every find, and on those the main feed never showed."""
    rows = [{"event_id": f["e"], "market": f["m"], "selection": f["n"], "price": f["price"], "result": f.get("r"),
             "ev_price": f["ev"], "pick_key": k, "ours": f.get("ours")} for k, f in state["finds"].items()]
    return {"found": len(rows), "found_missed": sum(not r["ours"] for r in rows),
            "all": price_first.report(rows), "missed": price_first.report([r for r in rows if not r["ours"]])}
