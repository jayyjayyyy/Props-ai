"""Offline checks for the team-props model, the game simulator and parlay pricing (no network)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402
import sim  # noqa: E402
import teams  # noqa: E402

H = {"rating": 4.0, "margin": 4.0, "sos": 0.0, "n": 30, "env": 228.0, "league_total": 226.0, "pf": 116.0, "pa": 112.0}
A = {"rating": -1.0, "margin": -1.0, "sos": 0.0, "n": 30, "env": 224.0, "league_total": 226.0, "pf": 112.0, "pa": 113.0}
teams.rating = lambda sport, tid: H if tid == "h" else A
teams.pace = lambda sport, tid, n=10: None


def ev(market, side, point, home=True, period=None):
    return teams.evaluate("NBA", market, side, point, home_id="h", away_id="a", side_is_home=home, period=period)


def test_split_market():
    assert core.split_market("1H Spread") == ("1H", "Spread")
    assert core.split_market("1Q Total") == ("1Q", "Game Total")
    assert core.split_market("Team Total") == (None, "Team Total")
    assert core.split_market("Points") == (None, "Points")
    assert "1H Moneyline" in core.TEAM_MARKETS and "Team Total" in core.TEAM_MARKETS


def test_team_total_and_periods():
    full = ev("Game Total", "Over", 0)["game"]
    tt = ev("Team Total", "Over", 117.5)
    assert abs(tt["proj"] - (full["total"] + full["margin"]) / 2) < 0.05
    assert 0.3 < tt["prob"] / 100 < 0.7
    h1 = ev("Game Total", "Over", full["total"] / 2, period="1H")
    assert 45 < h1["prob"] < 55            # line at the projected half total -> near 50%
    q1 = ev("Spread", "Home", 0, period="1Q")
    fs = ev("Spread", "Home", 0)
    assert 50 < q1["prob"] < fs["prob"]    # same favourite, less certain over a quarter


def board():
    gp = {"sport": "NBA", "margin": 5.0, "total": 228.0, "sd": 12.5, "tsd": 19.0}
    base = {"event_id": "e1", "home": "Boston Celtics", "away": "New York Knicks", "alt": False,
            "model": {"kind": "team", "game": gp, "prob": 50, "checks": []}}
    rows = [
        {**base, "market": "Game Total", "selection": "Over", "side": "Over", "point": 228.5, "prob": 49.0},
        {**base, "market": "Team Total", "selection": "Boston Celtics", "side": "Over", "point": 116.5, "prob": 50.0},
        {**base, "market": "1H Spread", "selection": "Boston Celtics", "side": "Boston Celtics", "point": -2.5, "prob": 55.0},
    ]
    prop = lambda name, mk, pt, side, p, sd: {
        "event_id": "e1", "home": "Boston Celtics", "away": "New York Knicks", "market": mk, "selection": name,
        "side": side, "point": pt, "prob": p, "alt": False,
        "model": {"prob": p, "proj": pt, "sd": sd, "dist": "normal" if mk == "Points" else "poisson",
                  "starter": True, "checks": [], "notes": []}}
    rows += [prop("Jayson Tatum", "Points", 27.5, "Over", 52.0, 7.0),
             prop("Jayson Tatum", "Assists", 5.5, "Over", 48.0, 2.0),
             prop("Jalen Brunson", "Points", 26.5, "Over", 50.0, 7.0)]
    team = {"Jayson Tatum": "celtics", "Jalen Brunson": "knicks"}
    sim.run("NBA", rows, lambda r: team.get(r["selection"]))
    return rows


def test_sim_matches_model_and_links_legs():
    rows = board()
    for r in rows:
        assert r.get("sim"), r["market"]
    tatum = rows[3]
    # Sim starts from the model's own chance; game-script effects only nudge it.
    assert abs(tatum["sim"]["prob"] - 52.0) < 6, tatum["sim"]
    tt, tat = rows[1], rows[3]
    together = sim.joint([tt, tat])
    assert together > (tt["prob"] / 100) * (tat["prob"] / 100) + 0.02   # Celtics scoring helps Tatum
    over, brunson = rows[0], rows[5]
    assert sim.joint([over, brunson]) > (over["prob"] / 100) * (brunson["prob"] / 100)
    # Each leg keeps its own chance inside the joint calculation
    assert abs(sim.joint([tat]) - tat["prob"] / 100) < 0.01


def test_parlay_math_uses_sim():
    rows = board()
    legs = [{**r, "prices": {"DK": -110}} for r in (rows[1], rows[3])]
    prob, book, dec, indep = core.parlay_math(legs)
    assert core.PARLAY_METHOD["last"] == "sim"
    assert prob > indep and book == "DK"



def test_minutes_what_if():
    import model
    games = [{"id": str(i), "date": f"2026-12-{(20 - i):02d}T00:00Z", "home": i % 2 == 0, "opp_id": "9",
              "opp": "NYK", "away": i % 2 == 1, "stats": {"points": str(20 + (i % 5) * 2)},
              "nums": {"minutes": 32.0}} for i in range(15)]
    base = model.evaluate("NBA", "1", "Test Player", "F", "Points", 23.5, "Over", games=games)
    more = model.evaluate("NBA", "1", "Test Player", "F", "Points", 23.5, "Over", games=games, minutes=40)
    less = model.evaluate("NBA", "1", "Test Player", "F", "Points", 23.5, "Over", games=games, minutes=20)
    assert less["prob"] < base["prob"] < more["prob"]
    assert any(c["key"] == "override" for c in more["checks"])
    assert base["dist"] == "normal" and base["sd"] >= 1


def test_user_weights_change_the_blend():
    import model
    games = [{"id": str(i), "date": f"2026-12-{(20 - i):02d}T00:00Z", "home": True, "opp_id": "9", "opp": "NYK",
              "away": False, "stats": {"points": str(30 if i < 5 else 18)}, "nums": {"minutes": 32.0}}
             for i in range(15)]
    a = model.evaluate("NBA", "1", "P", "F", "Points", 23.5, "Over", games=games)
    core.USER_W.update({"l5": 3.0})
    b = model.evaluate("NBA", "1", "P", "F", "Points", 23.5, "Over", games=games)
    core.USER_W.clear()
    assert b["prob"] > a["prob"]   # hot last 5 counts more


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
