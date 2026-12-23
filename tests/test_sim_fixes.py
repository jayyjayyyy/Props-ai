"""Offline checks for the sim changes: dispersion, empty nets, goalie mixture, shared nights."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bsim import nba, nhl  # noqa: E402
import sim  # noqa: E402


def test_empty_net_only_adds_a_goal_in_one_goal_games():
    rng = np.random.default_rng(0)
    margin = np.array([0.0, 1, 1, -1, 3, -2, 1])
    home, away = nhl.empty_net_addons(margin, rng, p_pull=1, p_lead=1, p_trail=0)
    assert home[1] == 1 and away[1] == 0
    assert away[3] == 1 and home[3] == 0
    assert home[0] == away[0] == 0
    assert home[4] == away[4] == home[5] == away[5] == 0
    rng = np.random.default_rng(1)
    h, a = nhl.empty_net_addons(np.ones(4000), rng)
    assert np.all(h + a <= 1)


def test_goalie_mixture_collapses_when_the_starter_is_clear():
    clear = [{"id": "a", "recent": 8, "svp": 0.91}, {"id": "b", "recent": 1, "svp": 0.89}]
    mix = nhl.starter_mixture(clear)
    assert len(mix) == 1 and mix[0][0]["id"] == "a"
    named = nhl.starter_mixture(clear, confirmed_id="b")
    assert len(named) == 1 and named[0][0]["id"] == "b" and named[0][1] == 1
    split = [{"id": "a", "recent": 4, "svp": 0.91}, {"id": "b", "recent": 4, "svp": 0.90}]
    mix = nhl.starter_mixture(split)
    assert len(mix) == 2 and abs(sum(w for _, w in mix) - 1) < 1e-9
    rested = [{"id": "a", "recent": 8, "svp": 0.91}, {"id": "b", "recent": 3, "svp": 0.89}]
    b2b = nhl.starter_mixture(rested, rest=1)
    assert b2b[0][0]["id"] == "b"


def test_empty_net_goals_are_not_six_on_five():
    rng = np.random.default_rng(5)
    margin = np.ones(6000)
    h, a, he, ae = nhl.empty_net_goals(margin, rng, 0.40, p_trail=0.0)
    # Home leads. With no 6-on-5 goals, every home extra is an empty-net goal.
    assert np.all(a == 0) and np.all(ae == 0)
    assert np.all(he == h) and h.sum() > 0
    rng = np.random.default_rng(6)
    h, a, he, ae = nhl.empty_net_goals(np.ones(8000), rng, 0.05, p_trail=0.45)
    # Away is trailing, so away's goals are 6-on-5 and home's are empty-net.
    assert a.sum() > 50 and np.all(ae == 0)
    assert np.all(he == h)
    assert np.all(he <= h) and np.all(ae <= a)


def test_six_on_five_is_a_shot_and_empty_net_is_not():
    # The save total is shots minus goals on the goalie. A 6-on-5 goal is both
    # a shot and a goal, so it does not change saves. An empty-net goal is
    # neither. Subtracting every extra goal (the old bug) counted the 6-on-5
    # as a save.
    def player(i, pos, toi):
        return {"id": f"p{i}", "pos": pos, "toi": toi, "mins": 1000, "missed": 0,
                "shp": 0.1, "rate": {"sog": 0.2, "g": 0.02, "a": 0.02, "blk": 0.04, "hit": 0.05}}
    def roster(base):
        return [player(base + i, "F", 16) for i in range(12)] + [player(base + 20 + i, "D", 18) for i in range(6)]
    pa = {k: 0.05 for k in ("sog", "g", "a", "blk", "hit")}
    D = {"lg": {"sog": 30, "sh": 0.10, "eng": 0.4, "so": 0.09},
         "teams": {t: {"sf": 1.0, "sa": 1.0, "sh": 0.10} for t in ("H", "A")},
         "goalies": {t: [{"id": f"g{t}", "recent": 8, "svp": 0.91}] for t in ("H", "A")},
         "players": {"H": roster(0), "A": roster(100)},
         "posAvg": {"F": dict(pa), "D": dict(pa)}}
    g = {"id": "g1", "home": "H", "away": "A", "day": "2026-12-15"}
    R = nhl.simulate(D, g, n=4000, seed=11)
    for i, s in enumerate(R["sides"]):
        opp = R["sides"][1 - i]
        og = opp["hg"].sum(axis=0)
        eng = opp["eng_goals"]
        six = opp["six_on_five"]
        assert np.all(eng >= 0) and np.all(six >= 0)
        assert six.sum() > 0 and eng.sum() > 0
        shots = opp["shotsI"] + opp["ot_goals"] + six
        goals = og + opp["unl"] - eng
        saves = np.clip(shots - goals, 0, 255)
        assert np.allclose(s["hsv"], saves)
        # Old formula: every extra goal removed, and the 6-on-5 shot missing.
        old = np.clip(opp["shotsI"] + opp["ot_goals"] - (og + opp["unl"] - eng - six), 0, 255)
        assert np.allclose(s["hsv"], old)


def test_out_goalies_leave_the_starter_mixture():
    # The workhorse is on IR. He must not start, even when ESPN still lists him.
    ir = [{"id": "a", "recent": 9, "svp": 0.92, "out": True, "inj": "Injured Reserve"},
          {"id": "b", "recent": 2, "svp": 0.90}]
    mix = nhl.starter_mixture(ir)
    assert len(mix) == 1 and mix[0][0]["id"] == "b"
    named = nhl.starter_mixture(ir, confirmed_id="a")
    assert named[0][0]["id"] == "b"
    suspended = [{"id": "a", "recent": 8, "out": True}, {"id": "b", "recent": 4, "out": True},
                 {"id": "c", "recent": 1}]
    mix = nhl.starter_mixture(suspended)
    assert len(mix) == 1 and mix[0][0]["id"] == "c"


def test_espn_ir_and_suspension_are_out():
    import core
    from bsim import data
    assert data._OUT_WORDS == core.OUT_WORDS
    for status in ("Out", "Injured Reserve", "Injury Reserve", "IR", "Suspension", "Suspended", "Inactive", "Out For Season", "Doubtful", "Physically Unable to Perform", "Non-Football Injury", "PUP", "NFI"):
        assert data.status_out(status) and core.status_kind(status) == "out", status
    for status in ("Questionable", "Day-To-Day", "Probable"):
        assert not data.status_out(status) and core.status_kind(status) != "out", status
    D = {"players": {"BOS": [
        {"n": "A Player", "missed": 0},
        {"n": "B Player", "missed": 0},
        {"n": "C Player", "missed": 0},
        {"n": "D Player", "missed": 0},
        {"n": "E Player", "missed": 1},
        {"n": "F Player", "missed": 4},
    ]}, "goalies": {"BOS": [
        {"id": "g1", "n": "G Goalie"},
        {"id": "g2", "n": "H Goalie"},
    ]}}
    report = {
        "a player": ("Injured Reserve", ""),
        "b player": ("Suspension", ""),
        "c player": ("Out For Season", ""),
        "d player": ("Questionable", ""),
        "e player": ("Day-To-Day", ""),
        "g goalie": ("Injured Reserve", ""),
    }
    orig = data._injuries
    data._injuries = lambda sport: report
    try:
        data._espn_injuries(D, "NHL")
    finally:
        data._injuries = orig
    by = {p["n"]: p for p in D["players"]["BOS"]}
    assert by["A Player"]["out"] and not by["A Player"]["q"] and by["A Player"]["pp"] == 0
    assert by["B Player"]["out"] and by["C Player"]["out"]
    assert not by["D Player"]["out"] and by["D Player"]["q"] and by["D Player"]["pp"] == 0.75
    assert not by["E Player"]["out"] and by["E Player"]["pp"] == 0.75
    assert by["F Player"]["out"]          # not on the report, missed 4
    gk = {p["n"]: p for p in D["goalies"]["BOS"]}
    assert gk["G Goalie"]["out"] and gk["G Goalie"]["inj"] == "Injured Reserve"
    assert not gk["H Goalie"]["out"] and gk["H Goalie"]["pp"] == 1


def test_confirmed_goalie_is_wired_into_prop_checks_and_the_report():
    from unittest.mock import patch
    from names import team_name_key
    from bsim import engine, report
    bos, tor = team_name_key("Boston Bruins"), team_name_key("Toronto Maple Leafs")
    D = {"games": [{"id": "1", "home": "BOS", "away": "TOR", "day": "2026-12-21",
                    "hrest": 2, "arest": 2}],
         "goalies": {"BOS": [{"id": "99", "n": "Jeremy Swayman", "recent": 8, "svp": 0.915},
                             {"id": "100", "n": "Joonas Korpisalo", "recent": 1, "svp": 0.890, "out": True}],
                     "TOR": [{"id": "77", "n": "Joseph Woll", "recent": 6, "svp": 0.910}]},
         "players": {"BOS": [], "TOR": []},
         "teams": {t: {"sf": 1, "sa": 1, "sh": 0.1, "off": 0, "def": 0, "pace": 100}
                   for t in ("BOS", "TOR")},
         "lg": {"poss": 100, "ppp": 1.1, "sh": 0.1, "gk": 0.1}}
    ctx = {"probable_ids": {bos: {"id": "espn-99", "name": "Jeremy Swayman"},
                            tor: {"id": "77", "name": "Joseph Woll"}},
           "probable_status": {bos: "confirmed", tor: "probable"}}
    # ESPN id differs from the sim id: the name still maps. An IR backup is not chosen.
    ids = nhl.starters_from_context(D, D["games"][0], ctx, "Boston Bruins", "Toronto Maple Leafs")
    assert ids == {"BOS": "99", "TOR": "77"}
    ir_ctx = {"probable_ids": {bos: {"id": "100", "name": "Joonas Korpisalo"}},
              "probable_status": {bos: "confirmed"}}
    assert nhl.starters_from_context(D, D["games"][0], ir_ctx, "Boston Bruins", "Toronto Maple Leafs") is None
    seen = {}

    def fake_run(*a, **k):
        seen.setdefault("goalie", k.get("goalie"))
        return {"sport": "NHL", "sides": [
            {"score": np.array([3.0]), "t": "BOS", "act": [], "stats": []},
            {"score": np.array([2.0]), "t": "TOR", "act": [], "stats": []}],
            "ph": 0.55, "pa": 0.45, "L": {}, "total": np.array([5.0]), "margin": np.array([1.0]),
            "runs": 10, "matchup": {}, "poss": 100}

    rows = [{"market": "Saves", "selection": "Jeremy Swayman", "side": "Over",
             "point": 25.5, "price": -110, "prob": 50}]
    with patch.object(engine.data, "load", lambda sport: D), patch.object(engine, "run", fake_run):
        engine.prop_checks("NHL", rows, "Boston Bruins", "Toronto Maple Leafs", n=10, deep=10, ctx=ctx)
    assert seen["goalie"]["BOS"] == "99" and seen["goalie"]["TOR"] == "77"
    seen.clear()
    with patch.object(report.engine, "run", fake_run):
        report.game_report("NHL", D, D["games"][0], ctx=ctx,
                           home_name="Boston Bruins", away_name="Toronto Maple Leafs")
    assert seen["goalie"]["BOS"] == "99"


def test_board_nickname_keys_drive_starters_checks_and_report():
    """Board goalie maps are keyed by core.tkey, not the full team name."""
    import core
    from unittest.mock import patch
    from names import team_match_keys
    from bsim import engine, report

    by_ab = {}
    for name, ab in nhl.TEAMS.items():
        keys = {k.lower() for k in team_match_keys(name)}
        keys.add(str(core.tkey(name)).lower())
        keys.add(ab.lower())
        by_ab.setdefault(ab, set()).update(keys)
    abbrs = list(by_ab)
    for i, a in enumerate(abbrs):
        for b in abbrs[i + 1:]:
            overlap = by_ab[a] & by_ab[b]
            assert not overlap, (a, b, overlap)

    goalies = {ab: [{"id": ab, "n": f"Starter {ab}", "recent": 6}] for ab in by_ab}
    bare = {"goalies": goalies}
    for name, ab in nhl.TEAMS.items():
        away = "BOS" if ab != "BOS" else "TOR"
        g = {"home": ab, "away": away}
        words = name.lower().replace(".", "").split()
        for key in (core.tkey(name), " ".join(words[-2:])):
            ctx = {"probable_ids": {key: {"id": "espn", "name": f"Starter {ab}"}},
                   "probable_status": {key: "confirmed"}}
            got = nhl.starters_from_context(bare, g, ctx, name, None)
            assert got == {ab: ab}, (name, key, got)

    # ESPN still says Hockey Club; the odds feed says Mammoth. Same starter.
    utah = {"home": "UTA", "away": "COL"}
    club = core.tkey("Utah Hockey Club")
    ctx = {"probable_ids": {club: {"name": "Starter UTA"}},
           "probable_status": {club: "confirmed"}}
    assert nhl.starters_from_context(
        bare, utah, ctx, "Utah Mammoth", "Colorado Avalanche") == {"UTA": "UTA"}
    ctx = {"probable_ids": {"utah hockey club": {"name": "Starter UTA"}},
           "probable_status": {"mammoth": "probable"}}
    assert nhl.starters_from_context(
        bare, utah, ctx, "Utah Hockey Club", None) == {"UTA": "UTA"}
    # An IR status on the nickname leaves that goalie unset even if he is healthy in the list.
    ir_only = {"probable_ids": {"golden knights": {"name": "Starter VGK"}},
               "probable_status": {"golden knights": "injured reserve"}}
    assert nhl.starters_from_context(
        bare, {"home": "VGK", "away": "BOS"}, ir_only, "Vegas Golden Knights", None) is None

    D = {"games": [{"id": "1", "home": "BOS", "away": "TOR", "hrest": 2, "arest": 2}],
         "goalies": {"BOS": [{"id": "99", "n": "Jeremy Swayman", "recent": 8, "svp": 0.915},
                             {"id": "100", "n": "Joonas Korpisalo", "recent": 1, "svp": 0.890, "out": True}],
                     "TOR": [{"id": "77", "n": "Joseph Woll", "recent": 6, "svp": 0.910}]},
         "players": {"BOS": [], "TOR": []},
         "teams": {t: {"sf": 1, "sa": 1, "sh": 0.1, "off": 0, "def": 0, "pace": 100}
                   for t in ("BOS", "TOR")},
         "lg": {"poss": 100, "ppp": 1.1, "sh": 0.1, "gk": 0.1}}
    # "bruins" is core.tkey; "maple leafs" is the multi-word nickname. Korpisalo is IR.
    ctx = {"probable_ids": {"bruins": {"id": "100", "name": "Joonas Korpisalo"},
                            "maple leafs": {"id": "espn-77", "name": "Joseph Woll"},
                            "blue jackets": {"name": "Starter CBJ"},
                            "red wings": {"name": "Starter DET"}},
           "probable_status": {"bruins": "confirmed", "maple leafs": "probable",
                               "blue jackets": "confirmed", "red wings": "confirmed"}}
    assert nhl.starters_from_context(
        D, D["games"][0], ctx, "Boston Bruins", "Toronto Maple Leafs") == {"TOR": "77"}
    seen = {}

    def fake_run(*a, **k):
        seen["goalie"] = k.get("goalie")
        return {"sport": "NHL", "sides": [
            {"score": np.array([3.0]), "t": "BOS", "act": [], "stats": []},
            {"score": np.array([2.0]), "t": "TOR", "act": [], "stats": []}],
            "ph": 0.55, "pa": 0.45, "L": {}, "total": np.array([5.0]), "margin": np.array([1.0]),
            "runs": 10, "matchup": {}, "poss": 100}

    rows = [{"market": "Saves", "selection": "Joseph Woll", "side": "Over",
             "point": 25.5, "price": -110, "prob": 50}]
    with patch.object(engine.data, "load", lambda sport: D), patch.object(engine, "run", fake_run):
        engine.prop_checks("NHL", rows, "Boston Bruins", "Toronto Maple Leafs", n=10, deep=10, ctx=ctx)
    assert seen["goalie"] == {"TOR": "77"}
    seen.clear()
    with patch.object(report.engine, "run", fake_run):
        report.game_report("NHL", D, D["games"][0], ctx=ctx,
                           home_name="Boston Bruins", away_name="Toronto Maple Leafs")
    assert seen["goalie"] == {"TOR": "77"}


def test_posted_lineup_scratches_and_starters():
    from names import player_key
    from bsim import engine
    D = {"players": {"BOS": [
        {"id": "1", "n": "Jaylen Brown"},
        {"id": "2", "n": "Sam Hauser"},
    ], "TOR": []}}
    g = {"home": "BOS", "away": "TOR"}
    ctx = {"lineup": {
        player_key("Jaylen Brown"): {"starter": True, "active": True, "did_not_play": False},
        player_key("Sam Hauser"): {"starter": False, "active": False, "did_not_play": True},
    }}
    out, starters, benched = engine.lineup_roles(D, g, ctx)
    assert out["2"] is True and out["1"] is False
    assert starters == {"1"} and not benched
    assert engine.lineup_roles(D, g, {}) == (None, None, None)


def test_confirmed_starter_minutes_rise():
    pa = {k: 0.3 for k in ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov")}

    def guy(i, minutes, pr):
        return {"id": str(i), "n": f"P{i}", "pos": "G", "min": minutes, "missed": 0, "out": False,
                "pr": pr, "mins": 1500, "rate": dict(pa), "hrate": dict(pa), "avg": {"pts": 10}}

    roster = [guy(i, 30 if i < 5 else 14, 1 if i < 5 else 0.55) for i in range(9)]
    roster.append(guy(20, 16, 0.6))
    teams = {t: {"off": 0, "def": 0, "pace": 100, "oreb": 1, "oast": 1, "o3": 1} for t in ("H", "A")}
    DD = {"lg": {"poss": 100, "ppp": 1.12}, "teams": teams, "posAvg": {"G": pa, "F": pa},
          "players": {"H": roster, "A": [guy(100 + i, 24, 1) for i in range(8)]}}
    gg = {"id": "1", "home": "H", "away": "A", "day": "2026-12-20"}
    base = nba.simulate(DD, gg, n=500, seed=3)
    lifted = nba.simulate(DD, gg, n=500, seed=3, starters={"20"}, startLift=1)

    def mean_min(R):
        for p, st in zip(R["sides"][0]["act"], R["sides"][0]["stats"]):
            if p["id"] == "20":
                return float(st["min"].mean())
        return 0.0

    assert mean_min(lifted) > mean_min(base) + 1


def test_posted_lineup_reaches_prop_checks():
    from unittest.mock import patch
    from names import player_key
    from bsim import engine
    D = {"games": [{"id": "1", "home": "BOS", "away": "TOR", "day": "2026-12-21"}],
         "players": {"BOS": [{"id": "9", "n": "Jrue Holiday", "out": False}], "TOR": []},
         "goalies": {}, "teams": {}, "lg": {}}
    seen = {}

    def fake_run(*a, **k):
        seen["out"] = k.get("out")
        seen["starters"] = k.get("starters")
        return {"sides": []}

    ctx = {"lineup": {player_key("Jrue Holiday"): {"starter": True, "active": False, "did_not_play": True}}}
    rows = [{"market": "Points", "selection": "Someone", "side": "Over", "point": 15.5, "price": -110}]
    with patch.object(engine.data, "load", lambda sport: D), patch.object(engine, "run", fake_run):
        engine.prop_checks("NBA", rows, "Boston Celtics", "Toronto Raptors", n=10, deep=10, ctx=ctx)
    assert seen["out"]["9"] is True
    assert not seen["starters"]


def test_defensemen_shrink_toward_a_lower_shooting_rate():
    # Same 2 goals on 20 shots. A forward prior stays higher than a defense prior.
    assert nhl.shrunk_sh(2, 20, 0.12) > nhl.shrunk_sh(2, 20, 0.055)
    assert abs(nhl.shrunk_sh(0, 0, 0.06) - 0.06) < 1e-9


def test_goal_scale_lifts_shrunk_player_rates_to_the_team_total():
    assert nhl.goal_scale(2.4, 3.0) == 1.25
    assert nhl.goal_scale(0, 3.0) == 1.0


def test_blend_weight_changes_only_when_the_holdout_agrees():
    import learn
    # Market is the outcome; the model is a coin flip. The holdout should prefer the market.
    pairs = [(1.0 if i % 2 == 0 else 0.0, 0.5, 1.0 if i % 2 == 0 else 0.0) for i in range(200)]
    w, info = learn.pick_blend(pairs, prior=0.2, min_n=80)
    assert w is not None and w >= 0.8 and info["adopted"]
    # Prior already matches. No change when the holdout does not improve.
    same = [(0.7, 0.7, 1.0 if i % 3 else 0.0) for i in range(200)]
    w2, info2 = learn.pick_blend(same, prior=0.8, min_n=80)
    assert w2 is None and info2["adopted"] is False


def test_dispersion_shapes_match_the_holdout_fit():
    # The 2025-26 holdout fit (k about 5.3 for points with the shared team night) is
    # kept as OLD_SHAPE. Since Dec 2026 part of that spread sits in the minutes
    # (minSd 0.22 on a bell curve), so the per-minute draws are tighter.
    old = nba.OLD_SHAPE["gk"]
    assert abs(1 / (1 / old["pts"] + 1 / nba.DEFAULTS["teamK"]) - 5.3) < 0.15
    gk = nba.DEFAULTS["gk"]
    assert gk["pts"] == 11.0 and all(abs(gk[k] - 1.5 * old[k]) < 1e-9 for k in old if k != "pts")
    assert nba.DEFAULTS["minBell"] and nba.DEFAULTS["ptsBell"] and nba.DEFAULTS["minAbs"] == 5.2
    assert nba.DEFAULTS["b2b"] >= 0.6
    assert nba.DEFAULTS["blow"] > 0.35
    assert gk["fg3m"] > 4


def test_shared_team_night_keeps_the_marginal_and_raises_the_joint():
    gp = {"sport": "NBA", "margin": 4.0, "total": 226.0, "sd": 12.0, "tsd": 18.0}
    g = sim.Game(gp, runs=8000, seed=3)
    # phi is the model's total dispersion budget the shared night is spent
    # from; phi=0 (pure Poisson) leaves nothing to spend and the legs
    # would correctly come out independent.
    lp = lambda player: {"kind": "prop", "market": "Points", "dist": "poisson", "mu": 20.0,
                         "sd": 6.0, "phi": 0.09, "home": True, "starter": True,
                         "player": player, "side": "Over", "point": 19.5}
    sa, sb = g.stat(lp("a")), g.stat(lp("b"))
    pa, pb = float(np.mean(sa > 19.5)), float(np.mean(sb > 19.5))
    joint = float(np.mean((sa > 19.5) & (sb > 19.5)))
    assert abs(pa - 0.5) < 0.08 and abs(pb - 0.5) < 0.08
    assert joint > pa * pb + 0.01


def test_nhl_light_sim_scores_are_whole_numbers_on_the_projection():
    gp = {"sport": "NHL", "margin": 0.2, "total": 6.0, "sd": 2.2, "tsd": 2.0}
    g = sim.Game(gp, runs=20000, seed=9)
    assert np.all(g.H == np.round(g.H)) and np.all(g.A == np.round(g.A))
    assert np.all(g.H != g.A)                       # a tie ends with one more goal
    assert abs(float(g.T.mean()) - 6.0) < 0.12
    assert abs(float(g.M.mean()) - 0.2) < 0.12


def test_bsim_bounds_minutes_rush_breakaway():
    from bsim import nfl
    # NBA: 48 regulation, +5 per overtime (was a flat 53).
    assert list(nba.minutes_cap([0, 1, 2])) == [48.0, 53.0, 58.0]
    # NFL: breakaway probability clamped at 1, rush yards floored.
    assert list(nfl.breakaway_prob([0, 15, 60, 120])) == [0.0, 0.25, 1.0, 1.0]
    assert nfl.RUSH_YDS_FLOOR == -10.0
    # NHL blowout TOI: stars cut, bench gains, team TOI preserved.
    mj = np.array([[20.0] * 4, [10.0] * 4])
    out = nhl.blowout_toi(mj, [20, 10], np.array([0, 3, 5, 10]), 0.04)
    assert out[0, 0] == 20.0 and out[0, 3] < out[0, 1] < 20.0
    assert out[1, 3] > 10.0
    assert np.allclose(out.sum(axis=0), mj.sum(axis=0))


def test_nhl_blowout_toi_cut_reaches_stats():
    # Synthetic roster: with the cut applied before stats are drawn, the
    # star's TOI and shots in blowout runs fall vs the no-cut sim at the
    # same seed, while the team total is preserved by redistribution.
    def player(i, pos, toi):
        return {"id": f"p{i}", "pos": pos, "toi": toi, "mins": 1000, "missed": 0,
                "shp": 0.12 if pos == "F" else 0.06,
                "rate": {"sog": 0.15, "g": 0.02, "a": 0.03, "blk": 0.05, "hit": 0.08}}
    def roster(base):
        return ([player(base + i, "F", 20 if i < 6 else 12) for i in range(12)]
                + [player(base + 12 + i, "D", 22 if i < 4 else 15) for i in range(6)])
    pa = {k: 0.1 for k in ("sog", "g", "a", "blk", "hit")}
    D = {"lg": {"sog": 30, "sh": 0.10, "eng": 0.4, "so": 0.09},
         "teams": {t: {"sf": 1.0, "sa": 1.0, "sh": 0.10} for t in ("H", "A")},
         "goalies": {t: [{"id": f"g{t}", "recent": 8, "svp": 0.91}] for t in ("H", "A")},
         "players": {"H": roster(0), "A": roster(100)},
         "posAvg": {"F": dict(pa), "D": dict(pa)}}
    g = {"id": "g1", "home": "H", "away": "A", "day": "2026-12-15"}
    res = {}
    for blow in (0, 0.04):
        R = nhl.simulate(D, g, n=20000, seed=3, blowToi=blow)
        s, lead = R["sides"][0], R["margin"]
        res[blow] = (float(s["stats"][0]["toi"][lead >= 3].mean()),
                     float(s["stats"][0]["hsog"][lead >= 3].mean()),
                     float(R["total"].mean()))
    assert res[0.04][0] < res[0][0] - 0.15          # star ice cut in blowouts
    assert res[0.04][1] < res[0][1]                 # and his shots follow
    assert abs(res[0.04][2] - res[0][2]) < 0.05     # team total preserved


def test_sim_cal_null_adoption_rate():
    # Current CAL already right: adoption must be rare per bucket at
    # n=400 (flat 0.002 margin adopted ~7-10%; paired-SE margin ~1-2%).
    import random
    import sim_cal
    adopt = 0
    for t in range(200):
        r = random.Random(5000 + t)
        xs = []
        for i in range(400):
            p = 0.15 + 0.7 * r.random()
            xs.append((p, 1.0 if r.random() < p else 0.0, 1.0, f"e{i}"))
        adopt += sim_cal._gate(xs)[0] is not None
    assert adopt <= 6, adopt
    cur = sim_cal.DEFAULT_CAL["pts"]
    adopt = 0
    for t in range(200):
        r = random.Random(5000 + t)
        xs = []
        for i in range(400):
            raw = 0.15 + 0.7 * r.random()
            q = sim_cal._sigmoid(sim_cal._cal_z(cur, sim_cal._logit(raw)))
            xs.append((raw, 1.0 if r.random() < q else 0.0, 1.0, f"e{i}"))
        adopt += sim_cal._gate_direct(xs, cur)[0] is not None
    assert adopt <= 6, adopt


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
