"""Dec 18 2026: the full-roster sims were low on every player stat because minutes
(NBA) and shots (NHL) were shared with players who did not get into the game.

Walk-forward on real box scores (scripts/sim_walkforward.py): NBA 477 games, NHL 245.
These tests pin the mechanisms with small made-up rosters and no network."""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import sim_cal  # noqa: E402
from bsim import engine, nba, nhl  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


# ---------- NBA: who gets into the game ----------

def test_play_rate_counts_recent_team_games():
    team = [f"2026-11-{d:02d}" for d in range(1, 21)]            # 20 team games
    # A rotation regular is in whenever he is active, whatever his record says.
    assert nba.play_rate(team[:3], team, 24.0) == 1.0
    # Bench player in 5 of the last 10 team games up to his last one.
    half = nba.play_rate(team[10:20:2], team, 8.0)
    assert 0.5 < half < 0.62
    # ...and one who plays every night at 12 minutes is close to a regular.
    assert nba.play_rate(team, team, 12.0) > 0.9
    # A current absence is the injury report's job, not a coach's decision: games
    # after the last one he played are not counted against him.
    hurt = nba.play_rate(team[:10], team, 12.0)
    assert hurt == nba.play_rate(team[:10], team[:10], 12.0) and hurt > 0.9
    # Neither are games before he joined the team.
    assert nba.play_rate(team[12:], team, 12.0) == nba.play_rate(team[12:], team[12:], 12.0)
    # No games yet: the minutes-based starting rate, lower for a deep-bench player.
    assert nba.play_rate([], team, 5.0) < nba.play_rate([], team, 16.0) < 1.0
    assert 0.0 < nba.play_rate(None, None, None) < 1.0


def _nba_data(n_fringe=4, pr_fringe=0.4):
    rate = {"pts": 0.5, "reb": 0.2, "ast": 0.12, "fg3m": 0.05, "stl": 0.03, "blk": 0.02, "tov": 0.06}

    def player(i, mins, pr):
        return {"id": f"p{i}", "n": f"P{i}", "pos": "GFC"[i % 3], "min": mins, "mins": 900.0, "missed": 0,
                "out": False, "st": 1 if mins >= 28 else 0, "rate": dict(rate), "rrate": dict(rate), "pr": pr}

    def roster(base):
        reg = [player(base + i, m, 1.0) for i, m in enumerate([34, 33, 31, 29, 27, 24, 21, 20])]
        return reg + [player(base + 8 + i, 9.0, pr_fringe) for i in range(n_fringe)]
    team = {"off": 0.0, "def": 0.0, "pace": 99.0}
    D = {"lg": {"poss": 99.0, "ppp": 1.14}, "teams": {"H": dict(team), "A": dict(team)},
         "players": {"H": roster(0), "A": roster(100)}, "posAvg": {p: dict(rate) for p in "GFC"}}
    return D, {"id": "g1", "home": "H", "away": "A", "day": "2026-12-15", "hrest": 2, "arest": 2}


def _side_minutes(R, i=0):
    s = R["sides"][i]
    return s, [float(np.mean(st["min"])) for st in s["stats"]]


def test_rotation_gets_the_minutes_the_bench_does_not_use():
    D, g = _nba_data()
    old = nba.simulate(D, g, n=6000, seed=5, **nba.OLD_SHAPE)
    new = nba.simulate(D, g, n=6000, seed=5)
    so, mo = _side_minutes(old)
    sn, mn = _side_minutes(new)
    # Old: four 9-minute men who sit most nights were handed 36 minutes every game,
    # so the regulars (219 minutes of averages) were cut to share the other 204.
    assert sum(mo[:8]) < 208 and abs(sum(mo) - 240) < 3
    assert all(m is None for m in so["played"])
    # New: each regular plays about his own average.
    for got, avg in zip(mn[:8], [34, 33, 31, 29, 27, 24, 21, 20]):
        assert abs(got - avg) / avg < 0.06, (got, avg)
    assert sum(mn[:8]) > sum(mo[:8]) + 8
    # A bench player's numbers are for the nights he plays (as the books settle them),
    # and he is in about pr of the runs.
    for j in range(8, 12):
        mask = sn["played"][j]
        # (a team a little short of its minutes gets its bench in slightly more often)
        assert mask is not None and 0.4 <= sn["pr"][j] < 0.5 and abs(mask.mean() - sn["pr"][j]) < 0.03
        assert len(sn["stats"][j]["pts"]) == int(mask.sum())
        assert float(np.min(sn["stats"][j]["min"])) > 0
    # The minutes actually played by listed players add up to their share of 240.
    played_min = sum(m * (1.0 if sn["played"][j] is None else sn["played"][j].mean()) for j, m in enumerate(mn))
    assert abs(played_min - nba.ROT_LISTED) < 4
    # The team's score is drawn at team level and does not move with the rotation.
    assert abs(float(new["total"].mean()) - float(old["total"].mean())) < 1.0
    # More minutes at the same per-minute rate: regulars' rebounds and assists rise...
    for k in ("reb", "ast", "fg3m"):
        a = float(np.mean(sn["stats"][4][k]))     # a 27-minute regular
        b = float(np.mean(so["stats"][4][k]))
        assert a > b * 1.02, (k, a, b)
    # ...and the listed players score their share of the team's points, not all of it.
    pts = sum(float(np.mean(st["pts"])) * (1.0 if sn["played"][j] is None else sn["played"][j].mean())
              for j, st in enumerate(sn["stats"]))
    team_pts = float(np.mean(sn["score"]))
    assert 0.95 < pts / team_pts < 1.01


