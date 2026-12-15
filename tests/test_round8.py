"""Team ratings per sport, football key numbers, margin range from the total, alt lines in order."""
import math
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_each_sport_pulls_ratings_to_average_by_its_own_amount():
    import teams
    k = {s: teams.SPORT[s]["regress"] for s in teams.SPORT}
    assert k["NHL"] > 3 * k["NBA"] and k["MLB"] > k["NHL"]
    # From the league: when teams differ by little next to the noise, ratings get pulled harder.
    cfg = teams.SPORT["NHL"]
    close = [{"margin": m, "n": 30, "n_eff": 25} for m in (0.3, -0.2, 0.1, -0.3, 0.2, 0.0, -0.1, 0.25,
                                                           -0.25, 0.15, -0.15, 0.05, -0.05, 0.1)]
    spread = [dict(o, margin=o["margin"] * 4) for o in close]
    assert teams.league_regress(cfg, spread) < teams.league_regress(cfg, close)
    assert teams.league_regress(cfg, close[:5]) == cfg["regress"]     # too few teams: starting value
    for o in (close, spread):
        assert 0.5 * cfg["regress"] <= teams.league_regress(cfg, o) <= 2 * cfg["regress"]


def _sched(n, margin, total=6.0):
    return [{"id": str(i), "date": f"2026-12-{28 - i:02d}T00:00Z", "home": i % 2 == 0, "neutral": False,
             "opp_id": f"o{i % 14}", "for": (total + margin) / 2, "against": (total - margin) / 2}
            for i in range(n)]


def test_hockey_rating_after_ten_games_is_mostly_average():
    import importlib.util
    # A fresh copy, since another test file swaps out teams.rating for the whole run.
    spec = importlib.util.spec_from_file_location(
        "teams_fresh", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "teams.py"))
    teams = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(teams)
    with mock.patch.object(teams, "season", lambda espn, tid: _sched(10, 1.0 if tid == "A" else 0.0)):
        r = teams.rating("NHL", "A")
    # Ten games a goal better than average is a small edge in hockey, and the rating is unsure.
    assert r["shrink"] < 0.4 and r["rating"] < 0.4 and r["se"] > 0.4


def test_football_key_numbers_and_pushes():
    import teams
    m, sd = 3.0, 13.5
    c25, c3, c35 = (teams.football_cover("NFL", m, sd, p) for p in (-2.5, -3.0, -3.5))
    smooth = teams.phi((m - 2.5) / sd) - teams.phi((m - 3.5) / sd)
    assert c25 - c35 > 2.0 * smooth          # the half point across 3 is worth far more than smooth
    assert c35 < c3 < c25
    pmf = teams.football_margins("NFL", 0.0, sd)
    assert 0.11 < pmf[3] + pmf[-3] < 0.16 and pmf[0] < 0.005
    assert abs(sum(x * v for x, v in teams.football_margins("NFL", 3.0, sd).items()) - 3.0) < 0.01
    # College games bunch less on 3.
    pc = teams.football_margins("NCAAF", 0.0, sd)
    assert pc[3] + pc[-3] < pmf[3] + pmf[-3]


def test_margin_range_follows_the_total_in_every_sport():
    import teams
    def rat(env, se=0.0):
        return {"rating": 0.0, "margin": 0.0, "sos": 0.0, "n": 30, "league_total": 6.0, "env": env,
                "pf": env / 2, "pa": env / 2, "se": se}
    def sd(env, se=0.0):
        with mock.patch.object(teams, "rating", lambda sp, tid: rat(env, se)), \
             mock.patch.object(teams, "pace", lambda *a, **k: None), \
             mock.patch.object(teams, "lineup_cost", lambda *a, **k: (0, [])):
            return teams.project("NHL", home_id="H", away_id="A")["sd"]
    low, mid, high = sd(4.8), sd(6.0), sd(7.2)
    assert low < mid < high
    assert abs(mid - teams.SPORT["NHL"]["sd"]) < 0.01
    assert sd(6.0, se=0.6) > mid          # unsure ratings widen it too


def test_alt_lines_are_kept_in_order():
    import core
    def row(pt, prob, side="Over", mp=None):
        return {"event_id": "e", "selection": "Al", "market": "Points", "side": side, "point": pt,
                "prob": prob, "price": -110, "ev": 0.0, "model": {"prob": mp if mp is not None else prob}}
    rows = [row(17.5, 63.0), row(18.5, 66.0), row(19.5, 55.0), row(18.5, 40.0, "Under"), row(17.5, 45.0, "Under")]
    core.order_ladders(rows)
    over = [r["prob"] for r in rows[:3]]
    assert over == sorted(over, reverse=True) and over[0] == over[1] == 64.5 and over[2] == 55.0
    assert rows[2].get("ladder") is None
    under = {r["point"]: r["prob"] for r in rows[3:]}
    assert under[17.5] <= under[18.5]
    assert rows[0]["ev"] != 0.0 and rows[0]["model"]["prob"] == 64.5
