"""Live re-sim, rest-of-season futures, and NFL weather holdout helpers.

Uses the same synthetic NBA/NHL/NFL fixtures as the other bsim tests. No network.
"""
import copy
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bsim import futures, live, weather  # noqa: E402
from bsim.nfl import weather_fx  # noqa: E402
from tests.test_sim_level_dec18 import _nba_data, _nfl_fixture, _nhl_data  # noqa: E402
from tests.test_mlb_sim import _D as _mlb_D, _game as _mlb_game  # noqa: E402


def test_clock_and_remaining_fraction():
    assert live.parse_clock("6:12") == 372
    assert live.parse_clock(90) == 90
    nba_ht = {"home_score": 58, "away_score": 51, "period": 3, "clock": "12:00"}
    assert abs(live.remaining_fraction("NBA", nba_ht) - 0.5) < 1e-9
    done = {"home_score": 110, "away_score": 101, "period": 4, "clock": "0:00"}
    assert live.remaining_seconds("NBA", done) == 0
    assert live.remaining_fraction("NBA", done) == 0
    tied = {"home_score": 100, "away_score": 100, "period": 4, "clock": "0:00"}
    assert live.remaining_seconds("NBA", tied) == 5 * 60
    nfl_q3 = {"home_score": 17, "away_score": 10, "quarter": 3, "clock": "15:00"}
    assert abs(live.remaining_fraction("NFL", nfl_q3) - 0.5) < 1e-9


def test_foul_trouble_and_blowout_minutes():
    assert live.foul_minute_factor(6, 3) == 0.0
    assert live.foul_minute_factor(3, 2) < 1.0          # 3 fouls in the first half
    assert live.foul_minute_factor(4, 3) < live.foul_minute_factor(2, 3)
    assert live.foul_minute_factor(1, 2) == 1.0
    # Late 20-point lead compresses a starter's remaining minutes.
    assert live.blowout_minute_factor("NBA", 20, 0.15, 34) < 0.85
    assert live.blowout_minute_factor("NBA", 4, 0.15, 34) == 1.0
    assert live.blowout_minute_factor("NBA", 20, 0.80, 34) == 1.0


def test_live_resim_does_not_mutate_inputs():
    D, g = _nba_data()
    state = {"home_score": 55, "away_score": 50, "period": 3, "clock": "12:00",
             "players": {"p0": {"pts": 14, "reb": 4, "ast": 3, "pf": 2}}}
    D0, g0, s0 = copy.deepcopy(D), copy.deepcopy(g), copy.deepcopy(state)
    live.resim("NBA", D, g, state, n=400, seed=3)
    assert D == D0 and g == g0 and state == s0


def test_player_already_over_the_line_is_certain():
    D, g = _nba_data()
    state = {"home_score": 60, "away_score": 58, "period": 3, "clock": "10:00",
             "players": {"p0": {"pts": 28, "reb": 5, "ast": 4}}}
    R = live.resim("NBA", D, g, state, n=800, seed=4)
    priced = live.price_prop(R, "p0", "pts", 24.5, "Over")
    assert priced["prob"] == 1.0
    assert priced["current_locked_over"] is True
    under = live.price_prop(R, "p0", "pts", 24.5, "Under")
    assert under["prob"] == 0.0


def test_zero_seconds_left_is_the_realized_result():
    D, g = _nba_data()
    state = {"home_score": 112, "away_score": 104, "period": 4, "clock": "0:00",
             "players": {"p0": {"pts": 31, "reb": 8, "ast": 6}}}
    R = live.resim("NBA", D, g, state, n=300, seed=5)
    assert np.all(R["home_score"] == 112) and np.all(R["away_score"] == 104)
    assert live.price_moneyline(R, "home")["prob"] == 1.0
    assert live.price_prop(R, "p0", "pts", 30.5, "Over")["prob"] == 1.0
    assert live.price_prop(R, "p0", "pts", 31.5, "Over")["prob"] == 0.0
    tot = live.price_total(R, 215.5, "Over")
    assert tot["prob"] == 1.0  # 216 > 215.5