def test_full_rotation_is_unchanged_by_the_bench_rule():
    # Everyone plays every night: the rule has nothing to move.
    D, g = _nba_data(n_fringe=2, pr_fringe=1.0)
    R = nba.simulate(D, g, n=4000, seed=2)
    s, mins = _side_minutes(R)
    assert all(m is None for m in s["played"])
    assert abs(sum(mins) - nba.ROT_LISTED) < 3


def test_questionable_player_keeps_his_own_play_chance():
    D, g = _nba_data()
    D["players"]["H"][8].update({"q": True, "pp": 0.75})
    R = nba.simulate(D, g, n=6000, seed=4)
    assert abs(R["sides"][0]["played"][8].mean() - 0.75) < 0.03      # the report's number, not pr


def test_minutes_miss_by_minutes_not_by_percent():
    D, g = _nba_data(n_fringe=0)
    old = nba.simulate(D, g, n=20000, seed=9, **nba.OLD_SHAPE)["sides"][0]["stats"]
    new = nba.simulate(D, g, n=20000, seed=9)["sides"][0]["stats"]
    spread = lambda st: float(np.quantile(st["min"].astype(float), 0.9) - np.quantile(st["min"].astype(float), 0.1))
    # Old: the same percentage for everyone, so a 20-minute player's minutes were far
    # too sure (about +-2.6). New: about the same number of minutes for every role.
    assert spread(old[0]) > 1.4 * spread(old[7])
    assert spread(new[7]) > 1.6 * spread(old[7])
    # ...a little more for a 20-minute man than for a 34-minute starter (fifth pass).
    assert 0.55 < spread(new[0]) / spread(new[7]) < 0.95
    # A regular's night is a bell curve: the middle sits on the average.
    m = new[2]["min"].astype(float)
    assert abs(float(np.median(m)) - float(m.mean())) < 0.8
    assert nba.DEFAULTS["minAbs"] == 5.2 and nba.OLD_SHAPE["minAbs"] is None and nba.OLD_SHAPE["minSd"] == 0.13
    # The draw itself: average and spread as asked, and a reserve never below zero.
    rng = np.random.default_rng(3)
    x = nba._minutes(rng, [34.0, 8.0, 0.0], 5.2, 100000)
    assert abs(x[0].mean() - 34) < 0.1 and abs(x[0].std() - 5.2) < 0.1
    assert abs(x[1].mean() - 8) < 0.1 and abs(x[1].std() - 5.2) < 0.2 and x[1].min() >= 0
    assert float(np.median(x[1])) < 7.5 and not x[2].any()          # a reserve runs long on the high side


def test_short_handed_minutes_go_to_the_bench_not_the_starters():
    m = [36.0, 33.0, 30.0, 26.0, 22.0, 16.0, 12.0, 8.0]           # 183 of 236.5: a team missing two regulars
    pr = [1.0, 1.0, 1.0, 1.0, 1.0, 0.9, 0.7, 0.5]
    out, rates = nba.fill_minutes(m, pr, nba.ROT_LISTED, nba.DEFAULTS["elastic"], nba.DEFAULTS["prLift"])
    gain = [b / a for a, b in zip(m, out)]
    # Starters hardly move; each step down the bench stretches more.
    assert gain[0] < 1.06 and all(x <= y + 1e-9 for x, y in zip(gain, gain[1:])) and gain[-1] > 1.6
    # ...and the bench gets into more games.
    assert rates[:5] == [1.0] * 5 and all(r > q for r, q in zip(rates[5:], pr[5:])) and max(rates) <= 1.0
    assert abs(sum(min(42.0, x) * r for x, r in zip(out, rates)) - nba.ROT_LISTED) < 0.5
    # The old way stretched everyone alike: the 36-minute starter to 46.
    assert m[0] * nba.ROT_LISTED / sum(a * q for a, q in zip(m, pr)) > 45
    # An over-full roster is squeezed the same way round: the bench gives up the most,
    # and nobody's chance of playing is touched.
    full = [36.0, 34.0, 32.0, 30.0, 28.0, 26.0, 24.0, 20.0, 16.0, 12.0]
    out2, rates2 = nba.fill_minutes(full, [1.0] * 10, nba.ROT_LISTED, nba.DEFAULTS["elastic"], 2.0)
    cut = [b / a for a, b in zip(full, out2)]
    assert cut[0] > 0.97 and cut[-1] < 0.9 and rates2 == [1.0] * 10
    assert abs(sum(out2) - nba.ROT_LISTED) < 0.5
    # No position handout any more: an absent player's minutes are not given to his position.
    assert nba.DEFAULTS["outShare"] == 0.0 and nba.OLD_SHAPE["outShare"] == 0.6
    assert nba.out_share(nba.DEFAULTS, {"missed": 0}) == 0.0


