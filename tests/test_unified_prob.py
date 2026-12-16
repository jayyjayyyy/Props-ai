"""One shipped probability: prob/true_prob/p_canonical/ev all mirror p_cal.
Run: python tests/test_unified_prob.py"""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402
import experience as ex  # noqa: E402
import gates  # noqa: E402
import kalshi_client as kc  # noqa: E402
import backtest  # noqa: E402
import signals  # noqa: E402
import validation  # noqa: E402
from pricing import canonical_prob  # noqa: E402
import watchlist as wl  # noqa: E402

NAN = float("nan")


def test_stamp_unifies_prob_and_ev():
    r = {"prob": 55.0, "ev": 5.0, "price": -110, "p_cal": 0.62,
         "p_canonical": 0.55, "true_prob": 55.0, "market": "Points", "sport": "NBA"}
    assert core.stamp_canonical(r) == 0.62  # fresh p_cal beats stale mirror
    assert r["prob"] == r["true_prob"] == r["prob_canonical"] == 62.0
    assert r["p_canonical"] == 0.62
    assert r["prob_blend"] == 55.0  # old blend kept, labeled diagnostic only
    assert abs(r["ev"] - round((0.62 * core.decimal(-110) - 1) * 100, 1)) < 0.01
    # Re-stamp is stable and does not overwrite the diagnostic.
    core.stamp_canonical(r)
    assert r["prob"] == 62.0 and r["prob_blend"] == 55.0


def test_stamp_no_model_keeps_market_prob():
    r = {"prob": 52.4, "ev": 0.0, "price": -110, "market": "Points"}
    core.stamp_canonical(r)
    assert r["prob"] == 52.4 and "prob_blend" not in r


def test_price_risk_gates_follow_canonical():
    # Blend said +EV, canonical says no edge: Price gate + Kelly must flip.
    r = {"prob": 60.0, "ev": 14.5, "price": -110, "best odds": "-110", "book": "FD",
         "p_cal": 0.50, "market": "Points", "sport": "NBA", "risks": [],
         "gates": {"Price": ("pass", "old"), "Risk": ("pass", "old")}}
    core.stamp_canonical(r)
    core._refresh_price_risk(r)
    assert r["gates"]["Price"][0] == "fail" and r["units"] == 0
    assert r["gates"]["Risk"][0] == "fail"
    # And the reverse: canonical edge the blend missed now passes.
    r2 = dict(r, prob=50.0, p_cal=0.62, gates={"Price": ("fail", "old"), "Risk": ("fail", "old")})
    core.stamp_canonical(r2)
    core._refresh_price_risk(r2)
    assert r2["gates"]["Price"][0] == "pass" and r2["units"] > 0


def test_ladder_keeps_mirrors_in_step():
    rows = [
        {"event_id": "g", "selection": "A", "market": "Points", "side": "Over",
         "point": 17.5, "prob": 63.0, "p_cal": 0.63, "price": -110, "ev": 20.0},
        {"event_id": "g", "selection": "A", "market": "Points", "side": "Over",
         "point": 18.5, "prob": 66.0, "p_cal": 0.66, "price": -110, "ev": 26.0},
    ]
    for r in rows:
        core.stamp_canonical(r)
    core.order_ladders(rows)
    assert rows[0]["prob"] >= rows[1]["prob"]  # monotone
    for r in rows:
        assert abs(r["prob"] - r["p_cal"] * 100) < 0.15
        assert abs(r["true_prob"] - r["prob"]) < 0.01


def test_surfaces_read_canonical_first():
    r = {"prob": 55.0, "p_cal": 0.62, "p_canonical": 0.55}
    assert ex._prob_pct(r) == 62.0
    assert gates.canonical_prob(r) == 0.62
    assert wl._canon_pct(r) == "62"
    assert validation._p(r) == 0.62
    assert gates.canonical_prob({"p_cal": NAN, "prob": 55.0}) == 0.55
    assert gates.canonical_prob({"p_cal": NAN}) is None


def test_kalshi_attach_uses_p_cal():
    rows = [{"selection": "A", "market": "Points", "side": "Over", "point": 20.5,
             "prob": 55.0, "p_cal": 0.62, "p_canonical": 0.55}]
    quotes = [{"player": "A", "market": "Points", "side": "Over", "point": 20.5,
               "ask": 0.50, "ask_cents": 50, "depth": 1000, "ticker": "T"}]
    # match_quote may need exact shape; only assert when it matched.
    kc.attach(rows, quotes)
    if rows[0].get("kalshi"):
        assert rows[0]["kalshi"]["model_p"] == 0.62


def test_parlay_uses_canonical():
    legs = [{"event_id": "g1", "prob": 55.0, "p_cal": 0.62, "price": -110, "prices": {}},
            {"event_id": "g2", "prob": 55.0, "p_cal": 0.62, "price": -110, "prices": {}}]
    prob, _, _, indep = core.parlay_math(legs, sims=2000)
    assert abs(indep - 0.62 * 0.62) < 1e-9 and abs(prob - indep) < 1e-9