def test_halftime_lead_moves_live_win_prob_and_blowout_minutes():
    D, g = _nba_data()
    close = {"home_score": 54, "away_score": 52, "period": 3, "clock": "12:00",
             "players": {f"p{i}": {"pts": 8, "min": 16} for i in range(8)}}
    blow = {"home_score": 78, "away_score": 52, "period": 3, "clock": "12:00",
            "players": {f"p{i}": {"pts": 8, "min": 16} for i in range(8)}}
    Rc = live.resim("NBA", D, g, close, n=2500, seed=9)
    Rb = live.resim("NBA", D, g, blow, n=2500, seed=9)
    assert Rb["ph"] > Rc["ph"] + 0.15
    assert Rb["ph"] > 0.80
    # Starter p0 remaining minutes shrink in the blowout.
    assert float(np.mean(Rb["sides"][0]["stats"][0]["min"])) < float(np.mean(Rc["sides"][0]["stats"][0]["min"]))


def test_live_injury_and_foul_out_zero_remaining_production():
    D, g = _nba_data()
    healthy = {"home_score": 50, "away_score": 48, "period": 3, "clock": "12:00",
               "players": {"p0": {"pts": 12, "reb": 3, "ast": 2, "pf": 1, "min": 16}}}
    hurt = {"home_score": 50, "away_score": 48, "period": 3, "clock": "12:00",
            "players": {"p0": {"pts": 12, "reb": 3, "ast": 2, "pf": 1, "min": 16}},
            "outs": ["p0"]}
    fouled = {"home_score": 50, "away_score": 48, "period": 3, "clock": "12:00",
              "players": {"p0": {"pts": 12, "reb": 3, "ast": 2, "pf": 6, "min": 16}}}
    Rh = live.resim("NBA", D, g, healthy, n=1200, seed=2)
    Ro = live.resim("NBA", D, g, hurt, n=1200, seed=2)
    Rf = live.resim("NBA", D, g, fouled, n=1200, seed=2)
    assert float(np.mean(Ro["sides"][0]["stats"][0]["pts"])) == 12
    assert float(np.mean(Rf["sides"][0]["stats"][0]["pts"])) == 12
    assert float(np.mean(Rh["sides"][0]["stats"][0]["pts"])) > 12.5


def test_live_prices_include_kalshi_and_fair_odds():
    D, g = _nba_data()
    state = {"home_score": 40, "away_score": 38, "period": 2, "clock": "3:00"}
    R = live.resim("NBA", D, g, state, n=1500, seed=6)
    ml = live.price_moneyline(R, "home", kalshi_ask=0.55)
    assert 0 < ml["prob"] < 1
    assert ml["fair_decimal"] > 1
    assert 1 <= ml["fair_kalshi_cents"] <= 99
    assert "edge" in ml["kalshi"]
    game = live.price_game(R, {"tot": 220.5, "spread": -3.5})
    assert "total_over" in game and "spread_home" in game


def test_nhl_nfl_mlb_live_paths():
    Dn, gn = _nhl_data()
    Rn = live.resim("NHL", Dn, gn, {"home_score": 2, "away_score": 1, "period": 3, "clock": "10:00",
                                    "players": {"s0": {"sog": 3, "goals": 1, "assists": 0}}},
                    n=600, seed=1)
    assert Rn["live"]["remaining_frac"] > 0
    assert live.price_prop(Rn, "s0", "sog", 2.5, "Over")["prob"] == 1.0

    Df, gf = _nfl_fixture()
    Rf = live.resim("NFL", Df, gf, {"home_score": 14, "away_score": 10, "quarter": 3, "clock": "8:00"},
                    n=600, seed=1)
    assert 0 < Rf["ph"] < 1
    ml = live.price_moneyline(Rf, "home")
    assert abs(ml["prob"] + live.price_moneyline(Rf, "away")["prob"] - 1) < 1e-9

    Dm, gm = _mlb_D(), _mlb_game()
    Rm = live.resim("MLB", Dm, gm, {"home_score": 3, "away_score": 2, "inning": 7, "half": "top", "outs": 1},
                    n=400, seed=1)
    assert Rm["N"] == 400
    assert 0 <= Rm["ph"] <= 1


