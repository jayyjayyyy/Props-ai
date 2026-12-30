"""Same-game parlays and ladders keep the card's chance (Dec 29 2026). Offline."""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bsim_wire as wire  # noqa: E402
from bsim import engine, ladders, trials  # noqa: E402

H, A = "Boston Celtics", "Miami Heat"


def _leg(**k):
    r = {"sport": "NBA", "event_id": "e", "game": f"{A} @ {H}", "home": H, "away": A, "selection": "Star One",
         "team": H, "market": "Points", "side": "Over", "point": 20.5, "p_cal": 0.55, "prob": 55.0, "price": -110}
    r.update(k)
    return r


def _ctx():
    wire.clear_trial_cache()
    D, g, _ = wire.demo_context("NBA", [_leg(), _leg(selection="Star Two")])
    wire.set_test_context("NBA", "e", D, g, {})
    return D, g


def _done():
    wire.clear_test_context()
    wire.clear_trial_cache()


def test_legs_keep_their_shipped_chance():
    _ctx()
    try:
        legs = [_leg(p_cal=0.6), _leg(market="Assists", point=5.5, p_cal=0.5)]
        got = wire.price_same_game(legs)
        assert abs(got["independent_prob"] - 0.30) < 1e-6
        assert 0.10 <= got["joint_prob"] <= 0.50
        same = wire.price_same_game(legs[::-1])
        assert abs(same["joint_prob"] - got["joint_prob"]) < 0.02
        sure = wire.price_same_game([_leg(p_cal=0.6), _leg(market="Assists", point=5.5, p_cal=0.98)])
        assert 0.57 <= sure["joint_prob"] <= 0.60
    finally:
        _done()


def test_home_and_away_lines_are_the_right_team():
    """Every moneyline used to price as the away team; home -3.5 as home losing by up to 3."""
    side = lambda **k: wire._team_side(_leg(**k))
    assert side(market="Moneyline", side=H, selection=H, point=None) == ("home", None)
    assert side(market="Moneyline", side=A, selection=A, point=None) == ("away", None)
    assert side(market="Spread", side=H, selection=H, point=-3.5) == ("Over", 3.5)
    assert side(market="Spread", side=A, selection=A, point=3.5) == ("Under", 3.5)
    assert side(market="Spread", side="Nobody", selection="Nobody", point=1.5) is None
    v = np.array([10.0, 4.0, 3.0, -1.0, -20.0])
    ok = np.ones(5, bool)
    assert trials.hit_mask_at(v, ok, 3.5, "Over", "margin", 0.4).tolist() == [True, True, False, False, False]
    assert trials.hit_mask_at(v, ok, None, "away", "ml", 0.4).tolist() == [False, False, False, True, True]
    _ctx()
    try:
        ml = {t: wire.price_same_game([_leg(p_cal=0.5), _leg(market="Moneyline", side=t, selection=t, point=None,
                                                            p_cal=0.5)])["joint_prob"] for t in (H, A)}
        assert ml[H] > ml[A]        # his own team winning goes with him scoring
        assert wire.price_same_game([_leg(market="Moneyline", side=t, selection=t, point=None) for t in (H, A)]) is None
    finally:
        _done()


def test_ladder_meets_the_card_and_prices_the_quoted_side():
    _ctx()
    try:
        for s, p in (("Over", 0.45), ("Under", 0.52)):
            row = _leg(side=s, p_cal=p, kalshi={"ask_cents": 47, "ask": 0.47})
            t = wire.ladder_table(row, rows=[row])
            rungs = [r for r in t["rows"] if r["kind"] == "alt"]
            at = next(r for r in rungs if r["line"] == 20.5)
            assert abs(at["fair_p"] - (p if s == "Over" else 1 - p)) < 1e-6
            assert at["side"] == ("YES" if s == "Over" else "NO")     # the side 47c buys
            assert at["side_fair_cents"] == round(p * 100)
            fair = [r["fair_p"] for r in sorted(rungs, key=lambda r: r["line"])]
            assert all(a >= b - 1e-12 for a, b in zip(fair, fair[1:]))
            assert all(r["edge"] is None for r in rungs if r["ask_cents"] is None)
    finally:
        _done()


def test_moved_lines_play_a_new_game():
    D, g = _ctx()
    wire.clear_test_context()   # it would answer with its own lines
    try:
        a = wire.ensure_trials(_leg(), D=D, g=g, L={"tot": 220.5, "spread": 2.5})
        assert wire.ensure_trials(_leg(), D=D, g=g, L={"tot": 220.5, "spread": 2.5})["hit"]
        b = wire.ensure_trials(_leg(), D=D, g=g, L={"tot": 236.5, "spread": 2.5})
        assert not b["hit"] and np.mean(b["R"]["total"]) > np.mean(a["R"]["total"]) + 5
    finally:
        _done()


def test_every_prop_reads_off_the_same_runs():
    D, g, _ = wire.demo_context("NBA", [_leg()])
    old = engine.data.load, engine.game_for
    engine.data.load, engine.game_for = (lambda s: D), (lambda *a: g)
    try:
        rows = [_leg(point=p, price=-110) for p in (1.5, 18.5, 20.5, 24.5, 45.5)]
        assert engine.prop_checks("NBA", rows, H, A, n=500, deep=2000) == 5
        assert len({r["rsim"]["runs"] for r in rows}) == 1 and rows[0]["rsim"]["runs"] > 500
    finally:
        engine.data.load, engine.game_for = old


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