def test_scoring_night_is_a_bell_not_a_right_lean():
    rng = np.random.default_rng(1)
    bell = nba._hot(rng, 11.0, 200000, True)
    gam = nba._hot(rng, 6.1, 200000, False)
    skew = lambda x: float(np.mean((x - x.mean()) ** 3) / x.std() ** 3)
    assert abs(bell.mean() - 1) < 0.005 and abs(gam.mean() - 1) < 0.01
    assert abs(skew(bell)) < 0.1 < 0.6 < skew(gam)
    assert bell.min() > 0
    # ...and since the second pass it leans toward bad nights, average still 1.
    lean = nba._hot(rng, 11.0, 200000, True, nba.DEFAULTS["ptsLean"])
    assert abs(lean.mean() - 1) < 0.005 and skew(lean) < -0.6
    assert float(np.median(lean)) > float(np.median(bell)) + 0.03


# ---------- NHL: who dresses ----------

def test_dress_rate():
    team = [f"2026-11-{d:02d}" for d in range(1, 21)]
    assert nhl.dress_rate(team, team) > 0.95
    assert 0.5 < nhl.dress_rate(team[10:20:2], team) < 0.65            # in and out of the lineup
    assert nhl.dress_rate(team[:10], team) == nhl.dress_rate(team[:10], team[:10])   # absence not counted
    assert nhl.dress_rate([], team) == nhl.DRESS_PRIOR[0]


def _nhl_data(pr_extra=0.3):
    def player(i, pos, toi, pr=1.0):
        return {"id": f"s{i}", "n": f"S{i}", "pos": pos, "toi": float(toi), "mins": 900.0, "missed": 0, "out": False,
                "shp": 0.10, "raw_g": 10, "raw_sog": 100, "pr": pr,
                "rate": {"sog": 0.10, "g": 0.01, "a": 0.02, "blk": 0.04, "hit": 0.06}}

    def roster(base):
        reg = ([player(base + i, "F", 18 if i < 6 else 12) for i in range(12)]
               + [player(base + 12 + i, "D", 22 if i < 4 else 16) for i in range(6)])
        # A 13th forward and a 7th defenseman who dress now and then.
        extra = [player(base + 18, "F", 11.5, pr_extra), player(base + 19, "D", 15.5, pr_extra)]
        return sorted(reg + extra, key=lambda p: -p["toi"])
    pa = {k: 0.1 for k in ("sog", "g", "a", "blk", "hit")}
    D = {"lg": {"sog": 30, "sh": 0.10, "eng": 0.4, "so": 0.09},
         "teams": {t: {"sf": 1.0, "sa": 1.0, "sh": 0.10} for t in ("H", "A")},
         "goalies": {t: [{"id": f"g{t}", "recent": 8, "svp": 0.91}] for t in ("H", "A")},
         "players": {"H": roster(0), "A": roster(100)}, "posAvg": {"F": dict(pa), "D": dict(pa)}}
    return D, {"id": "g1", "home": "H", "away": "A", "day": "2026-12-15"}


def test_part_time_skaters_no_longer_take_a_full_share():
    D, g = _nhl_data()
    old = nhl.simulate(D, g, n=8000, seed=3, dress=False)["sides"][0]
    new = nhl.simulate(D, g, n=8000, seed=3)["sides"][0]
    assert len(old["act"]) == 18 and len(new["act"]) == 20
    # The spare skaters are in for about their dress rate, and priced on those nights.
    spare = [j for j, p in enumerate(new["act"]) if p["pr"] < 1]
    assert len(spare) == 2
    for j in spare:
        assert abs(new["played"][j].mean() - 0.3) < 0.03
        assert len(new["stats"][j]["hsog"]) == int(new["played"][j].sum())
    # A regular plays his own ice time...
    j_new = next(j for j, p in enumerate(new["act"]) if p["id"] == "s0")
    assert abs(float(np.mean(new["stats"][j_new]["toi"])) - 18.0) < 0.9
    # ...and the listed skaters' shots add up to their share of the team's, with the
    # rest still reaching the goalie.
    listed = sum(float(np.mean(st["hsog"])) * (1.0 if new["played"][j] is None else new["played"][j].mean())
                 for j, st in enumerate(new["stats"]))
    assert abs(listed / float(new["shots"]) - nhl.DRESS_LISTED) < 0.03
    assert abs(float(np.mean(new["shotsI"])) - float(new["shots"])) / float(new["shots"]) < 0.03
    assert abs(float(np.mean(new["shotsI"])) - float(np.mean(old["shotsI"]))) < 0.6
    # Team goals do not move.
    assert abs(float(np.mean(new["score"])) - float(np.mean(old["score"]))) < 0.08


def test_a_skaters_shot_night_is_tighter():
    assert nhl.DEFAULTS["sogK"] == 30 and nhl.DEFAULTS["toiSd"] == 0.13
    assert {k: nhl.OLD_SHAPE[k] for k in ("toiSd", "sogK", "dress")} == {"toiSd": 0.1, "sogK": 6, "dress": False}
    rng = np.random.default_rng(2)
    wide = nhl._own_night(rng, {"sogK": 6}, 200000)
    tight = nhl._own_night(rng, nhl.DEFAULTS, 200000)
    assert abs(wide.mean() - 1) < 0.01 and abs(tight.mean() - 1) < 0.01
    assert tight.std() < 0.5 * wide.std()
    # Same average shots, more of the nights near it: the chance of beating a usual
    # line (2.5 for a three-shot skater) goes up.
    D, g = _nhl_data()
    def over(kw):
        s_ = nhl.simulate(D, g, n=20000, seed=4, **kw)["sides"][0]
        j = next(j for j, p in enumerate(s_["act"]) if p["id"] == "s0")
        a = s_["stats"][j]["hsog"].astype(float)
        return float(a.mean()), float(np.mean(a > np.floor(a.mean()) + 0.5 - 1))
    (m_old, p_old), (m_new, p_new) = over({"sogK": 6}), over({})
    assert abs(m_old - m_new) < 0.05 and p_new > p_old + 0.01


