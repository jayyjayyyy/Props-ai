"""Sample board for layout checks. Off unless DEMO=1 or ?demo=1."""

from datetime import datetime, timedelta, timezone


def _demo_flag(env, query):
    raw = (query or {}).get("demo", "")
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    raw = str(raw or "").strip().lower()
    envf = str((env or {}).get("DEMO", "")).strip().lower()
    return raw, envf


def board_mode(env, query):
    """'' off, 'board' for sample picks, 'empty' for the no-plays screen. Off by default."""
    raw, envf = _demo_flag(env, query)
    if raw == "empty" or (not raw and envf == "empty"):
        return "empty"
    if raw == "forced" or (not raw and envf == "forced"):
        return "forced"  # no PLAY on the board: shows the forced pick of the night
    if raw in ("1", "true", "yes") or envf in ("1", "true", "yes"):
        return "board"
    return ""


def enabled(env, query):
    return board_mode(env, query) == "board"


def slate():
    return {"NBA": (4, None), "NHL": (3, None), "NFL": (1, None)}


def roi_rows():
    return [
        {"sport": "NBA", "market": "Points", "n": 40, "hit": 0.58, "roi": 0.06, "units": 2.4},
        {"sport": "NHL", "market": "Moneyline", "n": 18, "hit": 0.56, "roi": 0.04, "units": 0.7},
        {"sport": "NFL", "market": "Total", "n": 22, "hit": 0.45, "roi": -0.08, "units": -1.8},
    ]


def lean_rows():
    """Sample graded props for the Over/under lean panel: (sport, market, sim Over chance,
    Overs that hit out of 40). The NBA rows lean Under the way the old sim did."""
    out = []
    for sport, market, said, hits, v in (("NBA", "Points", 0.45, 20, None), ("NBA", "Rebounds", 0.44, 19, None),
                                         ("NHL", "Shots on Goal", 0.41, 18, None), ("NFL", "Receptions", 0.47, 15, None),
                                         ("NBA", "Points", 0.49, 20, 2), ("NHL", "Shots on Goal", 0.44, 18, 2)):
        for i in range(40):
            bp = {"_meta_raw_sim_prob": said}
            if v:
                bp["_meta_sim_v"] = v
            out.append({"sport": sport, "market": market, "side": "Over", "result": "win" if i < hits else "loss",
                        "event_id": f"demo-{sport}-{market}-{v}-{i}", "selection": f"Player {i}",
                        "prob_db": 0.5 * (said + hits / 40), "market_prob": hits / 40 + 0.005, "book_probs": bp})
    return out


def calibration():
    labels = ["40%", "50%", "60%", "70%", "80%"]
    predicted = [0.42, 0.51, 0.60, 0.71, 0.79]
    actual = [0.40, 0.53, 0.58, 0.74, 0.76]
    return labels, predicted, actual


def _gates(price="pass"):
    return {
        "Lineup": ("pass", "Active, and the usual minutes are there."),
        "Price": (price, "Model beats the Kalshi ask after the fee." if price == "pass"
                  else "The ask is too short after the fee."),
        "Matchup": ("pass", "Last 5 and last 10 both clear the live line."),
        "Situation": ("pass", "Not just back, and no star teammate is out."),
        "Risk": ("pass", "No injury, rest, or stale-price flag."),
    }