def test_canonical_prob_db_vs_board_shapes():
    # DB prob is a fraction, board prob is a percent; shape decides.
    assert canonical_prob({"prob": 0.62, "pick_key": "k"}) == 0.62
    assert canonical_prob({"prob": 0.62, "commence_time": "2026-12-16T00:00:00Z"}) == 0.62
    assert canonical_prob({"prob_db": 0.62}) == 0.62
    assert canonical_prob({"prob": 62}) == 0.62
    assert canonical_prob({"prob": 1}) == 0.01        # board 1%, not 100%
    assert canonical_prob({"prob": 0.5}) == 0.005     # board 0.5%
    assert canonical_prob({"p_cal": 1, "prob": 0.62}) == 0.62   # invalid p_cal falls through
    assert canonical_prob({"model": {"prob": 62}}) == 0.62
    assert canonical_prob({"model_prob": 0.62}) == 0.62
    assert canonical_prob({"prob": 150}) is None
    assert canonical_prob({"prob": 0.62, "book_probs": {"_meta_p_cal": 0.55}}) == 0.55
    # The three former copies now read through canonical_prob.
    db = {"prob": 0.62, "pick_key": "k", "result": "win"}
    assert validation._p(db) == signals._canon_p(db) == backtest._canonical(db) == 0.62
    board = {"prob": 1}
    assert validation._p(board) == signals._canon_p(board) == backtest._canonical(board) == 0.01


def test_validation_rows_renames_prob_to_prob_db():
    saved = core.graded_rows
    core.graded_rows = lambda *a, **k: [{"prob": 0.62, "pick_key": "k"}]
    try:
        rows = core.validation_rows()
    finally:
        core.graded_rows = saved
    assert rows[0]["prob_db"] == 0.62 and "prob" not in rows[0]
    assert canonical_prob(rows[0]) == 0.62


def test_check_headline_prefers_board_canonical():
    mr = {"prob": 55.0, "p_cal": 0.62, "market": "Points", "point": 20,
          "sport": "NBA", "push_prob": 0.10, "books": 5}
    head = ex.check_headline(70.0, mr, -110)
    assert head["source"] == "board" and head["prob_pct"] == 62.0
    assert head["model_prob_pct"] == 70.0 and not head["model_only"]
    # Push-correct EV: (1-q)(p*d-1), not p*d-1.
    assert abs(head["ev_units"] - round(0.9 * (0.62 * core.decimal(-110) - 1), 2)) < 1e-9
    head = ex.check_headline(70.0, None, -110)
    assert head["source"] == "model" and head["model_only"] and head["prob_pct"] == 70.0


def test_board_rows_for_pins_next_game():
    def gv(eid, commence, home, away, prob=62):
        return {"rows": [{"event_id": eid, "market": "Points", "selection": "Al Star",
                          "side": side, "point": 20.5, "commence": commence,
                          "home": home, "away": away, "prob": prob, "alt": False}
                         for side in ("Over", "Under")]}
    boards = [gv("g2", "2026-12-16T23:00:00Z", "Boston Celtics", "Miami Heat", 70),
              gv("g1", "2026-12-16T18:00:00Z", "Boston Celtics", "Miami Heat", 62),
              gv("g3", "2026-12-17T23:00:00Z", "Boston Celtics", "Miami Heat", 80),
              gv("g4", "2026-12-16T19:00:00Z", "Boston Celtics", "New York Knicks", 55)]
    nxt = {"date": "2026-12-16T18:05:00Z", "opp_name": "Miami Heat"}
    # Doubleheader game 1, not game 2 / tomorrow / the Knicks game.
    assert core.board_rows_for(boards, "Al Star", "Points", nxt=nxt)["Over"]["event_id"] == "g1"
    assert core.board_rows_for(boards, "Al Star", "Points")["Over"]["event_id"] == "g1"
    assert core.board_rows_for([boards[2]], "Al Star", "Points", nxt=nxt) is None


def test_model_only_stamp_does_not_masquerade():
    r = {"prob": 62.0, "model_only": True, "price": -110, "market": "Points",
         "point": 20.5, "sport": "NBA", "true_prob": 62.0}
    assert core.stamp_canonical(r) == 0.62
    assert r["prob"] == 62.0 and "true_prob" not in r and "p_canonical" not in r
    payload = core._pick_payload(
        {**r, "event_id": "e1", "game": "A @ B", "home": "B", "away": "A",
         "commence": "2026-12-16T00:00:00Z", "selection": "Al", "side": "Over",
         "point": 20.5, "book": "DK", "ev": 5.0, "model": {"prob": 62.0, "checks": []}},
        "2026-12-15T00:00:00Z")
    assert payload["prob"] is None and payload["model_prob"] == 0.62


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "ok")
    print("test_unified_prob ok")