def test_a_spare_gets_only_his_nights_worth_of_the_teams_shots():
    # The same roster with a spare who dresses 30% of nights or every night: his
    # expected shots across all games scale with how often he is in.
    def spare_share(pr):
        D, g = _nhl_data(pr_extra=pr)
        s = nhl.simulate(D, g, n=8000, seed=6)["sides"][0]
        j = next(j for j, p in enumerate(s["act"]) if p["id"] == "s18")
        in_ = 1.0 if s["played"][j] is None else float(s["played"][j].mean())
        return float(np.mean(s["stats"][j]["hsog"])) * in_ / float(s["shots"])
    lo, hi = spare_share(0.3), spare_share(1.0)
    assert 0.2 < lo / hi < 0.45


# ---------- NBA game totals: players out move the margin, not the total ----------

def test_players_out_do_not_lower_an_nba_total():
    from unittest import mock
    import teams

    def rat(sp, tid):
        return {"rating": 2.0 if tid == "H" else 0.0, "margin": 0.0, "sos": 0.0, "n": 30, "n_eff": 20,
                "league_total": 224.0, "env": 224.0, "pf": 112.0, "pa": 112.0, "se": 0.0}
    star = [{"name": "Star", "pos": "G", "min": 36.0, "recent_share": 1.0}]

    def proj(sport, **kw):
        with mock.patch.object(teams, "rating", rat), mock.patch.object(teams, "pace", lambda *a, **k: None):
            return teams.project(sport, home_id="H", away_id="A", **kw)
    full, short = proj("NBA"), proj("NBA", out_home=star)
    cost = teams.lineup_cost("NBA", star)[0]
    assert cost > 3
    assert abs(short["total"] - full["total"]) < 0.01            # was 0.5 x cost lower
    assert abs((full["margin"] - short["margin"]) - cost) < 0.01  # the margin still pays for it
    # A back-to-back still trims the total (that one is in the box scores).
    assert proj("NBA", b2b_home=True)["total"] < full["total"]
    # Other sports keep the cut: no evidence was gathered for them.
    assert teams.OUT_TOTAL_SHARE == {"NBA": 0.0}
    qb = [{"name": "QB", "pos": "QB", "min": None, "recent_share": 1.0}]
    assert proj("NFL", out_home=qb)["total"] < proj("NFL")["total"] - 1.5


# ---------- the calibration refit leaves the old generation out ----------

def _row(sport="NBA", market="Points", pulled="2026-12-16T18:00:00+00:00", v=None):
    bp = {"_meta_raw_sim_prob": 0.55, "_meta_cal_bucket": "pts" if sport == "NBA" else "hsog"}
    if v is not None:
        bp["_meta_sim_v"] = v
    return {"sport": sport, "market": market, "side": "Over", "result": "win", "event_id": "e1",
            "selection": "A", "commence_time": "2026-12-17T00:00:00+00:00", "board_pulled_at": pulled,
            "book_probs": bp}


def test_generation_stamp_and_filter():
    assert nba.VERSION == 3 and nhl.VERSION >= 3
    assert engine.SIM_VERSION == {"NBA": 3, "NHL": 6, "NFL": 8}
    assert sim_cal.MIN_SIM_V == engine.SIM_VERSION
    with open(os.path.join(ROOT, "core.py"), encoding="utf-8") as fh:
        assert '"_meta_sim_v": sim.get("v")' in fh.read()
    with open(os.path.join(ROOT, "bsim", "engine.py"), encoding="utf-8") as fh:
        assert '"v": SIM_VERSION.get(sport, 1)' in fh.read()
    old_nba, old_nhl = _row(), _row("NHL", "Shots on Goal")
    new_nba, v1 = _row(v=3), _row(v=1, pulled="2027-02-01T18:00:00+00:00")
    old_nfl = _row("NFL", "Rush Yds")                               # the NFL sim changed level too
    mlb = _row("MLB", "Hits")                                       # no new generation: kept
    before = _row(pulled="2026-11-20T18:00:00+00:00")               # outside the old sim's window
    later = _row(pulled="2027-02-01T18:00:00+00:00")
    kept = sim_cal.current_generation([old_nba, old_nhl, new_nba, v1, old_nfl, mlb, before, later, "junk"])
    assert old_nba not in kept and old_nhl not in kept and v1 not in kept and old_nfl not in kept
    assert new_nba in kept and mlb in kept and before in kept and later in kept and "junk" in kept
    # refit() itself takes what it is given; the filter sits in the scheduled job.
    assert len(sim_cal.samples([old_nba])) == 1
    with open(os.path.join(ROOT, "sim_cal.py"), encoding="utf-8") as fh:
        src = fh.read()
    job = src[src.index("def refit_from_core("):src.index("def report_lines(")]
    assert "rows = current_generation(rows)" in job and job.index("current_generation(rows)") < job.index("refit(rows")


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("sim level tests passed")


