"""Round 9: hockey totals (empty nets, tie goal, goalie note), starters, weather, whole-number
scores, and each player's spread from the books' ladder of lines."""
import importlib.util
import math
import os
import sys
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bsim import nhl  # noqa: E402


def _fresh_teams():
    # A fresh copy, since another test file swaps out teams.rating for the whole run.
    spec = importlib.util.spec_from_file_location("teams_r9", os.path.join(ROOT, "teams.py"))
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    return t


def test_league_extras_reads_empty_net_and_shootout_goals_from_box_scores():
    tb = [{"goals": "3"}, {"goals": "4"}] * 10                      # 10 games, 70 team goals
    sk = [{"goals": "1"}] * 68                                      # 68 skater goals
    gl = [{"shots_against": "30", "saves": "27"}] * 20 + [{"shots_against": "28", "saves": "26"}] * 0
    L = nhl.league_extras(sk, gl, tb, 10)
    assert abs(L["gk"] - 0.1) < 1e-9                                # 60 goals on 600 shots
    assert abs(L["eng"] - 0.8) < 1e-9                               # 68 - 60 = 8 empty-net goals
    assert abs(L["so"] - 0.2) < 1e-9                                # 70 - 68 = 2 shootout winners
    assert nhl.league_extras([], [], [], 0) == {"gk": 0.104, "eng": 0.40, "so": 0.09}


def test_empty_net_goals_match_the_league_rate():
    rng = np.random.default_rng(3)
    margin = rng.choice([-3, -2, -1, 1, 2, 3], 40000, p=[.1, .15, .25, .25, .15, .1])
    h, a = nhl.empty_net_goals(margin, rng, 0.40)
    assert abs((h + a).mean() - 0.40) < 0.03
    assert np.all(h[margin < -2] == 0) and np.all(a[margin > 2] == 0)   # nobody pulls down 3
    # Mostly the leader scores into the empty net.
    lead = np.where(margin > 0, h, a).sum()
    assert lead > 5 * np.where(margin > 0, a, h).sum()


def test_goalie_note_compares_to_league_save_percent_not_shooting():
    src = open(os.path.join(ROOT, "bsim", "report.py")).read()
    assert 'D["lg"].get("gk"' in src


def test_score_grid_keeps_the_mean_and_has_no_ties():
    t = _fresh_teams()
    g = t.score_grid("NHL", 3.25, 2.95, 0.4)
    assert abs(sum(g.values()) - 1) < 1e-6
    assert all(h != a for h, a in g)
    mean = sum((h + a) * v for (h, a), v in g.items())
    assert abs(mean - 6.2) < 0.02
    o65 = t.count_chance(g, "Game Total", True, "Over", 6.5)
    o6 = t.count_chance(g, "Game Total", True, "Over", 6)
    u6 = t.count_chance(g, "Game Total", True, "Under", 6)
    assert 0.40 < o65 < 0.50 and abs(o6 + u6 - 1) < 1e-6 and o6 > o65
    ml = t.count_chance(g, "Moneyline", True, "", 0)
    pl = t.count_chance(g, "Spread", True, "", -1.5)
    assert 0.5 < ml < 0.6 and pl < ml / 1.5
    m = t.score_grid("MLB", 4.6, 4.3, 0.5)
    assert abs(sum((h + a) * v for (h, a), v in m.items()) - 8.9) < 0.03


def test_starters_and_weather_move_the_projection():
    t = _fresh_teams()
    rt = {"rating": 0.0, "margin": 0.0, "sos": 0.0, "n": 40, "se": 0.3, "env": 6.2, "league_total": 6.2,
          "pf": 3.1, "pa": 3.1}
    with mock.patch.object(t, "rating", lambda s, i: dict(rt)), \
            mock.patch.object(t, "pace", lambda s, i: None), \
            mock.patch.object(t, "lineup_cost", lambda s, o: (0.0, [])):
        base = t.project("NHL", home_id="A", away_id="B")
        cold = t.project("NHL", home_id="A", away_id="B", ga_home={"shift": 0.4, "detail": "x"})
        r = t.evaluate("NHL", "Game Total", "Over", 6.5, home_id="A", away_id="B",
                       ga_home={"shift": 0.4, "detail": "backup in goal"})
    assert abs(cold["total"] - base["total"] - 0.4) < 1e-6
    assert abs(cold["margin"] - base["margin"] + 0.4) < 1e-6
    assert any(c["key"] == "starter" for c in r["checks"])
    assert t.weather_total("NHL", {"wind_mph": 30}) is None
    windy = t.weather_total("NFL", {"wind_mph": 20, "temp_f": 40, "rain_pct": 70})
    assert 0.9 < windy["scale"] < 0.95
    calm = t.weather_total("NFL", {"wind_mph": 5, "temp_f": 60, "rain_pct": 0})
    assert calm["scale"] == 1.0
    assert t.weather_total("MLB", {"wind_mph": 5, "temp_f": 90})["scale"] > 1.02


def test_mlb_pitcher_shift_from_his_game_log():
    t = _fresh_teams()
    games = [{"nums": {"inningsPitched": "6.0", "earnedRuns": 1}}] * 10     # 1.50 ERA over 60 innings
    import model
    with mock.patch.object(model, "season_log", lambda espn, pid: games):
        r = t.mlb_pitcher_shift.__wrapped__("123") if hasattr(t.mlb_pitcher_shift, "__wrapped__") \
            else t.mlb_pitcher_shift("ace-123")
    assert r and r["shift"] < -0.5 and 2.0 < r["era"] < 3.5
    assert t._innings("5.2") == 5 + 2 / 3


def test_ladder_spread_reads_a_wide_player_from_the_books_lines():
    import core
    s0 = core.sigma_for("player_points", "NBA", 20.5) or 6.0
    wide = s0 * 1.5
    q = [{"point": p, "p": core.N.cdf((21 - p) / wide), "w": 1.0} for p in (15.5, 18.5, 20.5, 22.5, 25.5)]
    r = core.ladder_spread({("player_points", "A", "Over"): q}, "NBA")
    assert 1.15 < r[("player_points", "A")] < 1.5                 # wider, pulled partway toward normal
    two = core.ladder_spread({("player_points", "A", "Over"): q[:2]}, "NBA")
    assert two == {}                                              # two lines can't say the spread
