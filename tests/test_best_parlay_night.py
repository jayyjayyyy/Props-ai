"""best_parlay_of_night: the best 5-leg slips across every league tonight."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402

BOOKS = ("FanDuel", "DraftKings", "BetMGM")


def _leg(i, sport, verdict="HIGH", prob=62.0, ev=3.0, price=-120, event=None, name=None):
    name = name or f"Player {i}"
    return {"event_id": event or f"g{i}", "sport": sport, "market": "Points", "selection": name,
            "player/team": name, "side": "Over", "point": 20.5, "pick": "Over 20.5",
            "prob": prob, "p_cal": prob / 100, "prob_market": prob - 4, "market_prob": prob - 4,
            "price": price, "book": "FanDuel", "best odds": str(price), "ev": ev,
            "prices": {b: price for b in BOOKS}, "verdict": verdict, "alt": False, "alt_only": False,
            "model": {"prob": prob + 2, "n": 20, "checks": []}, "sim": {"prob": prob + 1, "runs": 10000},
            "form": {"season": (0.65, 13, 20), "l10": (0.6, 6, 10)},
            "gates": {k: ("pass", "ok") for k in ("Lineup", "Price", "Matchup", "Situation", "Risk")},
            "game": "A @ B", "commence": "2026-12-18T00:00:00Z", "home": "B", "away": "A"}


def test_best_parlay_spans_leagues_one_leg_per_game():
    rows = [_leg(1, "NBA", "PLAY", 64, 6), _leg(2, "NHL", "PLAY", 60, 5), _leg(3, "NFL", "HIGH", 70, 2),
            _leg(4, "NBA", "HIGH", 66, 3), _leg(5, "NCAAB", "HIGH", 63, 2.5),
            _leg(6, "NBA", "HIGH", 61, 1.0, event="g1", name="Same Game Guy"),   # same game as leg 1
            _leg(7, "NHL", "NO", 58, 0.5), _leg(8, "NBA", "OUT", 70, 9)]
    t0 = time.time()
    out = core.best_parlay_of_night(rows, n=5)
    assert time.time() - t0 < 5
    assert out and len(out[0]["legs"]) == 5
    legs = out[0]["legs"]
    assert len({l["event_id"] for l in legs}) == 5                  # one per game
    assert len({l["sport"] for l in legs}) >= 3                      # across leagues
    assert "Same Game Guy" not in {l["selection"] for l in legs}
    assert "Player 8" not in {l["selection"] for l in legs}          # OUT never a leg
    assert out[0]["tiers"]["PLAY"] == 2 and out[0]["detail"]["book"] in BOOKS
    assert 0 < out[0]["prob"] < 0.2 and out[0]["ev"] is not None


def test_vetted_legs_beat_a_juicier_read():
    rows = [_leg(i, "NBA", "HIGH", 62, 2.0) for i in range(5)]
    rows.append(_leg(9, "NHL", "NO", 66, 5.0))   # a strong read with more EV than any HIGH
    out = core.best_parlay_of_night(rows, n=5)
    assert out and out[0]["tiers"] == {"PLAY": 0, "HIGH": 5, "READ": 0}


def test_too_few_games_gives_nothing():
    rows = [_leg(i, "NBA", "PLAY") for i in range(4)]
    assert core.best_parlay_of_night(rows, n=5) == []
    assert core.best_parlay_of_night([], n=5) == []


def test_pool_search_is_fast_at_full_size():
    rows = [_leg(i, ("NBA", "NHL", "NFL")[i % 3], "HIGH", 58 + i % 7, 1 + i % 5) for i in range(30)]
    t0 = time.time()
    out = core.best_parlay_of_night(rows, n=5, top_k=3)
    assert time.time() - t0 < 20, time.time() - t0
    assert len(out) == 3 and out[0]["ev"] >= out[1]["ev"] >= out[2]["ev"]  # all HIGH legs: EV order


if __name__ == "__main__":
    test_best_parlay_spans_leagues_one_leg_per_game()
    test_vetted_legs_beat_a_juicier_read()
    test_too_few_games_gives_nothing()
    test_pool_search_is_fast_at_full_size()
    print("best parlay of the night ok")