# ---------- halves, quarters and periods use each sport's own shares ----------

def _team_eval(sport, market, side, point, period, edge=6.0, env=224.0):
    from unittest import mock
    import teams

    def rat(sp, tid):
        return {"rating": edge if tid == "H" else 0.0, "margin": 0.0, "sos": 0.0, "n": 30, "n_eff": 20,
                "league_total": env, "env": env, "pf": env / 2, "pa": env / 2, "se": 0.0}
    with mock.patch.object(teams, "rating", rat), mock.patch.object(teams, "pace", lambda *a, **k: None):
        full = teams.project(sport, home_id="H", away_id="A")
        got = teams.evaluate(sport, market, side, point, home_id="H", away_id="A", side_is_home=True, period=period)
    return full, got


def test_period_shares_are_per_sport():
    from bsim import periods
    assert periods.shape("NCAAB", "1H")["f"] == 0.47          # a college first half is not half the points
    assert periods.shape("NFL", "1Q")["f"] == 0.195           # the first quarter is the lowest scoring
    assert periods.shape("NHL", "1P")["f"] == 0.305
    assert periods.shape("NBA", "1H")["f"] == 0.50 and periods.shape("NBA", "1Q")["f"] == 0.25
    for sport, per in (("NBA", "1H"), ("NBA", "1Q"), ("NCAAB", "1H"), ("NFL", "1H"), ("NFL", "1Q")):
        s = periods.shape(sport, per)
        assert s["fm"] > s["f"] and s["km"] > s["k"], (sport, per)   # leads build faster than points
    # A sport or period with nothing measured keeps the old one-size values.
    assert periods.shape("MLB", "1H") == {"f": 0.5, "fm": 0.5, "k": 0.66, "km": 0.66, "rt": 0.75, "rm": 0.75}


def test_team_model_scales_a_period_by_its_sport():
    full, got = _team_eval("NCAAB", "Game Total", "Over", 60.5, "1H", env=148.0)
    assert abs(got["proj"] - 0.47 * full["total"]) < 0.06      # was 0.50 x: 4 points too many
    full, got = _team_eval("NFL", "Game Total", "Over", 9.5, "1Q", env=45.0)
    assert abs(got["proj"] - 0.195 * full["total"]) < 0.06
    # NBA: the total keeps its half, the margin takes 57% with a wider spread.
    full, got = _team_eval("NBA", "Spread", "Home", -3.5, "1H")
    m, sd = 0.57 * full["margin"], 0.79 * full["sd"]
    want = 0.5 * (1 + math.erf((m - 3.5) / sd / math.sqrt(2)))
    assert abs(got["prob"] / 100 - want) < 0.002
    full, got = _team_eval("NBA", "Game Total", "Over", 110.5, "1H")
    assert abs(got["proj"] - 0.5 * full["total"]) < 0.06


def test_nhl_first_period_total_is_a_count():
    from bsim import periods
    full, got = _team_eval("NHL", "Game Total", "Over", 1.5, "1P", edge=0.2, env=6.2)
    mu = 0.305 * full["total"]
    want = 1 - math.exp(-mu) * (1 + mu)                         # two or more goals
    assert abs(got["prob"] / 100 - want) < 0.002
    assert 0.5 < want < 0.62                                    # the bell curve at a third said 0.68
    over, push = periods.count_over(2.0, 2)
    assert push > 0.2 and abs(over - (1 - periods.poisson_cdf(2, 2.0)) / (1 - push)) < 1e-9
    assert periods.count_over(1.9, 0.5)[0] == 1 - periods.poisson_cdf(0, 1.9)


def test_light_sim_periods_follow_the_same_table():
    import sim
    g = sim.Game({"sport": "NBA", "margin": 8.0, "total": 226.0, "sd": 13.0, "tsd": 19.0}, runs=40000, seed=7)
    m, t = g.period("1H")
    assert abs(m.mean() - 0.57 * 8.0) < 0.2 and abs(m.std() - 0.79 * 13.0) < 0.2
    assert abs(t.mean() - 113.0) < 0.3 and abs(t.std() - 0.66 * 19.0) < 0.2
    assert 0.6 < np.corrcoef(t, g.z_t)[0, 1] < 0.74
    h = sim.Game({"sport": "NHL", "margin": 0.2, "total": 6.2, "sd": 2.4, "tsd": 2.3}, runs=40000, seed=7)
    _, t = h.period("1P")
    assert np.all(t == np.round(t)) and abs(t.mean() - 0.305 * 6.2) < 0.03
    assert abs((t >= 2).mean() - (1 - periods_cdf(1, 0.305 * 6.2))) < 0.012
    assert np.corrcoef(t, h.z_t)[0, 1] > 0.4                   # still moves with the game


def periods_cdf(n, mu):
    from bsim import periods
    return periods.poisson_cdf(n, mu)


# ---------- third pass: assists and threes when short, newer games count more ----------

def _mean_stat(R, side, j, k):
    return float(np.mean(R["sides"][side]["stats"][j][k])) / float(np.mean(R["sides"][side]["stats"][j]["min"]))