def test_weather_fx_indoor_and_wind():
    indoor = weather_fx({"wind": 22, "temp": 20}, "dome")
    assert indoor["tot"] == 1 and indoor["pass"] == 1
    windy = weather_fx({"wind": 22, "temp": 45, "gust": 22}, "outdoors")
    assert windy["pass"] < 1 and windy["tot"] < 1
    mild = weather_fx({"wind": 6, "temp": 55}, "outdoors")
    assert mild["tot"] == 1 and mild["pass"] == 1


def test_weather_walk_forward_helpers_on_synthetic_weeks():
    games, teams, players = [], [], []
    for week in range(1, 9):
        gid = f"2025_{week:02d}_AAA_BBB"
        wind = 18 if week >= 6 else 6
        games.append({
            "game_id": gid, "season": "2025", "game_type": "REG", "week": str(week),
            "home_team": "AAA", "away_team": "BBB", "home_score": "17" if wind >= 15 else "24",
            "away_score": "14" if wind >= 15 else "20", "roof": "outdoors",
            "temp": "40", "wind": str(wind),
        })
        for club, opp, pyds, ryds in (("AAA", "BBB", 160 if wind >= 15 else 240, 130),
                                      ("BBB", "AAA", 150 if wind >= 15 else 230, 125)):
            teams.append({"game_id": gid, "team": club, "season_type": "REG",
                          "passing_yards": str(pyds), "rushing_yards": str(ryds)})
            players.append({"game_id": gid, "player_id": f"{club}qb", "position": "QB",
                            "season": "2025", "week": str(week), "season_type": "REG",
                            "attempts": "32", "passing_yards": str(pyds),
                            "carries": "3", "rushing_yards": "12",
                            "targets": "0", "receiving_yards": "0"})
    team_rep = weather.walk_forward_team(games, teams, seasons=(2025,), min_week=4)
    assert team_rep["slices"]["2025"]["all"]["n"] >= 8
    player_rep = weather.walk_forward_players(games, players, seasons=(2025,), min_week=4)
    assert player_rep["slices"]["2025"]["qb_pass"]["all"]["n"] >= 8
    # Holdout helper is strict: both Brier and CRPS must improve.
    assert weather.beats_holdout({"slices": {"2024": {"all": {
        "pass": {"brier_base": 0.25, "brier_wx": 0.24, "crps_base": 40, "crps_wx": 39},
        "pts": {"brier_base": 0.25, "brier_wx": 0.26, "crps_base": 5, "crps_wx": 5},
    }}, "2025": {"all": {
        "pass": {"brier_base": 0.25, "brier_wx": 0.24, "crps_base": 40, "crps_wx": 39},
        "pts": {"brier_base": 0.25, "brier_wx": 0.24, "crps_base": 5, "crps_wx": 4.9},
    }}}}) is False


def _toy_standings(sport, leader_wins, trailer_wins, gp):
    teams = futures.league_teams(sport)
    st = {}
    for i, t in enumerate(teams):
        w = leader_wins if i == 0 else trailer_wins
        row = {"w": w, "l": gp - w, "otl": 0, "pts": (2 * w if sport == "NHL" else w)}
        st[t] = row
    return st


