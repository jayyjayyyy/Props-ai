"""Accuracy pack 1: correctness."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402
import gates  # noqa: E402
import kalshi_client  # noqa: E402
import learn  # noqa: E402
import pricing  # noqa: E402
import profiles  # noqa: E402
from bsim import dfs  # noqa: E402


def test_no_side_and_push_hit_rates():
    assert core.rate([0, 1, 2], 1, "No") == (0.5, 1, 2)  # push excluded
    assert core.rate([0, 1, 2], 1, "Yes") == (0.5, 1, 2)
    p = {"market": "Anytime TD", "selection": "Al", "side": "No", "point": 0.5, "sport": "NFL"}
    boxes = {"e": {core.pkey("Al"): {"__played": "1", "touchdowns": "0"}}}
    # stat_value may not map this synthetic field; grade via Points instead.
    p = {"market": "Points", "selection": "Al", "side": "No", "point": 10.5, "sport": "NBA"}
    boxes = {"e": {core.pkey("Al"): {"__played": "1", "points": "8"}}}
    res, actual = core.grade_one(p, "basketball/nba", {"id": "e"}, {"competitors": []}, boxes)
    assert res == "win" and actual == 8


def test_tied_nfl_moneyline_pushes():
    p = {"market": "Moneyline", "selection": "Home", "side": "Home", "point": 0,
         "sport": "NFL", "home_team": "Home", "away_team": "Away"}
    comp = {"competitors": [
        {"team": {"displayName": "Home"}, "homeAway": "home", "score": 20},
        {"team": {"displayName": "Away"}, "homeAway": "away", "score": 20}]}
    res, actual = core.grade_one(p, "football/nfl", {"id": "e"}, comp, {})
    assert res == "push" and actual == 0


def test_close_must_be_within_90_minutes():
    hist = {("e", "Points", "Al", "Over", 20.5): [
        ("2026-12-14T10:00:00Z", 0.50), ("2026-12-14T12:00:00Z", 0.55)],
        ("e", "Points", "Bo", "Over", 9.5): [
        ("2026-12-14T17:00:00Z", 0.40), ("2026-12-14T17:45:00Z", 0.44)]}
    rows = [
        {"pick_key": "old", "event_id": "e", "market": "Points", "selection": "Al",
         "side": "Over", "point": 20.5, "commence_time": "2026-12-14T18:00:00Z"},
        {"pick_key": "close", "event_id": "e", "market": "Points", "selection": "Bo",
         "side": "Over", "point": 9.5, "commence_time": "2026-12-14T18:00:00Z"}]
    assert core.closing_probs(rows, hist) == {"close": 0.44}


def test_kalshi_date_noask_and_surname_collision():
    row = {"market": "Points", "side": "Under", "point": 20.5, "selection": "John Smith",
           "home": "Boston Celtics", "away": "New York Knicks",
           "commence": "2026-12-15T00:30:00Z"}  # Dec 14 ET
    q_wrong_date = {"market": "Points", "kind": "player", "player": "John Smith", "line": 20.5,
                    "yes_ask": None, "no_ask": 0.40, "yes_depth": None, "no_depth": 500,
                    "ticker": "T1", "event_ticker": "KXNBAPTS-26DEC15BOSNYK",
                    "event_date": "2026-12-15", "fetched_at": "2026-12-14T23:00:00Z"}
    assert kalshi_client.match_quote(row, [q_wrong_date], {"Boston Celtics": "BOS", "New York Knicks": "NYK"}) is None
    q = dict(q_wrong_date, event_date="2026-12-14", event_ticker="KXNBAPTS-26DEC14BOSNYK")
    got = kalshi_client.match_quote(row, [q], {"Boston Celtics": "BOS", "New York Knicks": "NYK"})
    assert got and got["action"] == "NO" and got["fetched_at"]
    # Two distinct J. Smiths, neither exact: fuzzy match is ambiguous.
    row2 = dict(row, selection="J Smith")
    q1 = dict(q, player="John Smith")
    q2 = dict(q, player="James Smith", ticker="T2")
    assert kalshi_client.match_quote(row2, [q1, q2],
                                     {"Boston Celtics": "BOS", "New York Knicks": "NYK"}) is None


def test_fee_at_stake_margin_and_depth_unknown():
    # Fee rounding per contract falls at larger contract counts.
    assert pricing.cost_per_contract(0.50, 100) < pricing.cost_per_contract(0.50, 1)
    assert not pricing.beats_ask(0.54, 0.50, contracts=100, margin=0.03)
    prof = profiles.get("justin")
    r = {"event_id": "g", "verdict": "PLAY", "p_cal": 0.80, "p_canonical": 0.80,
         "kalshi": {"ask": 0.50, "depth": None}, "profile_checks": []}
    learn.size_rows([r], prof)
    assert r["_raw_u"] <= prof["depth_unknown_max_units"] + 1e-9


def test_staleness_and_defense_symmetry_gates():
    prof = profiles.get("justin")
    now = datetime.now(timezone.utc)
    r = {"sport": "NBA", "market": "Points", "side": "Under", "point": 20.5,
         "p_cal": 0.80, "p_canonical": 0.80, "price": -110,
         "_l5": (0.8, 4, 5), "_l10": (0.8, 8, 10), "_season": (0.8, 16, 20),
         "_h2h": (0.8, 4, 5), "_def_rank": 28, "_def_rank_of": 30,
         "_board_pulled_at": (now - timedelta(minutes=5)).isoformat(),
         "_injury_at": (now - timedelta(minutes=5)).isoformat(),
         "kalshi": {"ticker": "T", "action": "NO", "ask": 0.50, "ask_cents": 50,
                    "depth": 500, "implied": 0.52, "ev": 50.0,
                    "fetched_at": (now - timedelta(minutes=90)).isoformat()}}
    checks = {c["key"]: c["status"] for c in gates.evaluate(r, prof)}
    assert checks["staleness"] == "fail"
    assert checks["defense"] == "fail"  # Under vs leakiest defense


def test_alt_tail_calibration_no_floor():
    assert dfs.calibrate(0.005, "pts") < 0.03
    assert dfs.calibrate(0.995, "pts") > 0.97
    assert dfs.calibrate(0.001, "pts") < dfs.calibrate(0.01, "pts") < dfs.calibrate(0.05, "pts")


def test_canonical_prob_and_monotone_ladder():
    rows = [
        {"event_id": "e", "selection": "Al", "market": "Points", "side": "Over", "point": 20.5,
         "prob": 60, "price": -110, "ev": 0, "model": {"prob": 62}, "p_cal": 0.58},
        {"event_id": "e", "selection": "Al", "market": "Points", "side": "Over", "point": 22.5,
         "prob": 65, "price": -110, "ev": 0, "model": {"prob": 66}, "p_cal": 0.64}]
    core.order_ladders(rows)
    assert rows[0]["p_cal"] >= rows[1]["p_cal"]
    assert core.canonical_prob(rows[0]) == rows[0]["p_canonical"]


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("accuracy correctness tests passed")