def test_short_handed_players_pass_and_shoot_threes_more():
    D, g = _nba_data(n_fringe=0)
    for star in D["players"]["H"][:2]:                # the two stars carry the offence
        star["rate"] = {k: 2.2 * v for k, v in star["rate"].items()}
        star["rrate"] = dict(star["rate"])
    out = {"p0": True, "p1": True}                    # ...and both are out
    full = nba.simulate(D, g, n=20000, seed=3)
    short = nba.simulate(D, g, n=20000, seed=3, out=out)
    was = nba.simulate(D, g, n=20000, seed=3, out=out, astUp=0.0, fg3Up=0.0)
    s = short["sides"][0]
    assert abs(s["astUp"] - s["fg3Up"]) < 1e-9 and abs(s["astUp"] - 1.0) > 0.005
    assert full["sides"][0]["astUp"] < s["astUp"] - 0.03        # a full team gets no such lift
    j = [p["id"] for p in s["act"]].index("p2")
    for k in ("ast", "fg3m"):
        got = _mean_stat(short, 0, j, k) / _mean_stat(was, 0, j, k)
        assert abs(got - s["astUp"]) < 0.03, (k, got, s["astUp"])   # per minute, by that factor
    assert abs(_mean_stat(short, 0, j, "reb") / _mean_stat(was, 0, j, "reb") - 1.0) < 0.03
    assert nba.OLD_SHAPE["astUp"] == 0.0 and nba.DEFAULTS["astUp"] == 0.75 == nba.DEFAULTS["fg3Up"]


def test_rates_weight_newer_games():
    D, g = _nba_data(n_fringe=0)
    p = D["players"]["H"][0]
    p["hrate"] = dict(p["rate"], ast=0.24)             # he has passed twice as much lately
    new = nba.simulate(D, g, n=20000, seed=5)
    old = nba.simulate(D, g, n=20000, seed=5, rateHalf=False)
    assert 1.8 < _mean_stat(new, 0, 0, "ast") / _mean_stat(old, 0, 0, "ast") < 2.1
    # Data built before this change has no such rates: the old blend is used.
    assert abs(_mean_stat(new, 0, 1, "ast") / _mean_stat(old, 0, 1, "ast") - 1.0) < 0.04
    assert nba.RATE_HALF == 20.0 and nba.OLD_SHAPE["rateHalf"] is False


# ---------- NFL: the listed players are not the whole offence ----------

def _nfl_fixture():
    import json
    with open(os.path.join(os.path.dirname(__file__), "fixtures_nfl_game.json"), encoding="utf-8") as fh:
        f = json.load(fh)
    return f["D"], f["g"]


def _nfl_sums(**kw):
    from bsim import nfl
    D, g = _nfl_fixture()
    R = nfl.simulate(D, g, n=6000, seed=11, **kw)
    s = R["sides"][0]
    tot = lambda k: sum(float(np.mean(x[k])) for x in s["stats"])
    qb = s["stats"][s["qbIdx"]]
    return {"rec": tot("rec"), "recyds": tot("recyds"), "car": tot("car"), "td": tot("td"),
            "cmp": float(np.mean(qb["cmp"])), "pyds": float(np.mean(qb["pyds"])), "ptd": float(np.mean(qb["ptd"])),
            "total": float(np.mean(R["total"]))}


def test_nfl_unlisted_players_take_their_share():
    from bsim import nfl
    old = _nfl_sums(**nfl.OLD_SHAPE)
    # 13% of targets go to receivers who are not listed; the quarterback still throws them.
    t = _nfl_sums(**{**nfl.OLD_SHAPE, "othT": 0.13})
    assert abs(t["rec"] / old["rec"] - 0.87) < 0.025 and abs(t["recyds"] / old["recyds"] - 0.87) < 0.03
    assert abs(t["cmp"] / old["cmp"] - 1.0) < 0.03 and abs(t["pyds"] / old["pyds"] - 1.0) < 0.03
    # 8.5% of carries likewise.
    c = _nfl_sums(**{**nfl.OLD_SHAPE, "othC": 0.085})
    assert abs(c["car"] / old["car"] - 0.915) < 0.02 and abs(c["rec"] / old["rec"] - 1.0) < 0.02
    # One touchdown in ten is a return or a defensive score; receiving and rushing ones also go to
    # unlisted players, and a passing one still counts for the quarterback. The score is untouched.
    d = _nfl_sums(**{**nfl.OLD_SHAPE, "defTd": 0.10})
    assert abs(d["td"] / old["td"] - 0.90) < 0.03 and abs(d["ptd"] / old["ptd"] - 0.90) < 0.04
    assert abs(d["total"] - old["total"]) < 1e-9
    o = _nfl_sums(**{**nfl.OLD_SHAPE, "othTd": 0.135, "othRtd": 0.05})
    assert 0.86 < o["td"] / old["td"] < 0.93 and abs(o["ptd"] / old["ptd"] - 1.0) < 0.04
    # Fewer catches per target, the same yards.
    k = _nfl_sums(**{**nfl.OLD_SHAPE, "catchScale": 0.96})
    assert abs(k["rec"] / old["rec"] - 0.96) < 0.015 and abs(k["recyds"] / old["recyds"] - 1.0) < 0.03