def test_futures_invariants_and_seed():
    sport = "NBA"
    teams = futures.league_teams(sport)
    st = {t: {"w": 20, "l": 20} for t in teams}
    # Give the East a clearer order so seeds are not pure noise.
    for i, t in enumerate(futures.NBA_EAST):
        st[t] = {"w": 30 - i, "l": 10 + i}
    remaining = []
    for i, h in enumerate(teams):
        a = teams[(i + 1) % len(teams)]
        remaining.append({"home": h, "away": a})
    ratings = {t: {"off": 0.02 * (15 - i), "def": 0.0} for i, t in enumerate(teams)}
    a = futures.simulate(sport, st, remaining, ratings=ratings, n=800, seed=11)
    b = futures.simulate(sport, st, remaining, ratings=ratings, n=800, seed=11)
    assert a["teams"][teams[0]]["wins"]["mean"] == b["teams"][teams[0]]["wins"]["mean"]
    playoff_sum = sum(a["teams"][t]["playoff"] for t in teams)
    title_sum = sum(a["teams"][t]["title"] for t in teams)
    assert abs(playoff_sum - 16) < 1e-6
    assert abs(title_sum - 1) < 1e-6
    for t in teams:
        d = a["teams"][t]["wins"]
        assert d["p10"] <= d["p50"] <= d["p90"]
        assert 0 <= a["teams"][t]["playoff"] <= 1
        assert 0 <= a["teams"][t]["title"] <= 1


def test_futures_clinched_and_eliminated():
    sport = "NBA"
    teams = futures.league_teams(sport)
    # One East team has 60 wins with 2 games left; the rest of the East cannot catch
    # a 50-win club, and a 5-win club cannot catch the 8th seed.
    st = {}
    for t in teams:
        st[t] = {"w": 25, "l": 55}
    east = list(futures.NBA_EAST)
    st[east[0]] = {"w": 60, "l": 20}          # 80 gp, 2 left if season is 82 — remaining added below
    for i, t in enumerate(east[1:8], start=1):
        st[t] = {"w": 48 - i, "l": 32 + i}
    st[east[-1]] = {"w": 5, "l": 75}
    remaining = [{"home": east[0], "away": east[1]}, {"home": east[0], "away": east[2]},
                 {"home": east[-1], "away": east[3]}, {"home": east[-1], "away": east[4]}]
    R = futures.simulate(sport, st, remaining, n=400, seed=3)
    assert R["teams"][east[0]]["clinched"] is True
    assert R["teams"][east[0]]["playoff"] == 1.0
    assert R["teams"][east[-1]]["eliminated"] is True
    assert R["teams"][east[-1]]["playoff"] == 0.0
    assert R["teams"][east[-1]]["title"] == 0.0


def test_futures_runtime_and_nhl_nfl_mlb():
    for sport, spots in (("NHL", 16), ("NFL", 14), ("MLB", 12)):
        teams = futures.league_teams(sport)
        st = {t: {"w": 8, "l": 8, "otl": 1 if sport == "NHL" else 0} for t in teams}
        remaining = [{"home": teams[i], "away": teams[(i + 3) % len(teams)]} for i in range(len(teams))]
        t0 = time.time()
        R = futures.simulate(sport, st, remaining, n=10000, seed=4,
                             win_totals={teams[0]: {"line": 8.5, "kalshi_ask": 0.48}})
        elapsed = time.time() - t0
        assert elapsed < 12.0, (sport, elapsed)
        assert abs(sum(R["teams"][t]["playoff"] for t in teams) - spots) < 1e-6
        assert abs(sum(R["teams"][t]["title"] for t in teams) - 1) < 1e-6
        priced = futures.price_win_total(R, teams[0], 8.5, "Over", kalshi_ask=0.48)
        assert 0 <= priced["prob"] <= 1
        assert "kalshi" in priced


def test_futures_nba_10k_runtime():
    teams = futures.league_teams("NBA")
    st = {t: {"w": 30, "l": 30} for t in teams}
    remaining = [{"home": teams[i % 30], "away": teams[(i + 1) % 30]} for i in range(60)]
    t0 = time.time()
    R = futures.simulate("NBA", st, remaining, n=10000, seed=7)
    elapsed = time.time() - t0
    assert elapsed < 8.0, elapsed
    assert abs(R["title_sum"] - 1) < 1e-6
    assert abs(R["playoff_sum"] - 16) < 1e-6