def _row(**extra):
    base = {
        "event_id": "demo-bos-nyk",
        "sport": "NBA",
        "game": "NYK @ BOS",
        "time": "Mon 7:30 PM",
        "market": "Points",
        "selection": "Jayson Tatum",
        "player/team": "Jayson Tatum",
        "team": "Boston Celtics",
        "pick": "Jayson Tatum Over 27.5",
        "side": "Over",
        "point": 27.5,
        "price": -115,
        "prob": 58,
        "ev": 8.4,
        "best odds": "-115",
        "book": "Kalshi",
        "books": 6,
        "agreement": "5 of 6",
        "spread_pp": 1.2,
        "move": "",
        "move_pp": 0,
        "recent": "22, 31, 29, 28, 24",
        "recent_n": 10,
        "recent_rate": 0.7,
        "alerts": "",
        "alt": False,
        "sample": True,
        "verdict": "PLAY",
        "units": 1.5,
        "lean": "Solid play",
        "conviction": 7,
        "edge_pp": 4.0,
        "ev_units": 0.09,
        "worth": "Plus money",
        "true_prob": 58,
        "market_prob": 54,
        "edge_kind": "model",
        "implied": 53.5,
        "tier_units": 1.5,
        "proj": 30.4,
        "risks": [],
        "logo": "https://a.espncdn.com/i/teamlogos/nba/500/bos.png",
        "head": "https://a.espncdn.com/i/headshots/nba/players/full/4065648.png",
        "l10_marks": [1, 1, 0, 1, 1, 0, 1, 1, 1, 0],
        "form": {
            "l10": (0.7, 7, 10),
            "season": (0.62, 28, 45),
            "h2h": (0.67, 2, 3),
        },
        "model": {"prob": 61.0, "n": 45, "kind": "player", "checks": []},
        "sim": {"prob": 60.0, "runs": 10000, "src": "full rosters"},
        # newest first; matches l10_marks (oldest first) and recent: 7 of 10, 3 of the last 5
        "recent_games": [("Points", [("MIA", 22), ("PHI", 31), ("MIL", 29), ("DET", 28),
                                     ("NYK", 24), ("CLE", 30), ("ORL", 33), ("ATL", 19),
                                     ("CHI", 30), ("TOR", 29)])],
        "book_lines": [],
        "gates": _gates(),
        "kalshi": {
            "ticker": "KXNBAPTS-26DEC14BOSNYK-BOSTATUM27",
            "action": "YES",
            "ask_cents": 52,
            "depth": 80,
            "thin": True,
        },
        "profile_checks": [
            {"status": "pass", "label": "Model", "detail": "58% beats a 53% ask after fees"},
            {"status": "pass", "label": "Last 5", "detail": "3 of 5 over 27.5"},
            {"status": "pass", "label": "Last 10", "detail": "7 of 10"},
            {"status": "pass", "label": "Season", "detail": "28 of 45"},
            {"status": "pass", "label": "Defense", "detail": "Knicks are not a top-10 defense vs forwards"},
        ],
        "_corr": True,
    }
    base.update(extra)
    return base


def sample_rows():
    points = _row()
    moneyline = _row()
    moneyline.update({
        "market": "Moneyline",
        "selection": "Boston Celtics",
        "player/team": "Boston Celtics",
        "pick": "Boston Celtics",
        "side": "Boston Celtics",
        "point": None,
        "price": -150,
        "prob": 61,
        "ev": 1.7,
        "best odds": "-150",
        "agreement": "4 of 5",
        "books": 5,
        "proj": None,
        "recent": "W, W, L, W, W",
        "recent_n": 5,
        "recent_rate": 0.8,
        "l10_marks": [1, 0, 1, 1, 0],
        "form": {},
        "recent_games": [],
        "units": 1,
        "edge_pp": 3.0,
        "ev_units": 0.03,
        "tier_units": 1,
        "implied": 60,
        "market_prob": 58,
        "true_prob": 61,
        "_corr": False,
        "head": "",
        "gates": _gates(),
        "kalshi": {
            "ticker": "KXNBAGAME-26DEC14BOSNYK-NYK",
            "action": "NO",
            "team": "New York Knicks",
            "ask_cents": 58,
            "depth": 420,
            "thin": False,
        },
        "profile_checks": [
            {"status": "pass", "label": "Model", "detail": "61% beats the NO ask"},
            {"status": "fail", "label": "Defense", "detail": "Knicks rank top 10 vs this side", "blocks": True},
            {"status": "pass", "label": "Season", "detail": "Home favorites have held"},
        ],
    })
    return [points, moneyline]