def test_nfl_defaults_and_generation():
    from bsim import nfl
    assert nfl.VERSION == 8 and engine.SIM_VERSION["NFL"] == 8
    assert nfl.OLD_SHAPE["othT"] == 0.0 and nfl.OLD_SHAPE["prW"] == 1.0 and nfl.OLD_SHAPE["catchScale"] == 1.0
    assert (nfl.DEFAULTS["othT"], nfl.DEFAULTS["othC"], nfl.DEFAULTS["defTd"]) == (0.13, 0.085, 0.10)
    assert (nfl.DEFAULTS["catchScale"], nfl.DEFAULTS["cmpScale"]) == (1.0, 0.965)
    new, old = _nfl_sums(), _nfl_sums(**nfl.OLD_SHAPE)
    # Catches: 13% of targets to unlisted players, the receivers' own catch rate (1.0 since Dec 20).
    assert new["rec"] < 0.92 * old["rec"] and new["car"] < 0.95 * old["car"] and new["td"] < 0.85 * old["td"]
    assert abs(new["total"] - old["total"]) < 1.5              # the game itself barely moves
    # The pass rate keeps half its gap to the league: a pass-heavy team throws a little less.
    D, g = _nfl_fixture()
    lg = D["lg"]["a_pass_att"] / D["lg"]["a_plays"]
    full = nfl.context(D, g, "home", {"prW": 1.0})["passRate"]
    half = nfl.context(D, g, "home", {"prW": 0.5})["passRate"]
    assert abs((half - lg) - 0.5 * (full - lg)) < 1e-9


def test_nfl_idle_days_and_quarterback_exits():
    from bsim import nfl
    D, g = _nfl_fixture()
    base = {**nfl.OLD_SHAPE, "othT": 0.13}

    def zero_rate(**kw):
        R = nfl.simulate(D, g, n=6000, seed=4, **{**base, **kw})
        s = R["sides"][0]
        share = np.maximum(s["tgtSh"], s["carSh"])
        big, small = int(np.argmax(np.where(np.arange(len(share)) == s["qbIdx"], 0, share))), None
        for j in np.argsort(share):
            if j != s["qbIdx"] and share[j] > 0.03:
                small = int(j)
                break
        idle = lambda j: float(np.mean((s["stats"][j]["rec"] == 0) & (s["stats"][j]["car"] == 0)))
        qb = s["stats"][s["qbIdx"]]
        return idle(big), idle(small), float(np.mean(qb["pyds"])), float(np.mean(qb["cmp"]))
    b0, s0, y0, c0 = zero_rate()
    b1, s1, y1, c1 = zero_rate(idle=(0.07, 0.03))
    assert 0.02 < b1 - b0 < 0.045 and s1 - s0 > 0.02          # a big role idles ~3%, a small one more
    assert abs(y1 / y0 - 1.0) < 0.02 and abs(c1 / c0 - 1.0) < 0.02    # his targets still reach the QB's line
    _, _, y2, _ = zero_rate(qbExit=0.11)                      # the starter finishes fewer games
    assert 0.94 < y2 / y0 < 0.975
    assert nfl.DEFAULTS["idle"] == (0.07, 0.03) and nfl.OLD_SHAPE["idle"] == (0.0, 0.0)
    assert nfl.DEFAULTS["qbExit"] == 0.055 and nfl.OLD_SHAPE["qbExit"] == 0.028
    assert nfl.DEFAULTS["vacPos"] == 0.25 and nfl.OLD_SHAPE["vacPos"] == 0.5


# ---------- the correction curves were refit for the fixed sims ----------

def test_correction_curves_match_the_fixed_sims():
    from bsim import dfs
    assert set(dfs.CAL) == set(dfs.OLD_CAL) and dfs.CAL["hsv"] == dfs.OLD_CAL["hsv"]   # saves did not move
    assert {k: list(v) for k, v in sim_cal.DEFAULT_CAL.items()} == {k: list(v) for k, v in dfs.CAL.items()}
    # The old leans made up for sims that ran low (NBA threes, NHL points) or high (NFL catches).
    # With the level fixed they would now push the other way, so they are close to zero.
    for k, (was, now) in {"fg3m": (0.151, 0.087), "hpts": (0.164, 0.015), "rec": (-0.167, 0.08),
                          "ryds+recyds": (-0.17, 0.013), "ptd": (-0.156, 0.012)}.items():
        assert dfs.OLD_CAL[k][0] == was and dfs.CAL[k][0] == now
    # NFL catches (Dec 20 refit, sim version 5): players who played beat the sim's median about
    # 53% of the time in 2024-25 and in the held-out 2026 weeks.
    assert 0.05 < dfs.CAL["rec"][0] <= 0.2 and 0.51 < dfs.calibrate(0.5, "rec") < 0.55
    # NFL passing yards (version 7): real results beat the sim's median 55-57% of the time.
    assert 0.15 <= dfs.CAL["pyds"][0] <= 0.3
    small = [k for k in dfs.CAL if k not in ("td", "hsv", "hg", "hhit", "rec", "pyds")]
    # Hits: three seasons of walk-forward close calls ran 1.5-3.6 points over (Dec 19 refit).
    assert -0.12 < dfs.CAL["hhit"][0] < -0.09
    assert all(abs(dfs.CAL[k][0]) <= 0.1 for k in small), [(k, dfs.CAL[k][0]) for k in small]
    # A close call stays a close call: 50% raw comes out within 2.5 points of 50% (anytime TD aside).
    assert all(abs(dfs.calibrate(0.5, k) - 0.5) < 0.025 for k in small)
    assert dfs.calibrate(0.5, "hpts") < 0.505 < 0.54 < 1 / (1 + math.exp(-dfs.OLD_CAL["hpts"][0]))
    assert -0.15 < dfs.CAL["hg"][0] < -0.1                  # goals: both seasons say the sim's close calls run high
    # The fixed NBA sim's raw chances are less extreme, so less of the gap from 50% is taken away.
    for k in ("pts", "reb", "ast", "pts+reb+ast"):
        assert dfs.OLD_CAL[k][1] < dfs.CAL[k][1] <= 1.0 and dfs.OLD_CAL[k][2] < dfs.CAL[k][2] <= 1.0
    # Passing yards no longer treats an Under read as worth a third of an Over read.
    assert dfs.CAL["pyds"][1] == dfs.CAL["pyds"][2] and dfs.OLD_CAL["pyds"][2] == 0.323
    assert dfs.CAL_OVERRIDE == {} or isinstance(dfs.CAL_OVERRIDE, dict)


