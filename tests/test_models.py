"""Offline checks for the team-props model, the game simulator and parlay pricing (no network)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402
import sim  # noqa: E402
import teams  # noqa: E402

H = {"rating": 4.0, "margin": 4.0, "sos": 0.0, "n": 30, "env": 228.0, "league_total": 226.0, "pf": 116.0, "pa": 112.0}
A = {"rating": -1.0, "margin": -1.0, "sos": 0.0, "n": 30, "env": 224.0, "league_total": 226.0, "pf": 112.0, "pa": 113.0}
# The real rating function stays reachable for tests in other files collected after this one.
teams.__dict__.setdefault("_real_rating", teams.rating)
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


def test_check_weights_are_built_in_and_agree():
    import learn
    import model
    assert core.SIM_W == learn.SIM_W == 0.5
    assert (model.BASE_W["season"], model.BASE_W["venue"], model.BASE_W["h2h"]) == (0.24, 0.16, 0.12)
    src = open(os.path.join(os.path.dirname(core.__file__), "app.py"), encoding="utf-8").read()
    assert "Save weights" not in src and "def weights_section" not in src and not hasattr(core, "USER_W")
    # Season games count more than before: a cold season pulls a hot last 10 down.
    games = [{"id": str(i), "date": f"2026-12-{(20 - i):02d}T00:00Z", "home": True, "opp_id": "9", "opp": "NYK",
              "away": False, "stats": {"points": str(30 if i < 5 else 18)}, "nums": {"minutes": 32.0}}
             for i in range(15)]
    new = model.evaluate("NBA", "1", "P", "F", "Points", 23.5, "Over", games=games)["prob"]
    saved, model.BASE_W["season"] = model.BASE_W["season"], 0.0
    try:
        assert model.evaluate("NBA", "1", "P", "F", "Points", 23.5, "Over", games=games)["prob"] != new
    finally:
        model.BASE_W["season"] = saved


def test_grade_boards_saves_every_bet():
    """Every bet on a finished game's board is graded once and saved with its model / sim numbers."""
    from datetime import datetime, timedelta, timezone
    start = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    rows = [
        {"market": "Points", "selection": "Jalen Brunson", "side": "Over", "point": 25.5, "prob": 52.0,
         "price": -110, "book": "fanduel", "book_probs": {"fanduel": 0.52}, "verdict": "NO", "true_prob": 54.0,
         "edge_pp": 2.0, "model": {"prob": 56.0, "checks": [{"key": "l10", "prob": 0.58}]},
         "sim": {"prob": 55.0, "runs": 100000}},
        {"market": "Points", "selection": "Jalen Brunson", "side": "Under", "point": 25.5, "prob": 48.0, "price": -110},
        {"market": "Points", "selection": "Jalen Brunson", "side": "Over", "point": 25.5, "prob": 52.0, "price": -110},
        {"market": "Points", "selection": "Nobody Here", "side": "Over", "point": 9.5, "prob": 50.0, "price": -110},
        {"market": "Game Total", "selection": "Over", "side": "Over", "point": 220.5, "prob": 50.0, "price": -110},
        {"market": "Spread", "selection": "Knicks", "side": "New York Knicks", "point": -4.5, "prob": 50.0, "price": -110},
    ]
    board = {"event_id": "ev1", "sport": "NBA", "home_team": "New York Knicks", "away_team": "Boston Celtics",
             "commence_time": start, "pulled_at": start, "rows": rows}
    comp = {"status": {"type": {"completed": True}}, "competitors": [
        {"team": {"displayName": "New York Knicks"}, "score": "112"},
        {"team": {"displayName": "Boston Celtics"}, "score": "105"}]}
    calls = {"box": 0}
    saved, patched = [], []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            return [board]
        if method == "POST" and table == "props_outcomes":
            saved.extend(json)
        if method == "PATCH" and table == "props_board":
            patched.append(params["event_id"])
        return None

    def fake_box(espn, eid):
        calls["box"] += 1
        return {core.pkey("Jalen Brunson"): {"points": "31"}}

    old = core.sb, core.espn_match, core.box_stats, core.SB_ON
    core.sb, core.espn_match, core.box_stats, core.SB_ON = fake_sb, lambda *a: ({"id": "e1"}, comp), fake_box, True
    try:
        games, n = core.grade_boards()
    finally:
        core.sb, core.espn_match, core.box_stats, core.SB_ON = old
    by = {(r["market"], r["side"]): r for r in saved}
    assert games == 1 and patched == ["eq.ev1"] and calls["box"] == 1
    assert n == 4  # duplicate skipped, unknown player left out
    over = by[("Points", "Over")]
    # prob saved is the shipped canonical (true_prob 54), not the old blend (52)
    assert over["result"] == "win" and over["actual"] == 31.0 and over["prob"] == 0.54
    assert over["model_prob"] == 0.56 and over["model_checks"] == {"l10": 0.58}
    assert over["sim_prob"] == 0.55 and over["sim_runs"] == 100000
    assert by[("Points", "Under")]["result"] == "loss"
    assert by[("Game Total", "Over")]["result"] == "loss" and by[("Game Total", "Over")]["actual"] == 217.0
    sp = by[("Spread", "New York Knicks")]
    assert sp["result"] == "win" and sp["actual"] == 7.0


def test_matchup_factors():
    from bsim import matchup
    # B scores a lot more at home; A and B met twice and A scored far more than usual.
    log = [("2026-11-0%d" % i, "B", "C", 120, 110) for i in range(1, 9)] + \
          [("2026-11-1%d" % i, "C", "B", 110, 100) for i in range(1, 9)] + \
          [("2026-11-2%d" % i, "A", "C", 110, 110) for i in range(1, 9)] + \
          [("2026-11-25", "B", "A", 105, 125), ("2026-11-26", "A", "B", 125, 105)]
    m = matchup.factors({"log": log}, "NBA", "B", "A")
    assert m["h2h_n"] == 2 and m["parts"]["h2h_a"] > 1 and m["parts"]["h_off"] > 1
    assert 0.92 <= m["h"] <= 1.08 and 0.92 <= m["a"] <= 1.08
    assert matchup.factors({}, "NBA", "B", "A")["h"] == 1.0



def test_joint_nested_alt_legs_cannot_both_land():
    # Over 25.5 + Under 20.5 on the same player's points, priced through
    # sim.joint: same underlying draw, so the joint is exactly zero.
    gp = {"sport": "NBA", "margin": 0.0, "total": 226.0, "sd": 12.5, "tsd": 19.0,
          "event_id": "e1", "home": "H", "away": "A", "commence": "t"}
    def leg(side, point, mu, prob):
        return {"event_id": "e1", "prob": prob, "sim_game": gp,
                "sim_leg": {"kind": "prop", "market": "Points", "dist": "normal",
                            "mu": mu, "sd": 6.0, "phi": 0.0, "home": True,
                            "starter": True, "player": "a", "side": side,
                            "point": point}}
    over = leg("Over", 25.5, 20.4, 19.0)
    under = leg("Under", 20.5, 19.6, 56.0)
    assert sim.joint([over, under]) == 0.0
    assert sim.joint([under, over]) == 0.0   # leg order does not matter


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