def game(mode="board"):
    when = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(microsecond=0).isoformat()
    rows = sample_rows()
    if mode == "forced":
        # Nothing clears every check: the Price gate is short on the play, so
        # the game view has to fall back to the forced pick of the night.
        for r in rows:
            if r.get("verdict") == "PLAY":
                r["verdict"] = "NO"
                r["gates"] = {**(r.get("gates") or {}), "Price": ("fail", "+1.9% EV — needs -105 or better")}
    return {
        "id": "demo-bos-nyk",
        "sport": "NBA",
        "rows": rows,
        "game": {
            "id": "demo-bos-nyk",
            "home_team": "Boston Celtics",
            "away_team": "New York Knicks",
            "commence_time": when,
        },
        "ctx": {
            "demo-bos-nyk": {
                "listed": "7:30 PM ET",
                "color": {"celtics": "007A33", "knicks": "006BB6"},
                "logo": {
                    "celtics": "https://a.espncdn.com/i/teamlogos/nba/500/bos.png",
                    "knicks": "https://a.espncdn.com/i/teamlogos/nba/500/ny.png",
                },
            }
        },
        "pulled": when,
        "credits": 0,
        "openers": when,
        "inj": [],
        "sample": True,
    }


def night_rows():
    """A multi-league slate for the 5-leg parlay demo: eight games, one or two
    legs each, priced at the same three books so one book carries every leg."""
    books = {"FanDuel": -118, "DraftKings": -115, "BetMGM": -120}
    # Chances stay within a few points of the books, as the shipped guard keeps them. PLAY:
    # every check and +2.5% EV at its price; HIGH: 60%+ but the price is too steep; NO: neither.
    spec = [("NBA", "demo-bos-nyk", "Jayson Tatum", "Points", "Over 27.5", 27.5, 58, "PLAY", -118),
            ("NBA", "demo-lal-den", "Nikola Jokic", "Rebounds", "Over 11.5", 11.5, 61, "HIGH", -165),
            ("NHL", "demo-bos-tor", "Auston Matthews", "Shots on Goal", "Over 3.5", 3.5, 60, "HIGH", -155),
            ("NHL", "demo-edm-cgy", "Connor McDavid", "Points", "Over 0.5", 0.5, 63, "PLAY", -140),
            ("NFL", "demo-kc-buf", "Travis Kelce", "Receptions", "Over 5.5", 5.5, 60, "HIGH", -160),
            ("NCAAB", "demo-duke-unc", "Cooper Flagg", "Points", "Over 18.5", 18.5, 54, "NO", -118),
            ("NBA", "demo-mil-phi", "Giannis Antetokounmpo", "Pts+Reb+Ast", "Over 44.5", 44.5, 60, "HIGH", -150),
            ("NHL", "demo-nyr-pit", "Igor Shesterkin", "Saves", "Over 28.5", 28.5, 55, "NO", -118)]
    out = []
    for sp, eid, who, mk, pick, pt, prob, verdict, price in spec:
        dec = 1 + (100 / -price if price < 0 else price / 100)
        ev = round((prob / 100 * dec - 1) * 100, 1)
        prices = {b: price + (v - books["FanDuel"]) for b, v in books.items()}
        r = _row()
        r.update({"sport": sp, "event_id": eid, "selection": who, "player/team": who, "market": mk,
                  "pick": pick, "point": pt, "side": "Over", "prob": prob, "p_cal": prob / 100,
                  "prob_market": prob - 3, "market_prob": prob - 3, "true_prob": prob, "ev": ev,
                  "price": price, "best odds": str(price), "book": "FanDuel", "prices": prices,
                  "verdict": verdict, "kalshi": None, "alerts": "",
                  "model": {"prob": prob + 2, "n": 24, "kind": "player", "checks": []},
                  "sim": {"prob": prob + 1, "runs": 10000},
                  "form": {"season": (0.64, 16, 25), "l10": (0.6, 6, 10)},
                  "gates": {k: ("pass", "ok") for k in ("Lineup", "Price", "Matchup", "Situation", "Risk")}})
        if verdict != "PLAY":
            r["gates"]["Price"] = ("fail", "short of +2.5% EV")
        out.append(r)
    return out