# ---------- fifth pass: spread by role ----------

def test_minutes_and_scoring_spread_depend_on_role():
    rng = np.random.default_rng(8)
    x = nba._minutes(rng, [34.0, 26.0, 21.0], 5.2, 200000, slope=0.14, hi=0.55)
    sd = x.std(axis=1)
    assert sd[2] > sd[1] > sd[0] and abs(sd[1] - 5.2) < 0.1         # 26 minutes is the middle
    # A starter rarely plays far over his usual minutes: the high side is trimmed, the low is not.
    hi_side, lo_side = np.quantile(x[0], 0.95) - 34, 34 - np.quantile(x[0], 0.05)
    assert hi_side < 0.65 * lo_side
    assert abs((np.quantile(x[1], 0.95) - 26) - (26 - np.quantile(x[1], 0.05))) < 0.3
    # Scoring: next to its own average, a small scorer's range is wider than before and a
    # big scorer's narrower.
    D, g = _nba_data(n_fringe=0)
    ps = D["players"]["H"]
    for p, f in ((ps[0], 1.8), (ps[7], 0.5)):                      # a 30-point star and a 5-point reserve
        p["rate"] = dict(p["rate"], pts=p["rate"]["pts"] * f)
        p["rrate"] = dict(p["rate"])
    kw = {"minSlope": 0.0, "minHi": 1.0, "statRole": 0.0, "leanRole": 0.0, "ptsTilt": 0.0}
    cv = lambda R, j: float(np.std(R["sides"][0]["stats"][j]["pts"]) / np.mean(R["sides"][0]["stats"][j]["pts"]))
    flat = nba.simulate(D, g, n=20000, seed=2, ptsRole=0.0, **kw)
    role = nba.simulate(D, g, n=20000, seed=2, ptsRole=1.5, **kw)
    assert cv(role, 0) < 0.95 * cv(flat, 0) and cv(role, 7) > 1.05 * cv(flat, 7)
    # The tilt moves a little of the team's points toward its bigger scorers and keeps the total.
    tilt = nba.simulate(D, g, n=20000, seed=2, ptsRole=0.0, **{**kw, "ptsTilt": 0.03})
    mean = lambda R, j: float(np.mean(R["sides"][0]["stats"][j]["pts"]))
    assert mean(tilt, 0) > 1.01 * mean(flat, 0) and mean(tilt, 7) < 0.99 * mean(flat, 7)
    tot = lambda R: sum(mean(R, j) for j in range(8))
    assert abs(tot(tilt) / tot(flat) - 1.0) < 0.01
    assert (nba.DEFAULTS["minSlope"], nba.DEFAULTS["minHi"], nba.DEFAULTS["ptsRole"]) == (0.14, 0.55, 1.5)
    assert nba.OLD_SHAPE["ptsRole"] == 0.0 and nba.OLD_SHAPE["minHi"] == 1.0 and nba.OLD_SHAPE["ptsTilt"] == 0.0


def test_nhl_role_priors_and_goal_level():
    from bsim import nhl
    assert nhl.toi_tier("F", 9.5) == "F0" and nhl.toi_tier("F", 15.0) == "F2" and nhl.toi_tier("D", 24.0) == "D3"
    assert nhl.DEFAULTS["tierPrior"] is True and nhl.OLD_SHAPE["tierPrior"] is False
    assert nhl.DEFAULTS["goalLvl"] == 0.95 and nhl.OLD_SHAPE["goalLvl"] == 1.0
    D, g = _nhl_data()
    full = nhl.simulate(D, g, n=8000, seed=3, goalLvl=1.0)
    low = nhl.simulate(D, g, n=8000, seed=3)
    goals = lambda R: float(np.mean(R["sides"][0]["score"]))
    assert 0.9 < goals(low) / goals(full) < 0.96            # empty-net goals are not scaled
    shots = lambda R: sum(float(np.mean(st["hsog"])) for st in R["sides"][0]["stats"])
    assert abs(shots(low) / shots(full) - 1.0) < 0.01       # shots are untouched
