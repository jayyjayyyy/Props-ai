"""Dec 23 2026 second review pass: regression tests."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core
import live_scores


def test_same_nickname_game_keeps_teams_apart():
    h, a = "Kentucky Wildcats", "Arizona Wildcats"
    assert core.nickname_clash(h, a) and not core.nickname_clash("LA Clippers", "Boston Celtics")
    assert core.is_home_side("Kentucky Wildcats", h, a)
    assert not core.is_home_side("Arizona Wildcats", h, a)
    assert core.is_home_side("LA Clippers", "Los Angeles Clippers", "Boston Celtics")
    ml = {"event_id": "1", "market": "Moneyline", "side": h, "home": h, "away": a}
    sp = {**ml, "market": "Spread", "side": a, "point": 6.5}
    assert core.leg_corr_kind(ml, sp)[0] < 0


def test_sim_leg_params_home_flag_in_clash_game():
    import sim
    base = {"event_id": "1", "home": "Kentucky Wildcats", "away": "Arizona Wildcats",
            "market": "Spread", "point": 6.5, "sport": "NCAAB"}
    away = sim.leg_params({**base, "side": "Arizona Wildcats"}, {})
    home = sim.leg_params({**base, "side": "Kentucky Wildcats", "point": -6.5}, {})
    assert away and away["home"] is False and home["home"] is True


def test_team_total_and_own_player_are_linked():
    t = {"event_id": "1", "market": "Team Total", "selection": "Boston Celtics", "side": "Over",
         "point": 115.5, "team": "BOS", "home": "Boston Celtics", "away": "New York Knicks"}
    own = {"event_id": "1", "market": "Points", "selection": "Jayson Tatum", "side": "Over",
           "point": 27.5, "team": "BOS"}
    other = {**own, "selection": "Jalen Brunson", "team": "NYK"}
    assert core.leg_corr_kind(t, own)[0] == 0.35
    assert core.leg_corr_kind(t, other)[0] == 0.05


def test_yardage_never_locks_mid_game():
    s = live_scores.prop_status("Over", 50.5, 52, "in", 0.5, market="Rush Yds")
    assert s["tone"] == "on"
    s = live_scores.prop_status("Under", 50.5, 52, "in", 0.5, market="Rush Yds")
    assert s["tone"] == "off"
    assert live_scores.prop_status("Over", 50.5, 52, "post", market="Rush Yds")["tone"] == "hit"
    assert live_scores.prop_status("Over", 20.5, 22, "in", 0.5, market="Points")["tone"] == "hit"


def test_last_minute_clock_reads_seconds():
    assert live_scores.game_fraction("NBA", 4, "34.5") > 0.98
    assert live_scores.minutes_left("NBA", 4, "34.5") <= 1


def test_scratch_watch_survives_injury_outage():
    import importlib
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))
    live = importlib.import_module("live")
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 23, 23, 0, tzinfo=timezone.utc)
    g = {"state": "pre", "start": now + timedelta(minutes=30),
         "home": {"name": "Boston Celtics"}, "away": {"name": "New York Knicks"}}
    old = live.board_for
    live.board_for = lambda sport, g: ("e1", {}, set())
    try:
        assert live.scratch_watch({"NBA": [g, g]}, now, set(), notify=lambda *a, **k: None,
                                  injuries=lambda *a, **k: None) == 0
    finally:
        live.board_for = old


def test_polymarket_spread_sign_must_agree():
    import polymarket_combos as pm
    leg = {"sport": "NBA", "market": "Spread", "side": "Boston Celtics", "selection": "Boston Celtics",
           "point": -1.5, "home_team": "Boston Celtics", "away_team": "New York Knicks"}

    def mk(sym, long_team, short_team, line):
        return {"symbol": sym, "sportsMarketType": "basketball_spread", "line": line, "volume": 1,
                "comboEnabled": True, "question": f"{long_team} vs {short_team} spread",
                "marketSides": [{"long": True, "description": long_team, "team": {"name": long_team}},
                                {"long": False, "description": short_team, "team": {"name": short_team}}]}
    assert pm.match_leg(leg, [mk("KNK", "New York Knicks", "Boston Celtics", -1.5)])["status"] == "unmatched"
    hit = pm.match_leg(leg, [mk("KNK", "New York Knicks", "Boston Celtics", 1.5)])
    assert hit["symbol"] == "KNK" and hit["side"] == "SIDE_SELL"


def test_kalshi_cents_fallback():
    import kalshi_client as k
    assert k._cents(1) == 0.01 and k._cents(37) == 0.37 and k._cents(None) is None


def test_roi_base_skips_pushes_voids_and_unpriced_wins():
    import ui_propsmadness as pm
    bets = [{"result": "win", "stake": 100, "price": -110}, {"result": "loss", "stake": 100, "price": -110},
            {"result": "push", "stake": 100, "price": -110}, {"result": "win", "stake": 100, "price": None}]
    assert [pm._roi_stake(b) for b in bets] == [100, 100, 0.0, 0.0]


if __name__ == "__main__":
    for k_, v in list(globals().items()):
        if k_.startswith("test_"):
            v()
    print("review dec23b tests passed")
